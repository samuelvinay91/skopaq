"""Tests for benchmarks.evaluation — CLEAR, WebArena, and Pass@k scoring."""

from __future__ import annotations

import pytest

from benchmarks.evaluation import (
    CLEARScore,
    EvaluationReport,
    PassAtKResult,
    WebArenaEvaluation,
    WebArenaResult,
    WebArenaTask,
    pass_at_k,
)
from benchmarks.metrics import BenchmarkMetrics
from benchmarks.tasks.todo_tasks import get_todo_tasks


# ---------------------------------------------------------------------------
# CLEARScore
# ---------------------------------------------------------------------------


class TestCLEARScore:

    def test_clear_default_zeros(self):
        """All zeros gives composite 0."""
        s = CLEARScore()
        assert s.cost == 0.0
        assert s.latency == 0.0
        assert s.efficacy == 0.0
        assert s.assurance == 0.0
        assert s.reliability == 0.0
        assert s.composite == 0.0

    def test_clear_perfect_scores(self):
        """All dimensions at 100 gives composite 100."""
        s = CLEARScore(
            cost=100.0,
            latency=100.0,
            efficacy=100.0,
            assurance=100.0,
            reliability=100.0,
        )
        assert s.composite == 100.0

    def test_clear_from_metrics(self):
        """Construct CLEARScore from a BenchmarkMetrics instance."""
        m = BenchmarkMetrics(
            discovery_coverage=0.9,
            flow_coverage=0.8,
            mutation_score=0.85,
            false_positive_rate=0.05,
            heal_rate=0.9,
            heal_accuracy=0.95,
            time_to_test=90.0,
            cost_per_test=0.01,
        )
        s = CLEARScore.from_metrics(m)

        assert 0.0 <= s.cost <= 100.0
        assert 0.0 <= s.latency <= 100.0
        assert 0.0 <= s.efficacy <= 100.0
        assert 0.0 <= s.assurance <= 100.0
        assert 0.0 <= s.reliability <= 100.0
        assert 0.0 <= s.composite <= 100.0

    def test_clear_cost_boundary_low(self):
        """$0.001/test should give cost score 100."""
        m = BenchmarkMetrics(cost_per_test=0.001)
        s = CLEARScore.from_metrics(m)
        assert s.cost == 100.0

    def test_clear_cost_boundary_high(self):
        """$1.00/test should give cost score 0."""
        m = BenchmarkMetrics(cost_per_test=1.0)
        s = CLEARScore.from_metrics(m)
        assert s.cost == 0.0

    def test_clear_cost_boundary_midpoint(self):
        """A cost between boundaries should give a score between 0 and 100."""
        m = BenchmarkMetrics(cost_per_test=0.5)
        s = CLEARScore.from_metrics(m)
        assert 0.0 < s.cost < 100.0

    def test_clear_latency_boundary_low(self):
        """60s should give latency score 100."""
        m = BenchmarkMetrics(time_to_test=60.0)
        s = CLEARScore.from_metrics(m)
        assert s.latency == 100.0

    def test_clear_latency_boundary_high(self):
        """600s should give latency score 0."""
        m = BenchmarkMetrics(time_to_test=600.0)
        s = CLEARScore.from_metrics(m)
        assert s.latency == 0.0

    def test_clear_latency_boundary_midpoint(self):
        """330s (midpoint) should give approximately 50."""
        m = BenchmarkMetrics(time_to_test=330.0)
        s = CLEARScore.from_metrics(m)
        assert s.latency == pytest.approx(50.0, abs=1.0)

    def test_clear_to_dict_roundtrip(self):
        """to_dict should include all five dimensions plus composite."""
        s = CLEARScore(cost=80.0, latency=70.0, efficacy=60.0, assurance=50.0, reliability=40.0)
        d = s.to_dict()
        assert d["cost"] == 80.0
        assert d["latency"] == 70.0
        assert d["efficacy"] == 60.0
        assert d["assurance"] == 50.0
        assert d["reliability"] == 40.0
        assert d["composite"] == pytest.approx(60.0, abs=0.01)

    def test_clear_from_metrics_with_overrides(self):
        """cost_per_test and time_to_test overrides take precedence."""
        m = BenchmarkMetrics(cost_per_test=1.0, time_to_test=600.0)
        s = CLEARScore.from_metrics(m, cost_per_test=0.001, time_to_test=30.0)
        assert s.cost == 100.0
        assert s.latency == 100.0


