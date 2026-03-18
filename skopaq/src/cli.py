"""Skopaq CLI — command-line interface for test automation."""
import asyncio
import json
import os
import re
import sys
import uuid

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
@click.option("--username", "-u", default=None, help="Auth username/email")
@click.option("--password", "-p", default=None, help="Auth password")
@click.option("--quiet", "-q", is_flag=True, help="Minimal output (no live TUI)")
@click.option("--json-output", "--json", "json_output", is_flag=True,
              help="Output machine-readable JSON summary (implies --quiet)")
@click.option("--report-format", "-r", default="html",
              type=click.Choice(["json", "markdown", "html", "junit"], case_sensitive=False),
              help="Report format (default: html)")
@click.option("--report-dir", default="./output/reports", help="Directory for report files")
@click.option("--budget", type=float, default=15.0, help="Budget limit in USD (default: $15)")
@click.option("--max-pages", default=200, help="Maximum pages to discover (default: 200)")
@click.option("--interactive", is_flag=True, help="Enable interactive prompts during discovery")
@click.option("--focus", default=None, help="Comma-separated focus areas (e.g., checkout,auth)")
@click.option("--skip", "skip_areas", default=None, help="Comma-separated areas to skip")
def run(
    url: str,
    framework: str,
    output_dir: str,
    username: str | None,
    password: str | None,
    quiet: bool,
    json_output: bool,
    report_format: str,
    report_dir: str,
    budget: float,
    max_pages: int,
    interactive: bool,
    focus: str | None,
    skip_areas: str | None,
):
    """Run full pipeline: discover → generate → execute → heal."""
    if json_output:
        quiet = True

    async def _run():
        from src.orchestrator.supervisor import create_supervisor_graph, create_initial_state
        from src.cli_ui import run_pipeline_with_ui, console

        # Generate a run ID for history tracking
        run_id = str(uuid.uuid4())

        # If credentials provided upfront, build auth config
        auth_config = None
        if username and password:
            auth_config = {
                "auth_type": "form",
                "username": username,
                "password": password,
                "login_url": "",
            }

        graph = create_supervisor_graph()
        state = create_initial_state(url, auth_config=auth_config)
        state["run_id"] = run_id
        state["interaction_mode"] = "interactive" if interactive else "autonomous"
        state["exploration_config"] = {
            "budget": budget,
            "max_pages": max_pages,
            "focus": focus.split(",") if focus else None,
            "skip": skip_areas.split(",") if skip_areas else None,
        }

        # --- Run with live TUI or quiet mode ---
        graph_config = {"recursion_limit": 50}
        if quiet or not sys.stdout.isatty():
            if not json_output:
                click.echo(f"Running pipeline against {url}...")
            result = await graph.ainvoke(state, config=graph_config)
        else:
            result = await run_pipeline_with_ui(graph, state, url, config=graph_config)

        # --- HITL: auth detected, no credentials ---
        if result.get("needs_auth_input"):
            login_url = result.get("login_url", url)

            if json_output:
                click.echo(json.dumps({
                    "status": "auth_required",
                    "login_url": login_url,
                    "message": "Re-run with --username and --password",
                }))
                return

            console.print()
            console.print("[bold yellow]⚠  Authentication Required[/]")
            console.print(f"   Login page detected at: [cyan]{login_url}[/]")
            console.print("   The app requires authentication to test behind the login.\n")

            if not sys.stdin.isatty():
                console.print("   [dim]No TTY available for interactive prompt.[/]")
                console.print("   Re-run with: [bold]skopaq run URL --username USER --password PASS[/]")
                console.print("\n[red]Pipeline stopped — cannot test without authentication.[/]")
                return

            if not click.confirm("   Do you want to provide credentials?", default=True):
                console.print("\n[red]Pipeline stopped — cannot test without authentication.[/]")
                return

            auth_user = click.prompt("   Username / Email")
            auth_pass = click.prompt("   Password", hide_input=True)

            # Optional: let user customize selectors
            console.print(
                "\n   [dim]Default selectors: email=#email, password=#password, "
                "submit=button[type=submit][/]"
            )
            if click.confirm("   Customize login form selectors?", default=False):
                user_sel = click.prompt("   Username selector", default="#email")
                pass_sel = click.prompt("   Password selector", default="#password")
                submit_sel = click.prompt("   Submit selector", default="button[type=submit]")
            else:
                user_sel = "#email"
                pass_sel = "#password"
                submit_sel = "button[type=submit]"

            auth_config = {
                "auth_type": "form",
                "username": auth_user,
                "password": auth_pass,
                "login_url": login_url,
                "username_selector": user_sel,
                "password_selector": pass_sel,
                "submit_selector": submit_sel,
            }

            console.print("\n[bold green]Resuming pipeline with authentication...[/]\n")

            # Re-run with auth config — full pipeline from scratch
            state = create_initial_state(url, auth_config=auth_config)
            state["run_id"] = run_id
            if quiet or not sys.stdout.isatty():
                result = await graph.ainvoke(state, config=graph_config)
            else:
                result = await run_pipeline_with_ui(graph, state, url, config=graph_config)

        # --- Generate report ---
        from src.reports.engine import ReportEngine

        report = ReportEngine.from_state(result)
        report_path = ReportEngine.write(report, report_dir, fmt=report_format)

        # --- Final summary ---
        passed = result.get("passed_count", 0)
        failed = result.get("failed_count", 0)
        healed = len(result.get("healed_specs") or [])
        cost = result.get("total_cost", 0.0)

        if json_output:
            summary = {
                "status": "completed",
                "run_id": run_id,
                "url": url,
                "passed": passed,
                "failed": failed,
                "healed": healed,
                "total_cost": round(cost, 4),
                "report_path": report_path,
                "test_results": result.get("test_results", []),
            }
            click.echo(json.dumps(summary, default=str))
            # Exit with code 1 if there are unhealed failures
            if failed > healed:
                sys.exit(1)
            return

        console.print()
        console.print("[bold]Pipeline complete[/]")

        from rich.table import Table
        summary = Table(show_header=False, box=None, padding=(0, 2))
        summary.add_column("label", style="dim")
        summary.add_column("value")

        summary.add_row("Run ID", f"[dim]{run_id[:8]}[/]")
        summary.add_row("Passed", f"[green]{passed}[/]")
        summary.add_row("Failed", f"[red]{failed}[/]" if failed else "[dim]0[/]")
        summary.add_row("Healed", f"[yellow]{healed}[/]" if healed else "[dim]0[/]")
        summary.add_row("Cost", f"[yellow]${cost:.4f}[/]")
        summary.add_row("Report", f"[cyan]{report_path}[/]")
        console.print(summary)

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
                safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", spec.name.lower())
                filename = f"test_{safe_name}{result.file_extension}"
                filepath = os.path.join(output_dir, filename)
                if not os.path.abspath(filepath).startswith(os.path.abspath(output_dir)):
                    click.echo(f"Skipped unsafe path: {spec.name}", err=True)
                    continue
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
    from src.core.tracing import setup_tracing
    from src.mcp.server import serve as start_server
    setup_tracing()
    click.echo(f"Starting Skopaq MCP server on {host}:{port}")
    start_server(host=host, port=port)


