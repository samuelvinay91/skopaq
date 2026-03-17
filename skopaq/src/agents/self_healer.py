"""Self-Healer Agent — diagnoses test failures and applies fixes.

Simplified from the monorepo SelfHealerAgent (which uses Cognee, HybridRetriever,
GitHubCodeAnalyzer). This OSS version uses a PatternStore (in-memory + optional DB)
for cached healing patterns and falls back to Claude for novel failures.

Healing strategy priority:
1. PatternStore — exact type + substring match from past heals
2. Claude LLM — diagnose failure and suggest a fix
3. Store the successful fix back into PatternStore for future use
"""

from __future__ import annotations

import copy
import json
import re
from enum import StrEnum

import structlog

from src.agents.base import BaseAgent
from src.healing.pattern_store import PatternStore
from src.storage.models import TestResult, TestSpec, TestStatus

logger = structlog.get_logger()


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class FailureType(StrEnum):
    """Types of test failures that can be healed."""

    SELECTOR_CHANGED = "selector_changed"
    TIMING_ISSUE = "timing_issue"
    API_CHANGED = "api_changed"
    DATA_STATE_CHANGED = "data_state_changed"
    ASSERTION_WRONG = "assertion_wrong"
    UNKNOWN = "unknown"


class FixType(StrEnum):
    """Types of fixes that can be applied."""

    UPDATE_SELECTOR = "update_selector"
    ADD_WAIT = "add_wait"
    INCREASE_TIMEOUT = "increase_timeout"
    UPDATE_ASSERTION = "update_assertion"
    UPDATE_TEST_DATA = "update_test_data"
    NONE = "none"


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class SelfHealerAgent(BaseAgent):
    """Diagnoses test failures and produces a healed TestSpec.

    Uses PatternStore for cached patterns, falls back to Claude for
    novel failures. Stores successful fixes for future reuse.
    """

    def __init__(
        self,
        pattern_store: PatternStore | None = None,
        auto_heal_threshold: float = 0.8,
        **kwargs,
    ):
        super().__init__(**kwargs)
        self.pattern_store = pattern_store or PatternStore()
        self.auto_heal_threshold = auto_heal_threshold

    # ------------------------------------------------------------------
    # BaseAgent interface
    # ------------------------------------------------------------------

    def _get_system_prompt(self) -> str:
        return (
            "You are a test-failure diagnosis expert. Given a failing test spec and its "
            "error output, determine the root cause and suggest a concrete fix.\n\n"
            "Always respond with a JSON object containing:\n"
            "- failure_type: one of selector_changed, timing_issue, api_changed, "
            "data_state_changed, assertion_wrong, unknown\n"
            "- confidence: float 0-1\n"
            "- fix_type: one of update_selector, add_wait, increase_timeout, "
            "update_assertion, update_test_data, none\n"
            "- old_value: the current (broken) value, or null\n"
            "- new_value: the suggested replacement, or null\n"
            "- explanation: short human-readable reason\n\n"
            "Return ONLY the JSON object, no markdown fences, no extra text."
        )

    async def execute(self, state: dict) -> dict:
        """LangGraph-compatible entry: expects ``spec`` and ``result`` in state."""
        spec_data = state.get("spec")
        result_data = state.get("result")
        if not spec_data or not result_data:
            state["error"] = "Missing 'spec' or 'result' in state for healing"
            return state

        spec = TestSpec.from_dict(spec_data) if isinstance(spec_data, dict) else spec_data
        result = (
            TestResult(
                test_id=result_data.get("test_id", spec.id),
                status=TestStatus(result_data.get("status", "failed")),
                error_message=result_data.get("error_message"),
            )
            if isinstance(result_data, dict)
            else result_data
        )

        healed = await self.heal(spec, result)
        if healed:
            state["healed_spec"] = healed.to_dict()
        else:
            state["healed_spec"] = None
        return state

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def heal(self, spec: TestSpec, failed_result: TestResult) -> TestSpec | None:
        """Attempt to heal a failing test.

        1. Check PatternStore for a cached fix.
        2. If no cached fix, ask Claude to diagnose + suggest a fix.
        3. Apply the fix to the spec.
        4. Store the fix in PatternStore for future use.
        5. Return the healed TestSpec, or None if unfixable.
        """
        error_msg = failed_result.error_message or ""

        self.logger.info(
            "heal_start",
            test_id=spec.id,
            test_name=spec.name,
            error_preview=error_msg[:120],
        )

        # ---- 1. Check PatternStore for known fixes ----
        for ftype in FailureType:
            cached = await self.pattern_store.find_patterns(ftype.value, error_msg, limit=1)
            if cached:
                self.logger.info(
                    "cached_pattern_found",
                    failure_type=ftype.value,
                    fix=cached[0]["fix"][:80],
                )
                return self._apply_cached_fix(spec, ftype, cached[0])

        # ---- 2. Ask Claude for a diagnosis ----
        diagnosis = await self._diagnose(spec, failed_result)
        if diagnosis is None:
            self.logger.warning("diagnosis_failed", test_id=spec.id)
            return None

        failure_type = FailureType(diagnosis.get("failure_type", "unknown"))
        fix_type = FixType(diagnosis.get("fix_type", "none"))
        confidence = float(diagnosis.get("confidence", 0.0))
        old_value = diagnosis.get("old_value")
        new_value = diagnosis.get("new_value")
        explanation = diagnosis.get("explanation", "")

        self.logger.info(
            "diagnosis_complete",
            failure_type=failure_type.value,
            fix_type=fix_type.value,
            confidence=confidence,
            explanation=explanation[:120],
        )

        # If confidence is too low or no fix, bail
        if confidence < self.auto_heal_threshold or fix_type == FixType.NONE:
            self.logger.info(
                "heal_skipped",
                reason="low_confidence" if confidence < self.auto_heal_threshold else "no_fix",
                confidence=confidence,
            )
            return None

        # ---- 3. Apply the fix ----
        healed = self._apply_fix(spec, fix_type, old_value, new_value)

        # ---- 4. Store for future reuse ----
        if healed is not None:
            fix_desc = json.dumps({"fix_type": fix_type.value, "old": old_value, "new": new_value})
            self.pattern_store.add_pattern(failure_type.value, error_msg, fix_desc)

            # ---- 5. Notify other agents about the heal ----
            await self._broadcast(
                topic="test_healed",
                payload={
                    "test_id": spec.id,
                    "test_name": spec.name,
                    "failure_type": failure_type.value,
                    "fix_type": fix_type.value,
                    "confidence": confidence,
                },
            )
            self.logger.info("heal_success", test_id=spec.id)

        return healed

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _diagnose(self, spec: TestSpec, result: TestResult) -> dict | None:
        """Ask Claude to diagnose the failure, using reflexion for quality.

        Uses ``_call_ai_with_reflexion()`` to self-critique the diagnosis
        and refine it if the initial quality is below 0.8.
        """
        user_prompt = (
            f"Test: {spec.name}\n"
            f"Description: {spec.description}\n\n"
            f"Steps:\n{json.dumps([s.to_dict() for s in spec.steps], indent=2)}\n\n"
            f"Assertions:\n{json.dumps([a.to_dict() for a in spec.assertions], indent=2)}\n\n"
            f"Error message:\n{result.error_message or 'No error message'}\n\n"
            f"Steps passed: {result.steps_passed}, Steps failed: {result.steps_failed}\n\n"
            "Diagnose the root cause and suggest a concrete fix."
        )

        critique_prompt = (
            "Evaluate this test failure diagnosis. Check:\n"
            "1. Does failure_type accurately match the error message?\n"
            "2. Is the fix_type appropriate for that failure type?\n"
            "3. Are old_value and new_value specific and correct?\n"
            "4. Is the confidence score justified?\n\n"
            "Respond with JSON:\n"
            '{"quality_score": 0.0-1.0, "issues": ["..."], "strengths": ["..."]}'
        )

        try:
            raw = await self._call_ai_with_reflexion(
                messages=[{"role": "user", "content": user_prompt}],
                critique_prompt=critique_prompt,
                quality_threshold=0.8,
                max_refinements=2,
                json_mode=True,
            )
            return self._parse_json(raw)
        except Exception:
            self.logger.exception("ai_diagnosis_error")
            return None

    @staticmethod
    def _parse_json(text: str) -> dict | None:
        """Best-effort JSON extraction from AI response."""
        # Try direct parse
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            pass

        # Try extracting from markdown fences
        match = re.search(r"```(?:json)?\s*([\s\S]*?)```", text or "")
        if match:
            try:
                return json.loads(match.group(1))
            except (json.JSONDecodeError, TypeError):
                pass

        return None

    def _apply_fix(
        self,
        spec: TestSpec,
        fix_type: FixType,
        old_value: str | None,
        new_value: str | None,
    ) -> TestSpec | None:
        """Apply a fix to a TestSpec, returning a new (healed) copy."""
        healed = copy.deepcopy(spec)

        if fix_type == FixType.UPDATE_SELECTOR:
            if not old_value or not new_value:
                return None
            updated = False
            for step in healed.steps:
                if step.target == old_value:
                    step.target = new_value
                    updated = True
                    break
            for assertion in healed.assertions:
                if assertion.target == old_value:
                    assertion.target = new_value
                    updated = True
                    break
            if not updated:
                return None

        elif fix_type == FixType.ADD_WAIT:
            # Insert a wait step before the failing step
            from src.storage.models import TestStep

            failing_idx = max(0, spec.steps_failed_index(healed) if hasattr(spec, "steps_failed_index") else 0)
            timeout = int(new_value) if new_value and new_value.isdigit() else 5000
            wait_step = TestStep(action="wait", target=old_value or "", timeout=timeout)
            healed.steps.insert(failing_idx, wait_step)

        elif fix_type == FixType.INCREASE_TIMEOUT:
            timeout = int(new_value) if new_value and new_value.isdigit() else 10000
            for step in healed.steps:
                if old_value and step.target == old_value:
                    step.timeout = timeout
                    break
            else:
                # Increase timeout on all steps
                for step in healed.steps:
                    step.timeout = timeout

        elif fix_type == FixType.UPDATE_ASSERTION:
            if not old_value or not new_value:
                return None
            for assertion in healed.assertions:
                if assertion.expected == old_value:
                    assertion.expected = new_value
                    break

        elif fix_type == FixType.UPDATE_TEST_DATA:
            if not old_value or not new_value:
                return None
            for step in healed.steps:
                if step.value == old_value:
                    step.value = new_value
                    break

        elif fix_type == FixType.NONE:
            return None

        return healed

    def _apply_cached_fix(
        self,
        spec: TestSpec,
        failure_type: FailureType,
        cached: dict,
    ) -> TestSpec | None:
        """Apply a cached pattern fix to a TestSpec."""
        fix_raw = cached.get("fix", "")
        try:
            fix_data = json.loads(fix_raw) if isinstance(fix_raw, str) else fix_raw
        except (json.JSONDecodeError, TypeError):
            return None

        fix_type = FixType(fix_data.get("fix_type", "none"))
        old_value = fix_data.get("old")
        new_value = fix_data.get("new")

        return self._apply_fix(spec, fix_type, old_value, new_value)
