"""NLP Test Creator — converts plain-English descriptions into TestSpec objects.

Inspired by testRigor: no code required, just describe what you want to test.

Usage::

    creator = NLPTestCreator()
    spec = await creator.create("Test that a user can add items to cart")
    specs = await creator.create_multiple([
        "Verify login with valid credentials",
        "Check that signup form validates email",
    ])
"""

from __future__ import annotations

import json

from src.agents.base import BaseAgent
from src.storage.models import TestAssertion, TestSpec, TestStep


class NLPTestCreator(BaseAgent):
    """Agent that turns natural-language descriptions into executable TestSpec objects."""

    def _get_system_prompt(self) -> str:
        return (
            "You are a QA automation expert. Convert plain-English test descriptions "
            "into executable test specifications.\n\n"
            "IMPORTANT GUIDELINES:\n"
            "1. Use semantic selectors when possible (button text, labels, placeholders)\n"
            "2. Include waits after navigation and form submissions\n"
            "3. Add assertions to verify expected outcomes\n"
            "4. Use realistic timing (wait for page loads)\n\n"
            "SELECTOR EXAMPLES:\n"
            '- "text=Login" - button with text "Login"\n'
            '- "placeholder=Email" - input with placeholder "Email"\n'
            '- "[data-testid=submit]" - element with test ID\n'
            "- \"h1:has-text('Welcome')\" - h1 containing text\n\n"
            "Output must be valid JSON."
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def create(
        self,
        description: str,
        *,
        context: str | None = None,
        app_url: str = "",
    ) -> TestSpec:
        """Create a single :class:`TestSpec` from a natural-language description.

        Args:
            description: Plain English, e.g. "Test that a user can add items to cart".
            context: Optional extra context about the app (routes, components).
            app_url: Base URL of the application under test.

        Returns:
            A populated :class:`TestSpec`.
        """
        self.logger.info("nlp_create", description=description[:100])

        prompt = self._build_prompt(description, context=context, app_url=app_url)

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            max_tokens=2048,
        )

        spec = self._parse_response(raw, original_description=description)
        self.logger.info(
            "nlp_create_done",
            spec_id=spec.id,
            steps=len(spec.steps),
            assertions=len(spec.assertions),
        )
        return spec

    async def create_multiple(
        self,
        descriptions: list[str],
        *,
        context: str | None = None,
        app_url: str = "",
    ) -> list[TestSpec]:
        """Create specs for several descriptions (sequentially).

        Args:
            descriptions: List of plain-English test descriptions.
            context: Shared context for all tests.
            app_url: Base URL of the application under test.

        Returns:
            List of :class:`TestSpec` objects, one per description.
        """
        specs: list[TestSpec] = []
        for desc in descriptions:
            spec = await self.create(desc, context=context, app_url=app_url)
            specs.append(spec)
        return specs

    async def execute(self, state: dict) -> dict:
        """Pipeline-compatible entry point.

        Reads ``state["descriptions"]`` (a list of strings) or
        ``state["description"]`` (a single string) and writes
        ``state["test_specs"]``.
        """
        descriptions = state.get("descriptions") or []
        single = state.get("description")
        if single and not descriptions:
            descriptions = [single]

        if not descriptions:
            state["error"] = "No description(s) provided in state"
            return state

        context = state.get("context")
        app_url = state.get("app_url", "")
        specs = await self.create_multiple(
            descriptions, context=context, app_url=app_url,
        )
        state["test_specs"] = [s.to_dict() for s in specs]
        return state

    # ------------------------------------------------------------------
    # Prompt construction
    # ------------------------------------------------------------------

    def _build_prompt(
        self,
        description: str,
        *,
        context: str | None = None,
        app_url: str = "",
    ) -> str:
        parts: list[str] = [
            "Convert this plain-English test description into an executable test specification.",
            "",
            f"TEST DESCRIPTION:\n{description}",
        ]

        if app_url:
            parts.append(f"\nAPP URL: {app_url}")

        if context:
            parts.append(f"\nAPP CONTEXT:\n{context}")

        parts.extend([
            "",
            "Respond with a single JSON object:",
            json.dumps({
                "id": "unique-test-id",
                "name": "Short descriptive name",
                "description": "What this test verifies",
                "steps": [
                    {"action": "goto", "target": "/path"},
                    {"action": "fill", "target": "selector", "value": "input value"},
                    {"action": "click", "target": "selector"},
                ],
                "assertions": [
                    {"type": "url_matches", "expected": "/expected"},
                    {"type": "element_visible", "target": "selector"},
                ],
                "tags": ["relevant", "tags"],
            }, indent=2),
        ])

        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Response parsing
    # ------------------------------------------------------------------

    def _parse_response(self, raw: str, *, original_description: str = "") -> TestSpec:
        """Parse the AI response into a single :class:`TestSpec`."""
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        if text.endswith("```"):
            text = text[: text.rfind("```")]
        text = text.strip()

        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            self.logger.warning("nlp_json_parse_failed", raw_length=len(raw))
            # Return a minimal spec with just the description
            return TestSpec(name="Generated test", description=original_description)

        steps = [
            TestStep(
                action=s.get("action", ""),
                target=s.get("target", ""),
                value=s.get("value"),
                timeout=s.get("timeout", 5000),
            )
            for s in data.get("steps", [])
        ]
        assertions = [
            TestAssertion(
                type=a.get("type", ""),
                target=a.get("target"),
                expected=a.get("expected"),
            )
            for a in data.get("assertions", [])
        ]

        return TestSpec(
            id=data.get("id", ""),
            name=data.get("name", "Generated test"),
            description=data.get("description", original_description),
            steps=steps,
            assertions=assertions,
            tags=data.get("tags", []),
        )