# ---------------------------------------------------------------------------
# History commands
# ---------------------------------------------------------------------------


@main.command()
@click.argument("url", required=False)
@click.option("--limit", "-n", default=20, help="Number of runs to show")
@click.option("--json-output", "--json", "json_output", is_flag=True, help="Output JSON")
def history(url: str | None, limit: int, json_output: bool):
    """Show past pipeline runs, optionally filtered by URL."""
    async def _run():
        from src.storage.database import Database
        from src.core.config import get_settings

        db = Database(get_settings().database_url)
        await db.connect()
        try:
            runs = await db.list_runs(app_url=url, limit=limit)
        finally:
            await db.disconnect()

        if json_output:
            click.echo(json.dumps(runs, default=str, indent=2))
            return

        if not runs:
            click.echo("No runs found.")
            return

        from rich.console import Console
        from rich.table import Table

        console = Console()
        table = Table(title="Pipeline Run History")
        table.add_column("ID", style="dim", width=8)
        table.add_column("URL", max_width=40)
        table.add_column("Status")
        table.add_column("Passed", justify="right", style="green")
        table.add_column("Failed", justify="right", style="red")
        table.add_column("Healed", justify="right", style="yellow")
        table.add_column("Cost", justify="right")
        table.add_column("Date")

        for r in runs:
            status_style = "green" if r["status"] == "completed" else "red"
            started = r["started_at"]
            date_str = started.strftime("%Y-%m-%d %H:%M") if hasattr(started, "strftime") else str(started)[:16]
            table.add_row(
                str(r["id"])[:8],
                r["app_url"],
                f"[{status_style}]{r['status']}[/]",
                str(r.get("passed_count", 0)),
                str(r.get("failed_count", 0)),
                str(r.get("healed_count", 0)),
                f"${r.get('total_cost', 0):.4f}",
                date_str,
            )

        console.print(table)

    asyncio.run(_run())