# ---------------------------------------------------------------------------
# WebArena
# ---------------------------------------------------------------------------


class TestWebArenaTask:

    def test_webarena_task_to_dict(self):
        t = WebArenaTask(
            task_id="test_1",
            intent="Do something",
            category="navigation",
            difficulty="easy",
            success_criteria=["Step 1", "Step 2"],
            max_steps=10,
            reference_url="http://localhost",
            tags=["smoke"],
        )
        d = t.to_dict()
        assert d["task_id"] == "test_1"
        assert d["intent"] == "Do something"
        assert d["category"] == "navigation"
        assert d["difficulty"] == "easy"
        assert d["success_criteria"] == ["Step 1", "Step 2"]
        assert d["max_steps"] == 10
        assert d["reference_url"] == "http://localhost"
        assert d["tags"] == ["smoke"]


class TestWebArenaResult:

    def test_webarena_result_success(self):
        r = WebArenaResult(
            task_id="nav_1",
            success=True,
            steps_taken=5,
            time_seconds=12.3,
            criteria_met=["Step 1", "Step 2"],
            criteria_missed=[],
        )
        d = r.to_dict()
        assert d["success"] is True
        assert d["steps_taken"] == 5
        assert d["time_seconds"] == 12.3
        assert "error" not in d

    def test_webarena_result_failure(self):
        r = WebArenaResult(
            task_id="nav_2",
            success=False,
            steps_taken=15,
            time_seconds=45.0,
            error="Element not found",
            criteria_met=["Step 1"],
            criteria_missed=["Step 2"],
        )
        d = r.to_dict()
        assert d["success"] is False
        assert d["error"] == "Element not found"
        assert d["criteria_missed"] == ["Step 2"]


class TestWebArenaEvaluation:

    def test_webarena_evaluation_empty(self):
        e = WebArenaEvaluation()
        assert e.task_success_rate == 0.0
        assert e.avg_steps == 0.0
        assert e.avg_time == 0.0

    def test_webarena_evaluation_success_rate(self):
        e = WebArenaEvaluation(results=[
            WebArenaResult(task_id="nav_1", success=True, steps_taken=3, time_seconds=5.0),
            WebArenaResult(task_id="nav_2", success=False, steps_taken=10, time_seconds=30.0),
            WebArenaResult(task_id="form_1", success=True, steps_taken=5, time_seconds=15.0),
            WebArenaResult(task_id="form_2", success=False, steps_taken=8, time_seconds=20.0),
        ])
        assert e.task_success_rate == pytest.approx(0.5)

    def test_webarena_avg_steps_and_time(self):
        e = WebArenaEvaluation(results=[
            WebArenaResult(task_id="a_1", success=True, steps_taken=4, time_seconds=10.0),
            WebArenaResult(task_id="b_1", success=True, steps_taken=6, time_seconds=20.0),
        ])
        assert e.avg_steps == pytest.approx(5.0)
        assert e.avg_time == pytest.approx(15.0)

    def test_webarena_by_difficulty(self):
        tasks = [
            WebArenaTask(task_id="a_1", intent="easy task", category="nav", difficulty="easy"),
            WebArenaTask(task_id="b_1", intent="hard task", category="nav", difficulty="hard"),
            WebArenaTask(task_id="c_1", intent="easy task 2", category="nav", difficulty="easy"),
        ]
        e = WebArenaEvaluation(results=[
            WebArenaResult(task_id="a_1", success=True),
            WebArenaResult(task_id="b_1", success=False),
            WebArenaResult(task_id="c_1", success=True),
        ])
        by_diff = e.by_difficulty(tasks)
        assert by_diff["easy"] == pytest.approx(1.0)
        assert by_diff["hard"] == pytest.approx(0.0)

    def test_webarena_evaluation_to_dict(self):
        e = WebArenaEvaluation(results=[
            WebArenaResult(task_id="nav_1", success=True, steps_taken=3, time_seconds=5.0),
            WebArenaResult(task_id="nav_2", success=False, steps_taken=10, time_seconds=30.0),
        ])
        d = e.to_dict()
        assert d["task_success_rate"] == pytest.approx(0.5)
        assert d["total_tasks"] == 2
        assert d["tasks_passed"] == 1
        assert len(d["results"]) == 2
        assert d["avg_steps"] == pytest.approx(6.5)
        assert d["avg_time_seconds"] == pytest.approx(17.5)

    def test_webarena_by_category(self):
        e = WebArenaEvaluation(results=[
            WebArenaResult(task_id="nav_1", success=True),
            WebArenaResult(task_id="nav_2", success=True),
            WebArenaResult(task_id="form_1", success=False),
        ])
        by_cat = e.by_category()
        assert by_cat["nav"] == pytest.approx(1.0)
        assert by_cat["form"] == pytest.approx(0.0)

    def test_webarena_all_success(self):
        e = WebArenaEvaluation(results=[
            WebArenaResult(task_id="a_1", success=True),
            WebArenaResult(task_id="b_1", success=True),
        ])
        assert e.task_success_rate == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Pass@k
