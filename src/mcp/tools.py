"""MCP tool implementations for Skopaq."""
from src.export import ExportEngine, ExportConfig


class SkopaqTools:
    """Tool implementations called by MCP server."""

    def __init__(self):
        self.export_engine = ExportEngine()
        self._last_run = None

    async def discover(self, url: str) -> dict:
        """Crawl app and return discovered flows."""
        from src.agents.auto_discovery import AutoDiscoveryAgent

        agent = AutoDiscoveryAgent()
        result = await agent.discover(url)
        return result.to_dict()

    async def generate(self, discovery: dict) -> list[dict]:
        """Generate test specs from discovered flows."""
        from src.agents.test_planner import TestPlannerAgent

        planner = TestPlannerAgent()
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
        """Full pipeline via LangGraph supervisor."""
        from src.orchestrator.supervisor import create_supervisor_graph, create_initial_state

        graph = create_supervisor_graph()
        initial_state = create_initial_state(app_url=url)
        result = await graph.ainvoke(initial_state)

        self._last_run = result
        return {
            "status": "completed" if result.get("task_complete") else "error",
            "passed": result.get("passed_count", 0),
            "failed": result.get("failed_count", 0),
            "total_cost": result.get("total_cost", 0.0),
            "error": result.get("error"),
        }

    async def status(self) -> dict:
        """Current test suite health."""
        if not self._last_run:
            return {"status": "no_runs"}
        r = self._last_run
        return {
            "status": "completed" if r.get("task_complete") else "error",
            "passed": r.get("passed_count", 0),
            "failed": r.get("failed_count", 0),
            "total_cost": r.get("total_cost", 0.0),
        }

    async def heal(self, test_id: str | None = None) -> dict:
        """Re-heal failed tests from last run."""
        if not self._last_run:
            return {"error": "No previous run to heal"}
        return {"status": "heal_requested", "test_id": test_id}