@main.command()
@click.argument("run1")
@click.argument("run2")
@click.option("--json-output", "--json", "json_output", is_flag=True, help="Output JSON")
def compare(run1: str, run2: str, json_output: bool):
    """Compare two pipeline runs to find regressions and fixes."""
    async def _run():
        from src.storage.database import Database
        from src.core.config import get_settings

        db = Database(get_settings().database_url)
        await db.connect()
        try:
            diff = await db.compare_runs(run1, run2)
        finally:
            await db.disconnect()

        if json_output:
            click.echo(json.dumps(diff, default=str, indent=2))
            return

        from rich.console import Console
        console = Console()

        console.print(f"\n[bold]Comparing[/] {run1[:8]} → {run2[:8]}\n")

        if diff["regressions"]:
            console.print(f"[red]Regressions ({len(diff['regressions'])}):[/]")
            for r in diff["regressions"]:
                console.print(f"  ✗ {r['test_id']}  ({r['was']} → {r['now']})")

        if diff["fixes"]:
            console.print(f"\n[green]Fixes ({len(diff['fixes'])}):[/]")
            for f in diff["fixes"]:
                console.print(f"  ✓ {f['test_id']}  ({f['was']} → {f['now']})")

        if diff["new_tests"]:
            console.print(f"\n[cyan]New tests ({len(diff['new_tests'])}):[/]")
            for t in diff["new_tests"]:
                console.print(f"  + {t}")

        if diff["removed_tests"]:
            console.print(f"\n[dim]Removed ({len(diff['removed_tests'])}):[/]")
            for t in diff["removed_tests"]:
                console.print(f"  - {t}")

        if not any([diff["regressions"], diff["fixes"], diff["new_tests"], diff["removed_tests"]]):
            console.print("[dim]No differences found.[/]")

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Resume command
# ---------------------------------------------------------------------------


@main.command()
@click.argument("run_id")
@click.option("--quiet", "-q", is_flag=True, help="Minimal output")
def resume(run_id: str, quiet: bool):
    """Resume a pipeline run from its last checkpoint."""
    async def _run():
        from src.orchestrator.supervisor import create_supervisor_graph
        from src.orchestrator.checkpointer import get_checkpointer, setup_checkpointer
        from src.cli_ui import run_pipeline_with_ui, console

        await setup_checkpointer()
        checkpointer = get_checkpointer()
        graph = create_supervisor_graph(checkpointer=checkpointer)

        # Load the checkpoint to get the URL for display
        graph_config = {
            "configurable": {"thread_id": run_id},
            "recursion_limit": 50,
        }

        # Get last checkpoint state
        checkpoint = await graph.aget_state(graph_config)
        if not checkpoint or not checkpoint.values:
            console.print(f"[red]No checkpoint found for run {run_id[:8]}[/]")
            console.print("[dim]The run may have completed or the checkpoint expired.[/]")
            return

        state = checkpoint.values
        url = state.get("app_url", "unknown")
        phase = state.get("current_phase", "unknown")

        console.print(f"[bold]Resuming run {run_id[:8]}[/]")
        console.print(f"  URL: [cyan]{url}[/]")
        console.print(f"  Phase: {phase}")
        console.print()

        if quiet or not sys.stdout.isatty():
            result = await graph.ainvoke(None, config=graph_config)
        else:
            result = await run_pipeline_with_ui(graph, state, url, config=graph_config)

        passed = result.get("passed_count", 0)
        failed = result.get("failed_count", 0)
        healed = len(result.get("healed_specs") or [])
        cost = result.get("total_cost", 0.0)

        console.print()
        console.print("[bold]Pipeline complete[/]")
        console.print(f"  Passed: [green]{passed}[/]  Failed: [red]{failed}[/]  "
                      f"Healed: [yellow]{healed}[/]  Cost: [yellow]${cost:.4f}[/]")

    asyncio.run(_run())


if __name__ == "__main__":
    main()