# ---------------------------------------------------------------------------


class TestPassAtK:

    def test_pass_at_1_all_pass(self):
        """n=5, c=5, k=1 -> 1.0."""
        assert pass_at_k(5, 5, 1) == 1.0

    def test_pass_at_1_none_pass(self):
        """n=5, c=0, k=1 -> 0.0."""
        assert pass_at_k(5, 0, 1) == 0.0

    def test_pass_at_1_one_of_five(self):
        """n=5, c=1, k=1 -> 0.2."""
        assert pass_at_k(5, 1, 1) == pytest.approx(0.2)

    def test_pass_at_3_one_of_five(self):
        """pass@3 with 1 success out of 5 should be > pass@1."""
        p1 = pass_at_k(5, 1, 1)
        p3 = pass_at_k(5, 1, 3)
        assert p3 > p1

    def test_pass_at_k_increases_with_k(self):
        """pass@1 < pass@3 < pass@5 for partial success."""
        p1 = pass_at_k(10, 3, 1)
        p3 = pass_at_k(10, 3, 3)
        p5 = pass_at_k(10, 3, 5)
        assert p1 < p3 < p5

    def test_pass_at_k_edge_n_zero(self):
        assert pass_at_k(0, 0, 1) == 0.0

    def test_pass_at_k_edge_k_zero(self):
        assert pass_at_k(5, 3, 0) == 0.0

    def test_pass_at_k_edge_c_greater_than_n(self):
        """c > n should be treated as all success."""
        assert pass_at_k(5, 10, 1) == 1.0

    def test_pass_at_k_k_greater_than_n(self):
        """k >= n with c > 0 should return 1.0."""
        assert pass_at_k(3, 1, 5) == 1.0

    def test_pass_at_k_k_greater_than_n_no_success(self):
        """k >= n with c == 0 should return 0.0."""
        assert pass_at_k(3, 0, 5) == 0.0


class TestPassAtKResult:

    def test_pass_at_k_result_add_attempt(self):
        r = PassAtKResult()
        r.add_attempt("task_a", True)
        r.add_attempt("task_a", False)
        r.add_attempt("task_b", True)
        assert len(r.task_results["task_a"]) == 2
        assert len(r.task_results["task_b"]) == 1

    def test_pass_at_k_result_compute(self):
        r = PassAtKResult()
        # Task A: 1 success out of 1 -> pass@1 = 1.0
        r.add_attempt("task_a", True)
        # Task B: 0 success out of 1 -> pass@1 = 0.0
        r.add_attempt("task_b", False)
        # Average pass@1 = 0.5
        assert r.compute(1) == pytest.approx(0.5)

    def test_pass_at_k_result_compute_empty(self):
        r = PassAtKResult()
        assert r.compute(1) == 0.0

    def test_pass_at_k_result_to_dict(self):
        r = PassAtKResult()
        r.add_attempt("task_a", True)
        r.add_attempt("task_a", False)
        r.add_attempt("task_a", True)
        r.add_attempt("task_b", False)
        r.add_attempt("task_b", False)

        d = r.to_dict()
        assert d["task_count"] == 2
        assert d["total_attempts"] == 5
        assert "pass_at_1" in d
        assert "pass_at_3" in d
        assert "pass_at_5" in d
        assert "pass_at_8" in d
        # All values should be valid floats
        for key in ("pass_at_1", "pass_at_3", "pass_at_5", "pass_at_8"):
            assert 0.0 <= d[key] <= 1.0

    def test_pass_at_k_multi_task(self):
        """Multiple tasks with varying success rates."""
        r = PassAtKResult()
        # Task A: 3 success out of 5
        for s in [True, True, True, False, False]:
            r.add_attempt("task_a", s)
        # Task B: 1 success out of 5
        for s in [False, False, True, False, False]:
            r.add_attempt("task_b", s)

        p1 = r.compute(1)
        p3 = r.compute(3)
        p5 = r.compute(5)

        # pass@k should increase with k
        assert p1 < p3 < p5
        # pass@1 for task_a = 3/5 = 0.6, for task_b = 1/5 = 0.2, avg = 0.4
        assert p1 == pytest.approx(0.4)


