"""Tests for the Skopaq CLI — all four commands plus edge cases."""
from __future__ import annotations

import json
import os
from unittest.mock import AsyncMock, MagicMock, patch

from click.testing import CliRunner

from src.cli import main
from src.storage.models import DiscoveredPage, DiscoveryResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_discovery() -> DiscoveryResult:
    return DiscoveryResult(
        pages=[
            DiscoveredPage(url="/", title="Home", elements=[], forms=[], links=["/about"]),
            DiscoveredPage(url="/about", title="About", elements=[], forms=[], links=["/"]),
        ],
        flows=[{"name": "Navigation", "steps": [{"page": "/", "action": "click about"}]}],
        test_suggestions=[],
        app_url="http://localhost:3000",
        total_pages_crawled=2,
    )


def _make_mock_graph(result: dict) -> MagicMock:
    """Create a mock graph with both ainvoke and astream."""
    mock_graph = MagicMock()
    mock_graph.ainvoke = AsyncMock(return_value=result)

    # astream yields {node_name: state_update} dicts, then {"__end__": result}
    async def _astream(state, config=None):
        yield {"supervisor": result}
        yield {"__end__": result}

    mock_graph.astream = _astream
    return mock_graph


# ---------------------------------------------------------------------------
# Help / version (existing — kept for coverage)
# ---------------------------------------------------------------------------

def test_cli_help():
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "discover" in result.output
    assert "run" in result.output
    assert "export" in result.output
    assert "serve" in result.output


def test_cli_version():
    runner = CliRunner()
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output


def test_discover_help():
    runner = CliRunner()
    result = runner.invoke(main, ["discover", "--help"])
    assert result.exit_code == 0
    assert "URL" in result.output
    assert "--max-pages" in result.output


def test_run_help():
    runner = CliRunner()
    result = runner.invoke(main, ["run", "--help"])
    assert result.exit_code == 0
    assert "--framework" in result.output
    assert "--quiet" in result.output


def test_export_help():
    runner = CliRunner()
    result = runner.invoke(main, ["export", "--help"])
    assert result.exit_code == 0
    assert "--language" in result.output


def test_serve_help():
    runner = CliRunner()
    result = runner.invoke(main, ["serve", "--help"])
    assert result.exit_code == 0
    assert "--port" in result.output


# ---------------------------------------------------------------------------
# Discover command
# ---------------------------------------------------------------------------


class TestDiscoverCommand:
    def test_discover_prints_json(self):
        discovery = _make_discovery()
        mock_agent = MagicMock()
        mock_agent.discover = AsyncMock(return_value=discovery)

        with patch("src.agents.auto_discovery.AutoDiscoveryAgent", return_value=mock_agent):
            runner = CliRunner()
            result = runner.invoke(main, ["discover", "http://localhost:3000"])

        assert result.exit_code == 0
        assert "Discovered 2 pages" in result.output
        assert "1 flows" in result.output
        # Output should contain valid JSON
        lines = result.output.strip().split("\n")
        # Find the JSON portion (before the summary line)
        json_text = "\n".join(lines[:-1])
        data = json.loads(json_text)
        assert data["app_url"] == "http://localhost:3000"
        assert len(data["pages"]) == 2

    def test_discover_saves_to_file(self, tmp_path):
        discovery = _make_discovery()
        mock_agent = MagicMock()
        mock_agent.discover = AsyncMock(return_value=discovery)

        outfile = str(tmp_path / "discovery.json")

        with patch("src.agents.auto_discovery.AutoDiscoveryAgent", return_value=mock_agent):
            runner = CliRunner()
            result = runner.invoke(main, ["discover", "http://localhost:3000", "-o", outfile])

        assert result.exit_code == 0
        assert f"Discovery saved to {outfile}" in result.output
        assert os.path.exists(outfile)

        with open(outfile) as f:
            data = json.load(f)
        assert data["total_pages_crawled"] == 2

    def test_discover_passes_max_pages(self):
        discovery = _make_discovery()
        mock_agent = MagicMock()
        mock_agent.discover = AsyncMock(return_value=discovery)

        with patch("src.agents.auto_discovery.AutoDiscoveryAgent", return_value=mock_agent):
            runner = CliRunner()
            result = runner.invoke(main, ["discover", "http://localhost:3000", "--max-pages", "5"])

        assert result.exit_code == 0
        mock_agent.discover.assert_called_once_with("http://localhost:3000", max_pages=5)

    def test_discover_requires_url(self):
        runner = CliRunner()
        result = runner.invoke(main, ["discover"])
        assert result.exit_code != 0
        assert "Missing argument" in result.output


