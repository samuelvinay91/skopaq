"""Tests for benchmarks.metrics — metric calculations and scoring functions."""

from __future__ import annotations

import pytest

from benchmarks.metrics import (
    DEFAULT_WEIGHTS,
    BenchmarkMetrics,
    _clamp,
    _normalize_inverse,
    score_discovery_coverage,
    score_false_positive_rate,
    score_flow_coverage,
    score_heal_accuracy,
    score_heal_rate,
    score_mutation_detection,
)


# ---------------------------------------------------------------------------
# BenchmarkMetrics
# ---------------------------------------------------------------------------


class TestBenchmarkMetrics:

    def test_default_values_are_zero(self):
        m = BenchmarkMetrics()
        assert m.discovery_coverage == 0.0
        assert m.flow_coverage == 0.0
        assert m.mutation_score == 0.0
        assert m.false_positive_rate == 0.0
        assert m.heal_rate == 0.0
        assert m.heal_accuracy == 0.0
        assert m.time_to_test == 0.0
        assert m.cost_per_test == 0.0

    def test_overall_score_all_zeros(self):
        m = BenchmarkMetrics()
        # With everything at 0, only inverted metrics contribute:
        # false_positive_rate=0 -> 1.0 (weight 0.10)
        # time_to_test=0 -> 1.0 (weight 0.10)
        # cost_per_test=0 -> 1.0 (weight 0.05)
        # = (0.10 + 0.10 + 0.05) = 0.25 out of 1.0 total weight
        score = m.overall_score
        assert score == pytest.approx(25.0, abs=0.01)

    def test_overall_score_perfect(self):
        """All metrics at ideal values should produce 100."""
        m = BenchmarkMetrics(
            discovery_coverage=1.0,
            flow_coverage=1.0,
            mutation_score=1.0,
            false_positive_rate=0.0,
            heal_rate=1.0,
            heal_accuracy=1.0,
            time_to_test=1.0,      # <= 60s threshold
            cost_per_test=0.0001,  # <= 0.001 threshold
        )
        assert m.overall_score == pytest.approx(100.0, abs=0.01)

    def test_overall_score_worst(self):
        """Worst values should produce 0."""
        m = BenchmarkMetrics(
            discovery_coverage=0.0,
            flow_coverage=0.0,
            mutation_score=0.0,
            false_positive_rate=1.0,
            heal_rate=0.0,
            heal_accuracy=0.0,
            time_to_test=1000.0,
            cost_per_test=10.0,
        )
        assert m.overall_score == pytest.approx(0.0, abs=0.01)

    def test_overall_score_mixed(self):
        m = BenchmarkMetrics(
            discovery_coverage=0.8,
            flow_coverage=0.6,
            mutation_score=0.9,
            false_positive_rate=0.1,
            heal_rate=0.7,
            heal_accuracy=0.85,
            time_to_test=120.0,
            cost_per_test=0.05,
        )
        score = m.overall_score
        assert 0.0 < score < 100.0

    def test_compute_overall_custom_weights(self):
        m = BenchmarkMetrics(
            discovery_coverage=1.0,
            mutation_score=0.0,
        )
        # Only weight discovery_coverage
        custom = {"discovery_coverage": 1.0}
        assert m.compute_overall(custom) == pytest.approx(100.0, abs=0.01)

    def test_compute_overall_empty_weights(self):
        m = BenchmarkMetrics(discovery_coverage=1.0)
        assert m.compute_overall({}) == 0.0

    def test_to_dict_and_from_dict_roundtrip(self):
        m = BenchmarkMetrics(
            discovery_coverage=0.92,
            flow_coverage=0.85,
            mutation_score=0.88,
            false_positive_rate=0.05,
            heal_rate=0.9,
            heal_accuracy=0.95,
            time_to_test=45.0,
            cost_per_test=0.02,
            metadata={"test": True},
        )
        d = m.to_dict()
        m2 = BenchmarkMetrics.from_dict(d)

        assert m2.discovery_coverage == m.discovery_coverage
        assert m2.flow_coverage == m.flow_coverage
        assert m2.mutation_score == m.mutation_score
        assert m2.false_positive_rate == m.false_positive_rate
        assert m2.heal_rate == m.heal_rate
        assert m2.heal_accuracy == m.heal_accuracy
        assert m2.time_to_test == m.time_to_test
        assert m2.cost_per_test == m.cost_per_test

    def test_to_dict_includes_overall_score(self):
        m = BenchmarkMetrics(discovery_coverage=0.5)
        d = m.to_dict()
        assert "overall_score" in d
        assert isinstance(d["overall_score"], float)

    def test_normalized_dict_clamps_values(self):
        m = BenchmarkMetrics(
            discovery_coverage=1.5,  # above 1.0
            false_positive_rate=-0.1,  # below 0.0
        )
        nd = m._normalized_dict()
        assert nd["discovery_coverage"] == 1.0
        assert nd["false_positive_rate"] == 1.0  # inverted: 1 - clamp(-0.1) = 1.0

    def test_default_weights_sum_to_one(self):
        assert sum(DEFAULT_WEIGHTS.values()) == pytest.approx(1.0, abs=1e-9)


# ---------------------------------------------------------------------------
# Clamp and normalization helpers
# ---------------------------------------------------------------------------


