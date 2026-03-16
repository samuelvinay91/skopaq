"""MCP tool implementations for Skopaq."""
from src.core.pipeline import Pipeline
from src.export import ExportEngine, ExportConfig


class SkopaqTools:
    """Tool implementations called by MCP server."""

    def __init__(self, api_key: str | None = None):
        self.pipeline = Pipeline(api_key=api_key)
        self.export_engine = ExportEngine()
        self._last_run = None

    async def discover(self, url: str) -> dict:
        """Crawl app and return discovered flows."""
        from src.agents.auto_discovery import AutoDiscoveryAgent

        agent = AutoDiscoveryAgent(api_key=self.pipeline.api_key)
        result = await agent.discover(url)
        return result.to_dict()

    async def generate(self, discovery: dict) -> list[dict]:
        """Generate test specs from discovered flows."""
        from src.agents.test_planner import TestPlannerAgent

        planner = TestPlannerAgent(api_key=self.pipeline.api_key)
        specs = await planner.plan(discovery)
        return [s.to_dict() for s in specs]

    async def export(
        self,
        specs: list[dict],
        framework: str = "playwright",
        language: str = "python",
    ) -> list[dict]:
        """Export test specs to framework code."""
        config = ExportConfig(language=language, framework=framework)
        results = self.export_engine.export_batch(specs, config)
        return [
            {"success": r.success, "code": r.code, "file_extension": r.file_extension}
            for r in results
        ]

    async def run(self, url: str, framework: str | None = None) -> dict:
        """Full pipeline: discover -> generate -> execute -> heal."""
        result = await self.pipeline.run(url, framework=framework)
        self._last_run = result
        return {
            "run_id": result.id,
            "status": result.status,
            "passed": result.passed,
            "failed": result.failed,
            "healed": result.healed,
            "total": len(result.results),
        }

    async def status(self) -> dict:
        """Current test suite health."""
        if not self._last_run:
            return {"status": "no_runs"}
        r = self._last_run
        return {
            "run_id": r.id,
            "status": r.status,
            "passed": r.passed,
            "failed": r.failed,
            "healed": r.healed,
        }

    async def heal(self, test_id: str | None = None) -> dict:
        """Re-heal failed tests from last run."""
        if not self._last_run:
            return {"error": "No previous run to heal"}
        return {"status": "heal_requested", "test_id": test_id}