# ---------------------------------------------------------------------------
# Run command (full pipeline)
# ---------------------------------------------------------------------------


class TestRunDeepDiscoveryOptions:
    """CLI run command should accept deep discovery flags."""

    def test_run_has_deep_discovery_options(self):
        runner = CliRunner()
        result = runner.invoke(main, ["run", "--help"])
        assert result.exit_code == 0
        assert "--budget" in result.output
        assert "--max-pages" in result.output
        assert "--interactive" in result.output
        assert "--focus" in result.output
        assert "--skip" in result.output

    def test_run_passes_exploration_config(self):
        """Deep discovery flags set interaction_mode and exploration_config in state."""
        mock_graph = _make_mock_graph({
            "passed_count": 1,
            "failed_count": 0,
            "healed_specs": [],
        })

        captured_state = {}

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://example.com"}

            # Capture the state dict passed to ainvoke
            original_ainvoke = mock_graph.ainvoke

            async def capture_ainvoke(state, config=None):
                captured_state.update(state)
                return await original_ainvoke(state, config=config)

            mock_graph.ainvoke = AsyncMock(side_effect=capture_ainvoke)

            runner = CliRunner()
            result = runner.invoke(main, [
                "run", "http://example.com",
                "--budget", "25.0",
                "--max-pages", "100",
                "--interactive",
                "--focus", "checkout,auth",
                "--skip", "blog,docs",
            ])

        assert result.exit_code == 0
        assert captured_state["interaction_mode"] == "interactive"
        assert captured_state["exploration_config"]["budget"] == 25.0
        assert captured_state["exploration_config"]["max_pages"] == 100
        assert captured_state["exploration_config"]["focus"] == ["checkout", "auth"]
        assert captured_state["exploration_config"]["skip"] == ["blog", "docs"]

    def test_run_default_exploration_config(self):
        """Without flags, defaults are applied."""
        mock_graph = _make_mock_graph({
            "passed_count": 0,
            "failed_count": 0,
            "healed_specs": [],
        })

        captured_state = {}

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://example.com"}

            original_ainvoke = mock_graph.ainvoke

            async def capture_ainvoke(state, config=None):
                captured_state.update(state)
                return await original_ainvoke(state, config=config)

            mock_graph.ainvoke = AsyncMock(side_effect=capture_ainvoke)

            runner = CliRunner()
            result = runner.invoke(main, ["run", "http://example.com"])

        assert result.exit_code == 0
        assert captured_state["interaction_mode"] == "autonomous"
        assert captured_state["exploration_config"]["budget"] == 15.0
        assert captured_state["exploration_config"]["max_pages"] == 200
        assert captured_state["exploration_config"]["focus"] is None
        assert captured_state["exploration_config"]["skip"] is None