# ---------------------------------------------------------------------------
# EvaluationReport
# ---------------------------------------------------------------------------


class TestEvaluationReport:

    def test_evaluation_report_to_dict(self):
        report = EvaluationReport(app_name="TestApp", timestamp="2026-03-17T00:00:00Z")
        d = report.to_dict()
        assert d["app_name"] == "TestApp"
        assert d["timestamp"] == "2026-03-17T00:00:00Z"
        assert "clear" in d
        assert "webarena" in d
        assert "pass_at_k" in d
        assert "metadata" in d

    def test_evaluation_report_with_all_dimensions(self):
        clear = CLEARScore(cost=90, latency=85, efficacy=80, assurance=75, reliability=70)

        webarena = WebArenaEvaluation(results=[
            WebArenaResult(task_id="nav_1", success=True, steps_taken=3, time_seconds=5.0),
            WebArenaResult(task_id="form_1", success=False, steps_taken=10, time_seconds=30.0),
        ])

        pak = PassAtKResult()
        pak.add_attempt("task_a", True)
        pak.add_attempt("task_a", False)

        report = EvaluationReport(
            app_name="TodoApp",
            timestamp="2026-03-17T12:00:00Z",
            clear_score=clear,
            webarena=webarena,
            pass_at_k=pak,
            metadata={"model": "claude-sonnet-4-5"},
        )

        d = report.to_dict()
        assert d["clear"]["composite"] == pytest.approx(80.0)
        assert d["webarena"]["task_success_rate"] == pytest.approx(0.5)
        assert d["pass_at_k"]["task_count"] == 1
        assert d["metadata"]["model"] == "claude-sonnet-4-5"

    def test_evaluation_report_defaults(self):
        report = EvaluationReport(app_name="Empty")
        d = report.to_dict()
        assert d["clear"]["composite"] == 0.0
        assert d["webarena"]["total_tasks"] == 0
        assert d["pass_at_k"]["task_count"] == 0


# ---------------------------------------------------------------------------
# Todo tasks
# ---------------------------------------------------------------------------


class TestTodoTasks:

    def test_get_todo_tasks_count(self):
        """Should return at least 15 tasks."""
        tasks = get_todo_tasks()
        assert len(tasks) >= 15

    def test_todo_tasks_categories(self):
        """All five categories should be represented."""
        tasks = get_todo_tasks()
        categories = {t.category for t in tasks}
        expected = {"navigation", "form_interaction", "data_validation", "state_management", "api_testing"}
        assert expected.issubset(categories)

    def test_todo_tasks_difficulties(self):
        """Easy, medium, and hard difficulties should all be present."""
        tasks = get_todo_tasks()
        difficulties = {t.difficulty for t in tasks}
        assert {"easy", "medium", "hard"}.issubset(difficulties)

    def test_todo_tasks_custom_base_url(self):
        """Tasks should use the provided base_url."""
        tasks = get_todo_tasks(base_url="http://example.com:8080")
        for task in tasks:
            if task.reference_url:
                assert "example.com:8080" in task.reference_url

    def test_todo_tasks_have_success_criteria(self):
        """Every task should have at least one success criterion."""
        tasks = get_todo_tasks()
        for task in tasks:
            assert len(task.success_criteria) > 0, f"Task {task.task_id} has no success criteria"

    def test_todo_tasks_unique_ids(self):
        """All task IDs should be unique."""
        tasks = get_todo_tasks()
        ids = [t.task_id for t in tasks]
        assert len(ids) == len(set(ids))
