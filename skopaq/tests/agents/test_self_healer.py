"""Tests for SelfHealerAgent — diagnosis, cached-pattern use, unfixable failures."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.self_healer import FailureType, FixType, SelfHealerAgent
from src.healing.pattern_store import PatternStore
from src.storage.models import TestResult, TestSpec, TestStatus, TestStep, TestAssertion


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_spec(**overrides) -> TestSpec:
    """Build a minimal TestSpec with sensible defaults."""
    defaults = dict(
        id="test-login",
        name="Login Flow",
        description="Verify login",
        steps=[
            TestStep(action="goto", target="/login"),
            TestStep(action="fill", target="#email", value="user@test.com"),
            TestStep(action="fill", target="#password", value="secret"),
            TestStep(action="click", target="#login-btn"),
        ],
        assertions=[
            TestAssertion(type="url_matches", expected="/dashboard"),
            TestAssertion(type="element_visible", target=".welcome-msg"),
        ],
        tags=["auth"],
    )
    defaults.update(overrides)
    return TestSpec(**defaults)


def _make_result(spec: TestSpec, error: str, **overrides) -> TestResult:
    """Build a TestResult representing a failure."""
    defaults = dict(
        test_id=spec.id,
        status=TestStatus.FAILED,
        error_message=error,
        steps_passed=2,
        steps_failed=1,
    )
    defaults.update(overrides)
    return TestResult(**defaults)


def _diagnosis_json(
    failure_type: str = "selector_changed",
    fix_type: str = "update_selector",
    confidence: float = 0.95,
    old_value: str = "#login-btn",
    new_value: str = "#sign-in-btn",
    explanation: str = "Button was renamed in latest refactor",
) -> str:
    return json.dumps({
        "failure_type": failure_type,
        "fix_type": fix_type,
        "confidence": confidence,
        "old_value": old_value,
        "new_value": new_value,
        "explanation": explanation,
    })


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestSelfHealerAgent:

    @patch("src.core.config.get_settings")
    async def test_healer_diagnoses_selector_failure(self, mock_settings):
        """AI returns a selector fix — verify healed spec has updated target."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent()

        call_count = 0

        async def mock_complete(**kwargs):
            nonlocal call_count
            call_count += 1
            # First call: initial diagnosis
            # Second call: reflexion critique (returns high quality so no refinement)
            if call_count == 1:
                return _diagnosis_json()
            return json.dumps({
                "quality_score": 0.95,
                "issues": [],
                "strengths": ["correct diagnosis"],
            })

        agent.ai.complete = mock_complete

        spec = _make_spec()
        result = _make_result(spec, "Element #login-btn not found")

        healed = await agent.heal(spec, result)

        assert healed is not None
        # The step that targeted #login-btn should now target #sign-in-btn
        targets = [s.target for s in healed.steps]
        assert "#sign-in-btn" in targets
        assert "#login-btn" not in targets

        # AI called at least twice: initial diagnosis + reflexion critique
        assert call_count >= 2

    @patch("src.core.config.get_settings")
    async def test_healer_uses_cached_pattern(self, mock_settings):
        """PatternStore has a match — AI should NOT be called."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        store = PatternStore()
        fix_payload = json.dumps({
            "fix_type": "update_selector",
            "old": "#login-btn",
            "new": "#sign-in-btn",
        })
        store.add_pattern("selector_changed", "#login-btn not found", fix_payload)

        agent = SelfHealerAgent(pattern_store=store)
        agent.ai.complete = AsyncMock(return_value="SHOULD NOT BE CALLED")

        spec = _make_spec()
        result = _make_result(spec, "Element #login-btn not found on page")

        healed = await agent.heal(spec, result)

        assert healed is not None
        targets = [s.target for s in healed.steps]
        assert "#sign-in-btn" in targets

        # AI was never invoked
        agent.ai.complete.assert_not_awaited()

    @patch("src.core.config.get_settings")
    async def test_healer_returns_none_for_unfixable(self, mock_settings):
        """AI says confidence is too low / fix_type=none — returns None."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent()
        agent.ai.complete = AsyncMock(return_value=_diagnosis_json(
            failure_type="unknown",
            fix_type="none",
            confidence=0.2,
            old_value=None,
            new_value=None,
            explanation="Cannot determine the root cause",
        ))

        spec = _make_spec()
        result = _make_result(spec, "Unexpected server error 500")

        healed = await agent.heal(spec, result)
        assert healed is None

    @patch("src.core.config.get_settings")
    async def test_healer_stores_fix_in_pattern_store(self, mock_settings):
        """After a successful AI-driven heal, the fix is stored for future reuse."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        store = PatternStore()
        agent = SelfHealerAgent(pattern_store=store)
        agent.ai.complete = AsyncMock(return_value=_diagnosis_json())

        spec = _make_spec()
        result = _make_result(spec, "Element #login-btn not found")

        healed = await agent.heal(spec, result)
        assert healed is not None

        # PatternStore should now have one cached pattern
        assert len(store._cache) == 1
        assert store._cache[0]["failure_type"] == "selector_changed"

    @patch("src.core.config.get_settings")
    async def test_healer_timing_issue_adds_wait(self, mock_settings):
        """Timing issue fix inserts a wait step."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent()
        agent.ai.complete = AsyncMock(return_value=_diagnosis_json(
            failure_type="timing_issue",
            fix_type="add_wait",
            confidence=0.9,
            old_value="#login-btn",
            new_value="10000",
            explanation="Element loads asynchronously",
        ))

        spec = _make_spec()
        result = _make_result(spec, "Timeout waiting for #login-btn")

        healed = await agent.heal(spec, result)
        assert healed is not None
        # Should have one more step than original
        assert len(healed.steps) == len(spec.steps) + 1
        wait_steps = [s for s in healed.steps if s.action == "wait"]
        assert len(wait_steps) == 1
        assert wait_steps[0].timeout == 10000

    @patch("src.core.config.get_settings")
    async def test_healer_low_confidence_returns_none(self, mock_settings):
        """If confidence is below threshold, heal returns None."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent(auto_heal_threshold=0.9)
        agent.ai.complete = AsyncMock(return_value=_diagnosis_json(
            confidence=0.5,
        ))

        spec = _make_spec()
        result = _make_result(spec, "Element #login-btn not found")

        healed = await agent.heal(spec, result)
        assert healed is None

    @patch("src.core.config.get_settings")
    async def test_execute_updates_state(self, mock_settings):
        """execute() reads spec/result from state and writes healed_spec."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent()
        agent.ai.complete = AsyncMock(return_value=_diagnosis_json())

        spec = _make_spec()
        result = _make_result(spec, "Element #login-btn not found")

        state = {
            "spec": spec.to_dict(),
            "result": result.to_dict(),
        }
        updated = await agent.execute(state)

        assert "healed_spec" in updated
        assert updated["healed_spec"] is not None
        assert isinstance(updated["healed_spec"], dict)

    @patch("src.core.config.get_settings")
    async def test_execute_missing_state_keys(self, mock_settings):
        """execute() sets error when spec or result missing from state."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent()
        state = await agent.execute({})

        assert "error" in state
        assert "Missing" in state["error"]

    @patch("src.core.config.get_settings")
    async def test_healer_handles_ai_error_gracefully(self, mock_settings):
        """If AI call throws, heal returns None without crashing."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent()
        agent.ai.complete = AsyncMock(side_effect=Exception("API timeout"))

        spec = _make_spec()
        result = _make_result(spec, "Element not found")

        healed = await agent.heal(spec, result)
        assert healed is None

    @patch("src.core.config.get_settings")
    async def test_system_prompt(self, mock_settings):
        """System prompt mentions diagnosis and JSON output."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = SelfHealerAgent()
        prompt = agent._get_system_prompt()
        assert "failure_type" in prompt
        assert "JSON" in prompt
