"""Reporter Agent — generates test run reports."""
from __future__ import annotations

import json

from src.agents.base import BaseAgent


class ReporterAgent(BaseAgent):
    """Generates human-readable test reports from pipeline results."""

    DEFAULT_TIER = "fast"

    def _get_system_prompt(self) -> str:
        return (
            "You are a test report generator. Given test results, produce a clear "
            "Markdown report with: summary (pass/fail/healed counts), failed test details, "
            "healing history, timing, and cost breakdown. Be concise."
        )

    async def execute(self, state: dict) -> dict:
        results = state.get("test_results", [])
        passed = state.get("passed_count", 0)
        failed = state.get("failed_count", 0)
        cost = state.get("total_cost", 0.0)

        prompt = (
            f"Generate a Markdown test report.\n\n"
            f"Summary: {passed} passed, {failed} failed, "
            f"total cost: ${cost:.4f}\n\n"
            f"Results:\n{json.dumps(results, indent=2, default=str)}"
        )

        report = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
        )
        state["report"] = report
        return state
