"""Tests for the linear pipeline orchestrator."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from src.core.pipeline import Pipeline
from src.storage.models import (
    DiscoveredPage,
    DiscoveryResult,
    HealingRecord,
    TestResult,
    TestSpec,
    TestStatus,
    TestStep,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ui_spec(name: str = "UI test", test_id: str = "ui-1") -> TestSpec:
    """Create a UI test spec (steps use click/fill/goto actions)."""
    return TestSpec(
        id=test_id,
        name=name,
        steps=[
            TestStep(action="goto", target="http://localhost:3000"),
            TestStep(action="click", target="#btn"),
        ],
    )


def _api_spec(name: str = "API test", test_id: str = "api-1") -> TestSpec:
    """Create an API test spec (steps use get/post actions)."""
    return TestSpec(
        id=test_id,
        name=name,
        steps=[
            TestStep(action="get", target="/api/health"),
            TestStep(action="post", target="/api/users", value='{"name":"Ada"}'),
        ],
    )


def _passed_result(test_id: str) -> TestResult:
    return TestResult(test_id=test_id, status=TestStatus.PASSED, steps_passed=2)


def _failed_result(test_id: str, msg: str = "selector not found") -> TestResult:
    return TestResult(
        test_id=test_id,
        status=TestStatus.FAILED,
        error_message=msg,
        steps_failed=1,
    )


def _discovery_result() -> DiscoveryResult:
    return DiscoveryResult(
        pages=[DiscoveredPage(url="http://localhost:3000", title="Home")],
        flows=[],
        test_suggestions=[],
        app_url="http://localhost:3000",
        total_pages_crawled=1,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pipeline_full_run():
    """All stages succeed — verify PipelineRun with correct counts."""
    specs = [_ui_spec("Login"), _ui_spec("Dashboard", test_id="ui-2")]

    with (
        patch("src.core.pipeline.AutoDiscoveryAgent") as MockDiscovery,
        patch("src.core.pipeline.TestPlannerAgent") as MockPlanner,
        patch("src.core.pipeline.UITesterAgent") as MockUI,
        patch("src.core.pipeline.APITesterAgent") as MockAPI,
        patch("src.core.pipeline.SelfHealerAgent") as MockHealer,
    ):
        # Discovery returns a DiscoveryResult
        discovery_inst = AsyncMock()
        discovery_inst.discover.return_value = _discovery_result()
        MockDiscovery.return_value = discovery_inst

        # Planner returns two UI specs
        planner_inst = AsyncMock()
        planner_inst.plan.return_value = specs
        MockPlanner.return_value = planner_inst

        # Both UI tests pass
        ui_inst = AsyncMock()
        ui_inst.run_test.side_effect = [
            _passed_result("ui-1"),
            _passed_result("ui-2"),
        ]
        MockUI.return_value = ui_inst

        api_inst = AsyncMock()
        MockAPI.return_value = api_inst

        pipeline = Pipeline(api_key="test-key")
        result = await pipeline.run("http://localhost:3000")

    assert result.status == "completed"
    assert result.completed_at is not None
    assert len(result.results) == 2
    assert result.passed == 2
    assert result.failed == 0
    assert len(result.healing_records) == 0
    # UI tester called twice, API tester never called
    assert ui_inst.run_test.call_count == 2
    assert api_inst.run_test.call_count == 0
    # Healer never instantiated for passing tests
    MockHealer.return_value.heal.assert_not_called()


@pytest.mark.asyncio
async def test_pipeline_with_healing():
    """One test fails, healer fixes it on the first attempt -> healed=True."""
    original_spec = _ui_spec("Flaky test", test_id="ui-flaky")
    healed_spec = _ui_spec("Flaky test (healed)", test_id="ui-flaky")

    with (
        patch("src.core.pipeline.AutoDiscoveryAgent") as MockDiscovery,
        patch("src.core.pipeline.TestPlannerAgent") as MockPlanner,
        patch("src.core.pipeline.UITesterAgent") as MockUI,
        patch("src.core.pipeline.APITesterAgent") as MockAPI,
        patch("src.core.pipeline.SelfHealerAgent") as MockHealer,
    ):
        discovery_inst = AsyncMock()
        discovery_inst.discover.return_value = _discovery_result()
        MockDiscovery.return_value = discovery_inst

        planner_inst = AsyncMock()
        planner_inst.plan.return_value = [original_spec]
        MockPlanner.return_value = planner_inst

        # First run_test fails, second (after healing) passes
        ui_inst = AsyncMock()
        ui_inst.run_test.side_effect = [
            _failed_result("ui-flaky"),  # initial run
            _passed_result("ui-flaky"),  # re-run after healing
        ]
        MockUI.return_value = ui_inst

        api_inst = AsyncMock()
        MockAPI.return_value = api_inst

        # Healer returns a healed spec on first attempt
        healer_inst = AsyncMock()
        healer_inst.heal.return_value = healed_spec
        MockHealer.return_value = healer_inst

        pipeline = Pipeline(api_key="test-key", max_heal_attempts=3)
        result = await pipeline.run("http://localhost:3000")

    assert result.status == "completed"
    # The failed result was replaced by the passing one
    assert len(result.results) == 1
    assert result.results[0].status == TestStatus.PASSED
    assert result.results[0].healed is True
    assert result.passed == 1
    assert result.failed == 0

    # Verify healing record was created
    assert len(result.healing_records) == 1
    record = result.healing_records[0]
    assert record.test_id == "ui-flaky"
    assert record.success is True
    assert record.attempt == 1


@pytest.mark.asyncio
async def test_pipeline_healing_gives_up():
    """Healer returns None immediately -> test stays failed."""
    spec = _ui_spec("Broken test", test_id="ui-broken")

    with (
        patch("src.core.pipeline.AutoDiscoveryAgent") as MockDiscovery,
        patch("src.core.pipeline.TestPlannerAgent") as MockPlanner,
        patch("src.core.pipeline.UITesterAgent") as MockUI,
        patch("src.core.pipeline.APITesterAgent") as MockAPI,
        patch("src.core.pipeline.SelfHealerAgent") as MockHealer,
    ):
        discovery_inst = AsyncMock()
        discovery_inst.discover.return_value = _discovery_result()
        MockDiscovery.return_value = discovery_inst

        planner_inst = AsyncMock()
        planner_inst.plan.return_value = [spec]
        MockPlanner.return_value = planner_inst

        ui_inst = AsyncMock()
        ui_inst.run_test.return_value = _failed_result("ui-broken", "element gone")
        MockUI.return_value = ui_inst

        api_inst = AsyncMock()
        MockAPI.return_value = api_inst

        # Healer gives up immediately
        healer_inst = AsyncMock()
        healer_inst.heal.return_value = None
        MockHealer.return_value = healer_inst

        pipeline = Pipeline(api_key="test-key")
        result = await pipeline.run("http://localhost:3000")

    assert result.status == "completed"
    assert result.failed == 1
    assert result.passed == 0
    assert len(result.healing_records) == 0
    # Healer was called once, then gave up (returned None)
    healer_inst.heal.assert_called_once()


@pytest.mark.asyncio
async def test_pipeline_error_handling():
    """Discovery throws an exception -> status='failed'."""
    with (
        patch("src.core.pipeline.AutoDiscoveryAgent") as MockDiscovery,
        patch("src.core.pipeline.TestPlannerAgent") as MockPlanner,
        patch("src.core.pipeline.UITesterAgent") as MockUI,
        patch("src.core.pipeline.APITesterAgent") as MockAPI,
        patch("src.core.pipeline.SelfHealerAgent") as MockHealer,
    ):
        discovery_inst = AsyncMock()
        discovery_inst.discover.side_effect = RuntimeError("Connection refused")
        MockDiscovery.return_value = discovery_inst

        pipeline = Pipeline(api_key="test-key")
        result = await pipeline.run("http://unreachable:9999")

    assert result.status == "failed"
    assert result.completed_at is not None
    assert len(result.results) == 0
    assert len(result.test_specs) == 0


@pytest.mark.asyncio
async def test_pipeline_api_vs_ui_routing():
    """API steps routed to APITester, UI steps routed to UITester."""
    ui_spec = _ui_spec("Click buttons", test_id="ui-route")
    api_spec = _api_spec("Hit endpoints", test_id="api-route")

    with (
        patch("src.core.pipeline.AutoDiscoveryAgent") as MockDiscovery,
        patch("src.core.pipeline.TestPlannerAgent") as MockPlanner,
        patch("src.core.pipeline.UITesterAgent") as MockUI,
        patch("src.core.pipeline.APITesterAgent") as MockAPI,
        patch("src.core.pipeline.SelfHealerAgent") as MockHealer,
    ):
        discovery_inst = AsyncMock()
        discovery_inst.discover.return_value = _discovery_result()
        MockDiscovery.return_value = discovery_inst

        planner_inst = AsyncMock()
        planner_inst.plan.return_value = [ui_spec, api_spec]
        MockPlanner.return_value = planner_inst

        ui_inst = AsyncMock()
        ui_inst.run_test.return_value = _passed_result("ui-route")
        MockUI.return_value = ui_inst

        api_inst = AsyncMock()
        api_inst.run_test.return_value = _passed_result("api-route")
        MockAPI.return_value = api_inst

        pipeline = Pipeline(api_key="test-key")
        result = await pipeline.run("http://localhost:3000")

    assert result.status == "completed"
    assert result.passed == 2
    assert result.failed == 0

    # UI tester was called exactly once (for the UI spec)
    ui_inst.run_test.assert_called_once()
    ui_call_arg = ui_inst.run_test.call_args[0][0]
    assert ui_call_arg.id == "ui-route"

    # API tester was called exactly once (for the API spec)
    api_inst.run_test.assert_called_once()
    api_call_arg = api_inst.run_test.call_args[0][0]
    assert api_call_arg.id == "api-route"
