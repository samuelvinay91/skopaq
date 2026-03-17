"""Skopaq CLI — command-line interface for test automation."""
import asyncio
import json
import click
import structlog

logger = structlog.get_logger()


@click.group()
@click.version_option(version="0.1.0", prog_name="skopaq")
def main():
    """Skopaq — autonomous E2E test automation."""
    pass


@main.command()
@click.argument("url")
@click.option("--max-pages", default=20, help="Maximum pages to crawl")
@click.option("--output", "-o", default=None, help="Output file (JSON)")
def discover(url: str, max_pages: int, output: str | None):
    """Crawl a web app and discover testable flows."""
    async def _run():
        from src.agents.auto_discovery import AutoDiscoveryAgent
        agent = AutoDiscoveryAgent()
        result = await agent.discover(url, max_pages=max_pages)
        data = result.to_dict()
        if output:
            with open(output, "w") as f:
                json.dump(data, f, indent=2)
            click.echo(f"Discovery saved to {output}")
        else:
            click.echo(json.dumps(data, indent=2))
        click.echo(f"\nDiscovered {result.total_pages_crawled} pages, {len(result.flows)} flows")
    asyncio.run(_run())


@main.command()
@click.argument("url")
@click.option("--framework", "-f", default="playwright", help="Export framework")
@click.option("--output-dir", "-o", default="./output/tests", help="Output directory")
def run(url: str, framework: str, output_dir: str):
    """Run full pipeline: discover → generate → execute → heal."""
    async def _run():
        from src.orchestrator.supervisor import create_supervisor_graph, create_initial_state
        graph = create_supervisor_graph()
        state = create_initial_state(url)
        result = await graph.ainvoke(state)
        passed = result.get("passed_count", 0)
        failed = result.get("failed_count", 0)
        healed = result.get("healed_count", 0)
        click.echo(f"\nPipeline complete: {passed} passed, {failed} failed, {healed} healed")
    asyncio.run(_run())


@main.command()
@click.argument("url")
@click.option("--framework", "-f", default="playwright", help="Target framework")
@click.option("--language", "-l", default="python", help="Target language")
@click.option("--output-dir", "-o", default="./output/tests", help="Output directory")
def export(url: str, framework: str, language: str, output_dir: str):
    """Discover app and export test files to a framework."""
    async def _run():
        from src.agents.auto_discovery import AutoDiscoveryAgent
        from src.agents.test_planner import TestPlannerAgent
        from src.export import ExportEngine, ExportConfig
        import os

        agent = AutoDiscoveryAgent()
        discovery = await agent.discover(url)

        planner = TestPlannerAgent()
        specs = await planner.plan(discovery.to_dict())

        engine = ExportEngine()
        config = ExportConfig(language=language, framework=framework)
        os.makedirs(output_dir, exist_ok=True)

        for spec in specs:
            result = engine.export(spec.to_dict(), config)
            if result.success:
                filename = f"test_{spec.name.lower().replace(' ', '_')}{result.file_extension}"
                filepath = os.path.join(output_dir, filename)
                with open(filepath, "w") as f:
                    f.write(result.code)
                click.echo(f"Exported: {filepath}")

        click.echo(f"\nExported {len(specs)} tests to {output_dir}")
    asyncio.run(_run())


@main.command()
@click.option("--host", default="0.0.0.0", help="Host to bind")
@click.option("--port", default=3100, help="Port to bind")
def serve(host: str, port: int):
    """Start the MCP server."""
    from src.mcp.server import serve as start_server
    click.echo(f"Starting Skopaq MCP server on {host}:{port}")
    start_server(host=host, port=port)


if __name__ == "__main__":
    main()