class TestHelpers:

    def test_clamp_within_range(self):
        assert _clamp(0.5) == 0.5

    def test_clamp_below_range(self):
        assert _clamp(-1.0) == 0.0

    def test_clamp_above_range(self):
        assert _clamp(2.0) == 1.0

    def test_normalize_inverse_at_best(self):
        assert _normalize_inverse(10.0, 10.0, 100.0) == 1.0

    def test_normalize_inverse_at_worst(self):
        assert _normalize_inverse(100.0, 10.0, 100.0) == 0.0

    def test_normalize_inverse_midpoint(self):
        assert _normalize_inverse(55.0, 10.0, 100.0) == pytest.approx(0.5, abs=0.01)

    def test_normalize_inverse_below_best(self):
        assert _normalize_inverse(5.0, 10.0, 100.0) == 1.0

    def test_normalize_inverse_above_worst(self):
        assert _normalize_inverse(200.0, 10.0, 100.0) == 0.0


# ---------------------------------------------------------------------------
# Scoring functions
# ---------------------------------------------------------------------------


class TestScoreDiscoveryCoverage:

    def test_empty_ground_truth(self):
        assert score_discovery_coverage([{"type": "button"}], []) == 1.0

    def test_empty_found(self):
        gt = [{"type": "button", "text": "Click", "selector": "#btn"}]
        assert score_discovery_coverage([], gt) == 0.0

    def test_perfect_match_by_selector(self):
        gt = [
            {"type": "button", "text": "Click", "selector": "#btn"},
            {"type": "link", "text": "Home", "selector": "#home"},
        ]
        found = [
            {"type": "button", "text": "Click Me", "selector": "#btn"},
            {"type": "link", "text": "Home Page", "selector": "#home"},
        ]
        assert score_discovery_coverage(found, gt) == 1.0

    def test_partial_match(self):
        gt = [
            {"type": "button", "text": "A", "selector": "#a"},
            {"type": "button", "text": "B", "selector": "#b"},
        ]
        found = [
            {"type": "button", "text": "A", "selector": "#a"},
        ]
        assert score_discovery_coverage(found, gt) == 0.5

    def test_fallback_type_text_match(self):
        gt = [{"type": "button", "text": "submit", "selector": ""}]
        found = [{"type": "button", "text": "Submit Form", "selector": ""}]
        assert score_discovery_coverage(found, gt) == 1.0

    def test_no_double_counting(self):
        """One found element should not match multiple ground truth entries."""
        gt = [
            {"type": "button", "text": "ok", "selector": "#ok"},
            {"type": "button", "text": "ok2", "selector": "#ok"},
        ]
        found = [
            {"type": "button", "text": "ok", "selector": "#ok"},
        ]
        # Both gt have same selector, but only one match should count
        assert score_discovery_coverage(found, gt) == 0.5


class TestScoreFlowCoverage:

    def test_empty_ground_truth(self):
        assert score_flow_coverage([{"name": "flow"}], []) == 1.0

    def test_empty_found(self):
        gt = [{"name": "Login", "steps": []}]
        assert score_flow_coverage([], gt) == 0.0

    def test_name_match(self):
        gt = [{"name": "Login Flow", "steps": []}]
        found = [{"name": "User Login Flow", "steps": []}]
        assert score_flow_coverage(found, gt) == 1.0

    def test_step_overlap_match(self):
        gt = [
            {
                "name": "Checkout",
                "steps": [
                    {"page": "/cart"},
                    {"page": "/checkout"},
                    {"page": "/confirm"},
                ],
            }
        ]
        found = [
            {
                "name": "Purchase",
                "steps": [
                    {"page": "/cart"},
                    {"page": "/checkout"},
                ],
            }
        ]
        # 2/3 overlap >= 0.5 threshold
        assert score_flow_coverage(found, gt) == 1.0

    def test_no_match(self):
        gt = [{"name": "Login", "steps": [{"page": "/login"}]}]
        found = [{"name": "Signup", "steps": [{"page": "/signup"}]}]
        assert score_flow_coverage(found, gt) == 0.0


class TestScoreMutationDetection:

    def test_all_detected(self):
        assert score_mutation_detection(10, 10) == 1.0

    def test_none_detected(self):
        assert score_mutation_detection(10, 0) == 0.0

    def test_zero_mutations(self):
        assert score_mutation_detection(0, 0) == 1.0

    def test_partial(self):
        assert score_mutation_detection(20, 15) == pytest.approx(0.75)


class TestScoreFalsePositiveRate:

    def test_no_false_positives(self):
        assert score_false_positive_rate(10, 0) == 0.0

    def test_all_false_positives(self):
        assert score_false_positive_rate(10, 10) == 1.0

    def test_zero_tests(self):
        assert score_false_positive_rate(0, 0) == 0.0

    def test_partial(self):
        assert score_false_positive_rate(20, 5) == pytest.approx(0.25)


class TestScoreHealRate:

    def test_all_healed(self):
        assert score_heal_rate(5, 5) == 1.0

    def test_none_healed(self):
        assert score_heal_rate(5, 0) == 0.0

    def test_no_broken(self):
        assert score_heal_rate(0, 0) == 1.0

    def test_partial(self):
        assert score_heal_rate(10, 7) == pytest.approx(0.7)


class TestScoreHealAccuracy:

    def test_all_correct(self):
        assert score_heal_accuracy(5, 5) == 1.0

    def test_none_correct(self):
        assert score_heal_accuracy(5, 0) == 0.0

    def test_no_heals(self):
        assert score_heal_accuracy(0, 0) == 1.0

    def test_partial(self):
        assert score_heal_accuracy(10, 8) == pytest.approx(0.8)
