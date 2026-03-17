"""Tests for benchmarks.reporter — JSON and Markdown report generation."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from benchmarks.metrics import BenchmarkMetrics
from benchmarks.reporter import BenchmarkReporter, BenchmarkResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def sample_result() -> BenchmarkResult:
    return BenchmarkResult(
        app_name="Todo App",
        metrics=BenchmarkMetrics(
            discovery_coverage=0.92,
            flow_coverage=0.85,
            mutation_score=0.88,
            false_positive_rate=0.05,
            heal_rate=0.90,
            heal_accuracy=0.95,
            time_to_test=45.0,
            cost_per_test=0.02,
        ),
        version="0.1.0",
        duration_seconds=120.5,
        mutation_details=[
            {
                "mutation_type": "selector_rename",
                "detected": True,
                "description": "#add-btn -> #submit-btn",
            },
            {
                "mutation_type": "text_change",
                "detected": False,
                "description": "Get Started -> Begin Now",
            },
        ],
        errors=["Timeout on one test"],
    )


@pytest.fixture()
def reporter() -> BenchmarkReporter:
    return BenchmarkReporter()


# ---------------------------------------------------------------------------
# BenchmarkResult tests
# ---------------------------------------------------------------------------


class TestBenchmarkResult:

    def test_to_dict(self, sample_result):
        d = sample_result.to_dict()
        assert d["app_name"] == "Todo App"
        assert "metrics" in d
        assert d["metrics"]["discovery_coverage"] == 0.92
        assert len(d["mutation_details"]) == 2
        assert len(d["errors"]) == 1

    def test_from_dict_roundtrip(self, sample_result):
        d = sample_result.to_dict()
        r2 = BenchmarkResult.from_dict(d)
        assert r2.app_name == sample_result.app_name
        assert r2.metrics.discovery_coverage == sample_result.metrics.discovery_coverage
        assert r2.version == sample_result.version
        assert len(r2.mutation_details) == 2

    def test_default_values(self):
        r = BenchmarkResult()
        assert r.app_name == ""
        assert r.duration_seconds == 0.0
        assert r.errors == []
        assert r.timestamp  # should have a default timestamp


# ---------------------------------------------------------------------------
# JSON report tests
# ---------------------------------------------------------------------------


class TestJsonReport:

    def test_to_json_is_valid(self, reporter, sample_result):
        j = reporter.to_json(sample_result)
        parsed = json.loads(j)
        assert parsed["app_name"] == "Todo App"
        assert "overall_score" in parsed["metrics"]

    def test_save_json(self, reporter, sample_result):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name

        try:
            reporter.save_json(sample_result, path)
            content = Path(path).read_text(encoding="utf-8")
            parsed = json.loads(content)
            assert parsed["app_name"] == "Todo App"
        finally:
            Path(path).unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Markdown report tests
# ---------------------------------------------------------------------------


class TestMarkdownReport:

    def test_contains_header(self, reporter, sample_result):
        md = reporter.to_markdown(sample_result)
        assert "# Benchmark Report: Todo App" in md

    def test_contains_metrics_table(self, reporter, sample_result):
        md = reporter.to_markdown(sample_result)
        assert "| Metric | Value |" in md
        assert "Discovery Coverage" in md
        assert "92.0%" in md
        assert "Mutation Score" in md

    def test_contains_mutation_details(self, reporter, sample_result):
        md = reporter.to_markdown(sample_result)
        assert "## Mutation Details" in md
        assert "selector_rename" in md
        assert "Yes" in md  # detected
        assert "No" in md   # not detected

    def test_contains_errors(self, reporter, sample_result):
        md = reporter.to_markdown(sample_result)
        assert "## Errors" in md
        assert "Timeout on one test" in md

    def test_no_errors_section_when_empty(self, reporter):
        result = BenchmarkResult(app_name="Test")
        md = reporter.to_markdown(result)
        assert "## Errors" not in md

    def test_no_mutation_section_when_empty(self, reporter):
        result = BenchmarkResult(app_name="Test")
        md = reporter.to_markdown(result)
        assert "## Mutation Details" not in md

    def test_comparison_table(self, reporter, sample_result):
        competitors = {
            "Playwright Codegen": {
                "discovery_coverage": 0.0,
                "mutation_score": None,
                "heal_rate": 0.0,
                "time_to_test": None,
                "cost_per_test": 0.0,
            },
            "Manual": {
                "discovery_coverage": 1.0,
                "mutation_score": 0.80,
                "heal_rate": 0.0,
                "time_to_test": 14400.0,
                "cost_per_test": 50.0,
            },
        }
        md = reporter.to_markdown(sample_result, competitors=competitors)
        assert "## Comparison" in md
        assert "Skopaq" in md
        assert "Playwright Codegen" in md
        assert "Manual" in md
        assert "N/A" in md  # for None values

    def test_save_markdown(self, reporter, sample_result):
        with tempfile.NamedTemporaryFile(suffix=".md", delete=False) as f:
            path = f.name

        try:
            reporter.save_markdown(sample_result, path)
            content = Path(path).read_text(encoding="utf-8")
            assert "# Benchmark Report" in content
        finally:
            Path(path).unlink(missing_ok=True)

    def test_overall_score_in_header(self, reporter, sample_result):
        md = reporter.to_markdown(sample_result)
        assert "Overall Score" in md
        assert "/100" in md