class TestRunCommand:
    def test_run_invokes_pipeline(self):
        """CliRunner is non-TTY → quiet path → uses ainvoke."""
        mock_graph = _make_mock_graph({
            "passed_count": 5,
            "failed_count": 1,
            "healed_specs": [{"id": "healed-1"}],
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://localhost:3000"}

            runner = CliRunner()
            result = runner.invoke(main, ["run", "http://localhost:3000"])

        assert result.exit_code == 0
        assert "Pipeline complete" in result.output
        assert "5" in result.output  # passed
        assert "1" in result.output  # failed

    def test_run_quiet_flag(self):
        """--quiet explicitly disables live TUI."""
        mock_graph = _make_mock_graph({
            "passed_count": 3,
            "failed_count": 0,
            "healed_specs": [],
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://example.com"}

            runner = CliRunner()
            result = runner.invoke(main, ["run", "http://example.com", "-q"])

        assert result.exit_code == 0
        assert "Running pipeline" in result.output
        assert "Pipeline complete" in result.output

    def test_run_requires_url(self):
        runner = CliRunner()
        result = runner.invoke(main, ["run"])
        assert result.exit_code != 0

    def test_run_handles_zero_results(self):
        mock_graph = _make_mock_graph({
            "passed_count": 0,
            "failed_count": 0,
            "healed_specs": [],
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {}

            runner = CliRunner()
            result = runner.invoke(main, ["run", "http://example.com"])

        assert result.exit_code == 0
        assert "0" in result.output

    def test_run_with_credentials(self):
        """--username and --password skip HITL, pass auth_config directly."""
        mock_graph = _make_mock_graph({
            "passed_count": 2,
            "failed_count": 0,
            "healed_specs": [],
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://example.com"}

            runner = CliRunner()
            result = runner.invoke(main, [
                "run", "http://example.com",
                "--username", "user@test.com",
                "--password", "secret",
            ])

        assert result.exit_code == 0
        # Verify auth_config was passed
        call_args = mock_init.call_args
        assert call_args[1]["auth_config"]["auth_type"] == "form"
        assert call_args[1]["auth_config"]["username"] == "user@test.com"

    def test_run_hitl_no_tty(self):
        """When auth is detected but no TTY, shows non-interactive message."""
        mock_graph = _make_mock_graph({
            "needs_auth_input": True,
            "login_url": "https://app.example.com/login",
            "passed_count": 0,
            "failed_count": 0,
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "https://app.example.com"}

            runner = CliRunner()
            # CliRunner is non-TTY, so HITL prompting should be skipped
            result = runner.invoke(main, ["run", "https://app.example.com"])

        assert result.exit_code == 0
        assert "Authentication Required" in result.output
        assert "skopaq run URL --username USER --password PASS" in result.output


# ---------------------------------------------------------------------------
# Export command
# ---------------------------------------------------------------------------


class TestExportCommand:
    def test_export_creates_files(self, tmp_path):
        from src.storage.models import TestSpec, TestStep

        discovery = _make_discovery()
        specs = [
            TestSpec(
                name="Home page test",
                steps=[TestStep(action="goto", target="/")],
                tags=["smoke"],
            ),
        ]

        mock_discovery_agent = MagicMock()
        mock_discovery_agent.discover = AsyncMock(return_value=discovery)

        mock_planner = MagicMock()
        mock_planner.plan = AsyncMock(return_value=specs)

        mock_export_result = MagicMock()
        mock_export_result.success = True
        mock_export_result.code = "def test_home_page():\n    pass\n"
        mock_export_result.file_extension = ".py"

        mock_engine = MagicMock()
        mock_engine.export = MagicMock(return_value=mock_export_result)

        outdir = str(tmp_path / "tests")

        with patch("src.agents.auto_discovery.AutoDiscoveryAgent", return_value=mock_discovery_agent), \
             patch("src.agents.test_planner.TestPlannerAgent", return_value=mock_planner), \
             patch("src.export.ExportEngine", return_value=mock_engine):
            runner = CliRunner()
            result = runner.invoke(main, [
                "export", "http://localhost:3000",
                "-o", outdir,
                "-f", "playwright",
                "-l", "python",
            ])

        assert result.exit_code == 0
        assert "Exported" in result.output

        # Verify file was created
        files = os.listdir(outdir)
        assert len(files) == 1
        assert files[0].startswith("test_")
        assert files[0].endswith(".py")

    def test_export_skips_unsafe_names(self, tmp_path):
        from src.storage.models import TestSpec, TestStep

        discovery = _make_discovery()
        specs = [
            TestSpec(
                name="../../../etc/passwd",
                steps=[TestStep(action="goto", target="/")],
            ),
        ]

        mock_discovery_agent = MagicMock()
        mock_discovery_agent.discover = AsyncMock(return_value=discovery)

        mock_planner = MagicMock()
        mock_planner.plan = AsyncMock(return_value=specs)

        mock_export_result = MagicMock()
        mock_export_result.success = True
        mock_export_result.code = "malicious"
        mock_export_result.file_extension = ".py"

        mock_engine = MagicMock()
        mock_engine.export = MagicMock(return_value=mock_export_result)

        outdir = str(tmp_path / "tests")

        with patch("src.agents.auto_discovery.AutoDiscoveryAgent", return_value=mock_discovery_agent), \
             patch("src.agents.test_planner.TestPlannerAgent", return_value=mock_planner), \
             patch("src.export.ExportEngine", return_value=mock_engine):
            runner = CliRunner()
            result = runner.invoke(main, ["export", "http://localhost:3000", "-o", outdir])

        assert result.exit_code == 0
        # Path traversal chars get sanitized to underscores, so the file
        # should be created safely within the output dir
        if os.path.exists(outdir):
            for f in os.listdir(outdir):
                filepath = os.path.join(outdir, f)
                assert os.path.abspath(filepath).startswith(os.path.abspath(outdir))

    def test_export_handles_failed_export(self, tmp_path):
        from src.storage.models import TestSpec, TestStep

        discovery = _make_discovery()
        specs = [TestSpec(name="Test", steps=[TestStep(action="goto", target="/")])]

        mock_discovery_agent = MagicMock()
        mock_discovery_agent.discover = AsyncMock(return_value=discovery)

        mock_planner = MagicMock()
        mock_planner.plan = AsyncMock(return_value=specs)

        mock_export_result = MagicMock()
        mock_export_result.success = False

        mock_engine = MagicMock()
        mock_engine.export = MagicMock(return_value=mock_export_result)

        outdir = str(tmp_path / "tests")

        with patch("src.agents.auto_discovery.AutoDiscoveryAgent", return_value=mock_discovery_agent), \
             patch("src.agents.test_planner.TestPlannerAgent", return_value=mock_planner), \
             patch("src.export.ExportEngine", return_value=mock_engine):
            runner = CliRunner()
            result = runner.invoke(main, ["export", "http://localhost:3000", "-o", outdir])

        assert result.exit_code == 0
        # Failed exports don't write files
        if os.path.exists(outdir):
            assert len(os.listdir(outdir)) == 0

    def test_export_requires_url(self):
        runner = CliRunner()
        result = runner.invoke(main, ["export"])
        assert result.exit_code != 0
        assert "Missing argument" in result.output


# ---------------------------------------------------------------------------
# Serve command
# ---------------------------------------------------------------------------


class TestServeCommand:
    def test_serve_starts_server(self):
        with patch("src.mcp.server.serve") as mock_serve:
            runner = CliRunner()
            result = runner.invoke(main, ["serve"])

        assert result.exit_code == 0
        assert "Starting Skopaq MCP server" in result.output
        mock_serve.assert_called_once_with(host="0.0.0.0", port=3100)

    def test_serve_custom_host_port(self):
        with patch("src.mcp.server.serve") as mock_serve:
            runner = CliRunner()
            result = runner.invoke(main, ["serve", "--host", "127.0.0.1", "--port", "9000"])

        assert result.exit_code == 0
        mock_serve.assert_called_once_with(host="127.0.0.1", port=9000)


# ---------------------------------------------------------------------------
# Run --json (CI/CD output)
# ---------------------------------------------------------------------------


class TestRunJsonOutput:
    def test_json_flag_outputs_json(self):
        """--json produces machine-readable JSON and implies --quiet."""
        mock_graph = _make_mock_graph({
            "passed_count": 4,
            "failed_count": 1,
            "healed_specs": [{"id": "h1"}],
            "total_cost": 0.1234,
            "test_results": [{"id": "t1", "status": "passed"}],
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://example.com"}

            runner = CliRunner()
            result = runner.invoke(main, ["run", "http://example.com", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["status"] == "completed"
        assert data["passed"] == 4
        assert data["failed"] == 1
        assert data["healed"] == 1
        assert data["total_cost"] == 0.1234
        assert "run_id" in data

    def test_json_exit_code_1_on_unhealed_failures(self):
        """Exit code 1 when failed > healed (for CI)."""
        mock_graph = _make_mock_graph({
            "passed_count": 2,
            "failed_count": 3,
            "healed_specs": [{"id": "h1"}],
            "total_cost": 0.05,
            "test_results": [],
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://example.com"}

            runner = CliRunner()
            result = runner.invoke(main, ["run", "http://example.com", "--json"])

        assert result.exit_code == 1
        data = json.loads(result.output)
        assert data["failed"] == 3
        assert data["healed"] == 1

    def test_json_exit_code_0_when_all_healed(self):
        """Exit code 0 when all failures are healed."""
        mock_graph = _make_mock_graph({
            "passed_count": 5,
            "failed_count": 2,
            "healed_specs": [{"id": "h1"}, {"id": "h2"}],
            "total_cost": 0.10,
            "test_results": [],
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "http://example.com"}

            runner = CliRunner()
            result = runner.invoke(main, ["run", "http://example.com", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["status"] == "completed"

    def test_json_auth_required(self):
        """--json outputs auth_required status when auth detected."""
        mock_graph = _make_mock_graph({
            "needs_auth_input": True,
            "login_url": "https://app.example.com/login",
            "passed_count": 0,
            "failed_count": 0,
        })

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.supervisor.create_initial_state") as mock_init:
            mock_init.return_value = {"app_url": "https://app.example.com"}

            runner = CliRunner()
            result = runner.invoke(main, ["run", "https://app.example.com", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["status"] == "auth_required"
        assert data["login_url"] == "https://app.example.com/login"


# ---------------------------------------------------------------------------
# History command
# ---------------------------------------------------------------------------


class TestHistoryCommand:
    def test_history_help(self):
        runner = CliRunner()
        result = runner.invoke(main, ["history", "--help"])
        assert result.exit_code == 0
        assert "--limit" in result.output
        assert "--json" in result.output

    def test_history_no_runs(self):
        mock_db = MagicMock()
        mock_db.connect = AsyncMock()
        mock_db.disconnect = AsyncMock()
        mock_db.list_runs = AsyncMock(return_value=[])

        with patch("src.storage.database.Database", return_value=mock_db), \
             patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(database_url="postgres://test")

            runner = CliRunner()
            result = runner.invoke(main, ["history"])

        assert result.exit_code == 0
        assert "No runs found" in result.output

    def test_history_json_output(self):
        from datetime import datetime, timezone

        runs = [
            {
                "id": "abc12345-6789",
                "app_url": "http://example.com",
                "status": "completed",
                "passed_count": 5,
                "failed_count": 1,
                "healed_count": 1,
                "total_cost": 0.25,
                "started_at": datetime(2026, 3, 18, 12, 0, tzinfo=timezone.utc),
                "completed_at": datetime(2026, 3, 18, 12, 5, tzinfo=timezone.utc),
            }
        ]

        mock_db = MagicMock()
        mock_db.connect = AsyncMock()
        mock_db.disconnect = AsyncMock()
        mock_db.list_runs = AsyncMock(return_value=runs)

        with patch("src.storage.database.Database", return_value=mock_db), \
             patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(database_url="postgres://test")

            runner = CliRunner()
            result = runner.invoke(main, ["history", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert len(data) == 1
        assert data[0]["app_url"] == "http://example.com"

    def test_history_with_url_filter(self):
        mock_db = MagicMock()
        mock_db.connect = AsyncMock()
        mock_db.disconnect = AsyncMock()
        mock_db.list_runs = AsyncMock(return_value=[])

        with patch("src.storage.database.Database", return_value=mock_db), \
             patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(database_url="postgres://test")

            runner = CliRunner()
            result = runner.invoke(main, ["history", "http://example.com", "-n", "5"])

        assert result.exit_code == 0
        mock_db.list_runs.assert_called_once_with(app_url="http://example.com", limit=5)


# ---------------------------------------------------------------------------
# Compare command
# ---------------------------------------------------------------------------


class TestCompareCommand:
    def test_compare_help(self):
        runner = CliRunner()
        result = runner.invoke(main, ["compare", "--help"])
        assert result.exit_code == 0
        assert "RUN1" in result.output
        assert "RUN2" in result.output

    def test_compare_no_diff(self):
        mock_db = MagicMock()
        mock_db.connect = AsyncMock()
        mock_db.disconnect = AsyncMock()
        mock_db.compare_runs = AsyncMock(return_value={
            "run_1": "aaa",
            "run_2": "bbb",
            "regressions": [],
            "fixes": [],
            "new_tests": [],
            "removed_tests": [],
        })

        with patch("src.storage.database.Database", return_value=mock_db), \
             patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(database_url="postgres://test")

            runner = CliRunner()
            result = runner.invoke(main, ["compare", "aaa", "bbb"])

        assert result.exit_code == 0
        assert "No differences found" in result.output

    def test_compare_with_regressions(self):
        mock_db = MagicMock()
        mock_db.connect = AsyncMock()
        mock_db.disconnect = AsyncMock()
        mock_db.compare_runs = AsyncMock(return_value={
            "run_1": "aaa",
            "run_2": "bbb",
            "regressions": [{"test_id": "t1", "was": "passed", "now": "failed"}],
            "fixes": [{"test_id": "t2", "was": "failed", "now": "passed"}],
            "new_tests": ["t3"],
            "removed_tests": ["t4"],
        })

        with patch("src.storage.database.Database", return_value=mock_db), \
             patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(database_url="postgres://test")

            runner = CliRunner()
            result = runner.invoke(main, ["compare", "aaa", "bbb"])

        assert result.exit_code == 0
        assert "Regressions" in result.output
        assert "Fixes" in result.output
        assert "t1" in result.output
        assert "t3" in result.output

    def test_compare_json_output(self):
        mock_db = MagicMock()
        mock_db.connect = AsyncMock()
        mock_db.disconnect = AsyncMock()
        mock_db.compare_runs = AsyncMock(return_value={
            "run_1": "aaa",
            "run_2": "bbb",
            "regressions": [],
            "fixes": [],
            "new_tests": [],
            "removed_tests": [],
        })

        with patch("src.storage.database.Database", return_value=mock_db), \
             patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value = MagicMock(database_url="postgres://test")

            runner = CliRunner()
            result = runner.invoke(main, ["compare", "aaa", "bbb", "--json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["run_1"] == "aaa"
        assert data["run_2"] == "bbb"


# ---------------------------------------------------------------------------
# Resume command
# ---------------------------------------------------------------------------


class TestResumeCommand:
    def test_resume_help(self):
        runner = CliRunner()
        result = runner.invoke(main, ["resume", "--help"])
        assert result.exit_code == 0
        assert "RUN_ID" in result.output

    def test_resume_no_checkpoint(self):
        mock_graph = MagicMock()
        mock_checkpoint = MagicMock()
        mock_checkpoint.values = {}

        mock_graph.aget_state = AsyncMock(return_value=mock_checkpoint)

        with patch("src.orchestrator.supervisor.create_supervisor_graph", return_value=mock_graph), \
             patch("src.orchestrator.checkpointer.get_checkpointer", return_value=MagicMock()), \
             patch("src.orchestrator.checkpointer.setup_checkpointer", new_callable=AsyncMock):
            runner = CliRunner()
            result = runner.invoke(main, ["resume", "test-run-id"])

        assert result.exit_code == 0
        assert "No checkpoint found" in result.output
