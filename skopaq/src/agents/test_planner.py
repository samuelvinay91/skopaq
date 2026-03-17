"""Test Planner Agent — generates test specifications from discovery results.

Takes the output of AutoDiscoveryAgent (pages, forms, flows) and produces
a prioritised list of TestSpec objects ready for execution.
"""

from __future__ import annotations

import json

from src.agents.base import BaseAgent
from src.storage.models import TestAssertion, TestSpec, TestStep


class TestPlannerAgent(BaseAgent):
    """Create executable test specifications from app-discovery data.

    Typical flow::

        discovery = await auto_discovery.discover("http://localhost:3000")
        specs = await planner.plan(discovery.to_dict())
    """

    def _get_system_prompt(self) -> str:
        return (
            "You are an expert test architect specialising in E2E test planning.\n\n"
            "Your task is to create comprehensive, executable test specifications that cover:\n"
            "1. Happy-path scenarios\n"
            "2. Error handling and edge cases\n"
            "3. Input validation\n"
            "4. Authentication / authorisation checks\n"
            "5. Data-integrity validations\n\n"
            "For each test provide:\n"
            "- A clear, unique ID and descriptive name\n"
            "- Step-by-step actions using these verbs: goto, click, fill, select, "
            "hover, wait, screenshot, scroll, press_key\n"
            "- Specific assertions with element selectors and expected values\n"
            "- Preconditions and cleanup steps\n\n"
            "Use CSS selectors that are specific, robust (prefer data-testid, id, "
            "role over classes), and readable.\n\n"
            "Output must be valid JSON."
        )

    # ------------------------------------------------------------------
    # Core public API
    # ------------------------------------------------------------------

    async def plan(
        self,
        discovery: dict,
        *,
        max_tests_per_surface: int = 3,
    ) -> list[TestSpec]:
        """Generate test specs from discovery data.

        Args:
            discovery: A dict as returned by ``DiscoveryResult.to_dict()``.
                       Expected keys: ``pages``, ``flows``, ``test_suggestions``,
                       ``app_url``.
            max_tests_per_surface: Maximum tests to generate per discovered surface.

        Returns:
            A priority-sorted list of :class:`TestSpec` objects.
        """
        n_flows = len(discovery.get("flows", []))
        n_pages = len(discovery.get("pages", []))
        self.logger.info("planning_tests", pages=n_pages, flows=n_flows)

        # For large apps, limit tests per surface to keep within token budget
        effective_max = min(max_tests_per_surface, 2) if n_flows > 5 else max_tests_per_surface

        prompt = self._build_prompt(discovery, effective_max)

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=16384,
        )

        specs = self._parse_response(raw)

        # If JSON was truncated, fall back to test_suggestions from discovery
        if not specs:
            specs = self._specs_from_suggestions(discovery)

        # Sort by priority: critical → high → medium → low
        priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        specs.sort(key=lambda s: priority_order.get(
            s.tags[0] if s.tags else "medium", 4
        ))

        self.logger.info("planning_complete", spec_count=len(specs))
        return specs

    def _specs_from_suggestions(self, discovery: dict) -> list[TestSpec]:
        """Fallback: convert raw test_suggestions into TestSpec objects."""
        suggestions = discovery.get("test_suggestions", [])
        if not suggestions:
            return []
        self.logger.info("planning_fallback_from_suggestions", count=len(suggestions))
        return [self._dict_to_spec(s) for s in suggestions]

    async def execute(self, state: dict) -> dict:
        """Pipeline-compatible entry point.

        Reads ``state["discovery"]`` (a dict) and writes ``state["test_specs"]``
        (a list of TestSpec dicts).
        """
        discovery = state.get("discovery")
        if not discovery:
            state["error"] = "No discovery data in state — run AutoDiscoveryAgent first"
            return state

        max_tests = state.get("max_tests_per_surface", 3)
        specs = await self.plan(discovery, max_tests_per_surface=max_tests)

        state["test_specs"] = [s.to_dict() for s in specs]
        return state

    # ------------------------------------------------------------------
    # Prompt construction
    # ------------------------------------------------------------------

    def _build_prompt(self, discovery: dict, max_tests_per_surface: int) -> str:
        parts: list[str] = [
            "Create comprehensive E2E test specifications for the following discovered surfaces.",
            "",
        ]

        app_url = discovery.get("app_url", "")
        if app_url:
            parts.append(f"APP URL: {app_url}")
            parts.append("")

        pages = discovery.get("pages", [])
        if pages:
            parts.append("DISCOVERED PAGES:")
            parts.append(json.dumps(pages, indent=2))
            parts.append("")

        flows = discovery.get("flows", [])
        if flows:
            parts.append("IDENTIFIED FLOWS:")
            parts.append(json.dumps(flows, indent=2))
            parts.append("")

        suggestions = discovery.get("test_suggestions", [])
        if suggestions:
            parts.append("EXISTING TEST SUGGESTIONS (refine these):")
            parts.append(json.dumps(suggestions, indent=2))
            parts.append("")

        parts.extend([
            f"Generate up to {max_tests_per_surface} tests per surface.",
            "Focus on critical paths and high-impact scenarios.",
            "",
            "Respond with a JSON array of test objects.  Each object must have:",
            '  "id", "name", "description", "priority" (critical|high|medium|low),',
            '  "steps" (array of {action, target, value?}),',
            '  "assertions" (array of {type, target?, expected?}),',
            '  "tags" (array of strings).',
            "",
            "Example element:",
            json.dumps({
                "id": "login-happy-path",
                "name": "Login happy path",
                "description": "Verify successful login with valid credentials",
                "priority": "critical",
                "steps": [
                    {"action": "goto", "target": "/login"},
                    {"action": "fill", "target": "#email", "value": "user@test.com"},
                    {"action": "fill", "target": "#password", "value": "secret"},
                    {"action": "click", "target": "button[type=submit]"},
                ],
                "assertions": [
                    {"type": "url_matches", "expected": "/dashboard"},
                    {"type": "element_visible", "target": ".welcome-message"},
                ],
                "tags": ["auth", "critical-path"],
            }, indent=2),
        ])

        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Response parsing
    # ------------------------------------------------------------------

    def _parse_response(self, raw: str) -> list[TestSpec]:
        """Parse the AI response text into ``TestSpec`` objects."""
        # Strip markdown code fences if present
        text = raw.strip()
        if text.startswith("```"):
            # Remove opening fence (possibly ```json)
            text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if text.endswith("```"):
            text = text[: text.rfind("```")]
        text = text.strip()

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            self.logger.warning("json_parse_failed", raw_length=len(raw))
            return []

        items: list[dict] = []
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            items = data.get("tests", [])

        specs: list[TestSpec] = []
        for item in items:
            specs.append(self._dict_to_spec(item))
        return specs

    @staticmethod
    def _dict_to_spec(d: dict) -> TestSpec:
        """Convert a single JSON dict into a ``TestSpec``."""
        steps = [
            TestStep(
                action=s.get("action", ""),
                target=s.get("target", ""),
                value=s.get("value"),
                timeout=s.get("timeout", 5000),
            )
            for s in d.get("steps", [])
        ]
        assertions = [
            TestAssertion(
                type=a.get("type", ""),
                target=a.get("target"),
                expected=a.get("expected"),
            )
            for a in d.get("assertions", [])
        ]
        return TestSpec(
            id=d.get("id", ""),
            name=d.get("name", ""),
            description=d.get("description", ""),
            steps=steps,
            assertions=assertions,
            tags=d.get("tags", []),
        )
