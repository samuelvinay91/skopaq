"""Tests for Skopaq data models — roundtrip serialization and computed properties."""
from __future__ import annotations

from src.storage.models import (
    DiscoveredPage,
    DiscoveryResult,
    HealingRecord,
    PipelineRun,
    TestAssertion,
    TestResult,
    TestSpec,
    TestStatus,
    TestStep,
)


# ---------------------------------------------------------------------------
# TestStep
# ---------------------------------------------------------------------------


class TestTestStep:
    def test_to_dict_and_from_dict_roundtrip(self):
        step = TestStep(action="click", target="#btn", value="OK", timeout=3000)
        data = step.to_dict()
        restored = TestStep.from_dict(data)

        assert restored.action == "click"
        assert restored.target == "#btn"
        assert restored.value == "OK"
        assert restored.timeout == 3000

    def test_from_dict_defaults(self):
        step = TestStep.from_dict({"action": "navigate", "target": "/home"})
        assert step.value is None
        assert step.timeout == 5000


# ---------------------------------------------------------------------------
# TestAssertion
# ---------------------------------------------------------------------------


class TestTestAssertion:
    def test_roundtrip(self):
        assertion = TestAssertion(type="element_visible", target="#msg", expected="Hello")
        data = assertion.to_dict()
        restored = TestAssertion.from_dict(data)

        assert restored.type == "element_visible"
        assert restored.target == "#msg"
        assert restored.expected == "Hello"

    def test_from_dict_optional_fields(self):
        a = TestAssertion.from_dict({"type": "url_contains"})
        assert a.target is None
        assert a.expected is None


# ---------------------------------------------------------------------------
# TestSpec (uses sample_test_spec fixture from conftest.py)
# ---------------------------------------------------------------------------


class TestTestSpec:
    def test_from_dict_sample(self, sample_test_spec: dict):
        """Build a TestSpec from the conftest sample_test_spec fixture."""
        # The fixture uses 'selector' keys; map them to the TestStep 'target' field.
        spec_data = {
            "name": sample_test_spec["name"],
            "description": sample_test_spec["description"],
            "steps": [
                {
                    "action": s["action"],
                    "target": s.get("selector", s.get("target", "")),
                    "value": s.get("value"),
                }
                for s in sample_test_spec["steps"]
            ],
            "assertions": [
                {
                    "type": a["type"],
                    "target": a.get("selector"),
                    "expected": a.get("value"),
                }
                for a in sample_test_spec["assertions"]
            ],
            "tags": ["login", "smoke"],
        }
        spec = TestSpec.from_dict(spec_data)

        assert spec.name == "Login Flow Test"
        assert len(spec.steps) == 4
        assert spec.steps[1].target == "#email"
        assert len(spec.assertions) == 2
        assert spec.assertions[0].type == "url_contains"
        assert spec.tags == ["login", "smoke"]
        assert spec.id  # auto-generated UUID

    def test_to_dict_roundtrip(self):
        spec = TestSpec(
            name="Simple",
            steps=[TestStep(action="click", target="#a")],
            assertions=[TestAssertion(type="url_contains", expected="/ok")],
            tags=["fast"],
        )
        data = spec.to_dict()
        restored = TestSpec.from_dict(data)

        assert restored.name == "Simple"
        assert restored.id == spec.id
        assert len(restored.steps) == 1
        assert len(restored.assertions) == 1
        assert restored.tags == ["fast"]


# ---------------------------------------------------------------------------
# TestResult
# ---------------------------------------------------------------------------


class TestTestResult:
    def test_to_dict(self):
        result = TestResult(
            test_id="abc-123",
            status=TestStatus.PASSED,
            duration_seconds=1.5,
            steps_passed=3,
            steps_failed=0,
        )
        data = result.to_dict()

        assert data["test_id"] == "abc-123"
        assert data["status"] == "passed"
        assert data["duration_seconds"] == 1.5
        assert data["steps_passed"] == 3
        assert data["steps_failed"] == 0
        assert data["healed"] is False
        assert "created_at" in data
        # screenshot is excluded from to_dict (binary)
        assert "screenshot" not in data

    def test_to_dict_with_error(self):
        result = TestResult(
            test_id="abc-456",
            status=TestStatus.FAILED,
            error_message="Element not found",
            steps_passed=2,
            steps_failed=1,
        )
        data = result.to_dict()
        assert data["error_message"] == "Element not found"
        assert data["status"] == "failed"


# ---------------------------------------------------------------------------
# DiscoveredPage / DiscoveryResult
# ---------------------------------------------------------------------------


class TestDiscovery:
    def test_discovered_page_to_dict(self):
        page = DiscoveredPage(
            url="http://localhost:3000",
            title="Home",
            elements=[{"tag": "button", "text": "Login"}],
            forms=[{"action": "/login", "fields": ["email", "password"]}],
            links=["/about", "/login"],
        )
        data = page.to_dict()
        assert data["url"] == "http://localhost:3000"
        assert len(data["elements"]) == 1
        assert len(data["links"]) == 2

    def test_discovery_result_to_dict(self):
        result = DiscoveryResult(
            pages=[DiscoveredPage(url="http://localhost:3000", title="Home")],
            app_url="http://localhost:3000",
            total_pages_crawled=1,
        )
        data = result.to_dict()
        assert data["total_pages_crawled"] == 1
        assert len(data["pages"]) == 1


# ---------------------------------------------------------------------------
# HealingRecord
# ---------------------------------------------------------------------------


class TestHealingRecord:
    def test_to_dict(self):
        rec = HealingRecord(
            test_id="t1",
            failure_type="selector_not_found",
            error_message="#old-btn not found",
            fix_applied="Changed selector to #new-btn",
            success=True,
            attempt=2,
        )
        data = rec.to_dict()
        assert data["failure_type"] == "selector_not_found"
        assert data["success"] is True
        assert data["attempt"] == 2


# ---------------------------------------------------------------------------
# PipelineRun computed properties
# ---------------------------------------------------------------------------


class TestPipelineRun:
    def test_computed_counts_empty(self):
        run = PipelineRun(app_url="http://localhost:3000")
        assert run.passed == 0
        assert run.failed == 0
        assert run.healed == 0

    def test_computed_counts_mixed(self):
        run = PipelineRun(
            app_url="http://localhost:3000",
            results=[
                TestResult(test_id="1", status=TestStatus.PASSED),
                TestResult(test_id="2", status=TestStatus.PASSED),
                TestResult(test_id="3", status=TestStatus.FAILED),
                TestResult(test_id="4", status=TestStatus.HEALED),
                TestResult(test_id="5", status=TestStatus.SKIPPED),
            ],
        )
        assert run.passed == 2
        assert run.failed == 1
        assert run.healed == 1

    def test_to_dict_includes_computed(self):
        run = PipelineRun(
            app_url="http://localhost:3000",
            results=[
                TestResult(test_id="1", status=TestStatus.PASSED),
                TestResult(test_id="2", status=TestStatus.FAILED),
            ],
        )
        data = run.to_dict()
        assert data["passed"] == 1
        assert data["failed"] == 1
        assert data["healed"] == 0
        assert "started_at" in data
        assert data["completed_at"] is None
