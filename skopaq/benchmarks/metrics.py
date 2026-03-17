"""Metric definitions and scoring for Skopaq benchmarks.

Eight core metrics across four categories: Discovery Quality, Test Quality,
Self-Healing, and Efficiency.  Each metric is a float in [0, 1] (or a positive
float for time/cost).  The composite ``overall_score`` is a weighted average
mapped to [0, 100].
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# Weights for composite score (sum to 1.0)
# ---------------------------------------------------------------------------

DEFAULT_WEIGHTS: dict[str, float] = {
    "discovery_coverage": 0.15,
    "flow_coverage": 0.15,
    "mutation_score": 0.20,
    "false_positive_rate": 0.10,
    "heal_rate": 0.15,
    "heal_accuracy": 0.10,
    "time_to_test": 0.10,
    "cost_per_test": 0.05,
}


# ---------------------------------------------------------------------------
# Reference values for efficiency metrics (used for normalization)
# ---------------------------------------------------------------------------

# "Perfect" time_to_test is 60s; above 600s scores 0.
_TIME_BEST: float = 60.0
_TIME_WORST: float = 600.0

# "Perfect" cost_per_test is $0.001; above $1.00 scores 0.
_COST_BEST: float = 0.001
_COST_WORST: float = 1.0


def _normalize_inverse(value: float, best: float, worst: float) -> float:
    """Normalize a lower-is-better metric to [0, 1].

    Returns 1.0 when *value* <= *best* and 0.0 when *value* >= *worst*.
    """
    if value <= best:
        return 1.0
    if value >= worst:
        return 0.0
    return 1.0 - (value - best) / (worst - best)


# ---------------------------------------------------------------------------
# Core metrics dataclass
# ---------------------------------------------------------------------------


@dataclass
class BenchmarkMetrics:
    """Container for the eight core benchmark metrics.

    Discovery Quality
    -----------------
    discovery_coverage : float
        Fraction of ground-truth interactive elements found (0-1).
    flow_coverage : float
        Fraction of ground-truth user flows identified (0-1).

    Test Quality
    ------------
    mutation_score : float
        Fraction of injected mutations detected by generated tests (0-1).
    false_positive_rate : float
        Fraction of tests that *pass* on a broken (mutated) app (0-1, lower is better).

    Self-Healing
    ------------
    heal_rate : float
        Fraction of broken tests that were auto-fixed (0-1).
    heal_accuracy : float
        Fraction of healed tests whose fixes are functionally correct (0-1).

    Efficiency
    ----------
    time_to_test : float
        Seconds from providing a URL to the first passing test.
    cost_per_test : float
        USD cost per generated test (LLM API spend / number of tests).
    """

    # Discovery Quality
    discovery_coverage: float = 0.0
    flow_coverage: float = 0.0

    # Test Quality
    mutation_score: float = 0.0
    false_positive_rate: float = 0.0

    # Self-Healing
    heal_rate: float = 0.0
    heal_accuracy: float = 0.0

    # Efficiency
    time_to_test: float = 0.0
    cost_per_test: float = 0.0

    # Optional metadata
    metadata: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------
    # Composite score
    # ------------------------------------------------------------------

    @property
    def overall_score(self) -> float:
        """Weighted composite score in [0, 100].

        All eight metrics are normalized to [0, 1] before weighting.
        ``false_positive_rate``, ``time_to_test``, and ``cost_per_test``
        are inverted so that lower raw values produce higher scores.
        """
        return self.compute_overall(DEFAULT_WEIGHTS)

    def compute_overall(self, weights: dict[str, float] | None = None) -> float:
        """Compute the composite score with explicit *weights*.

        If *weights* is ``None``, :data:`DEFAULT_WEIGHTS` are used.
        """
        w = weights if weights is not None else DEFAULT_WEIGHTS
        total_weight = sum(w.values())
        if total_weight == 0:
            return 0.0

        normalized = self._normalized_dict()

        score = sum(normalized.get(k, 0.0) * v for k, v in w.items())
        return round(score / total_weight * 100, 2)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _normalized_dict(self) -> dict[str, float]:
        """Return all metrics normalized to [0, 1] (higher is better)."""
        return {
            "discovery_coverage": _clamp(self.discovery_coverage),
            "flow_coverage": _clamp(self.flow_coverage),
            "mutation_score": _clamp(self.mutation_score),
            "false_positive_rate": 1.0 - _clamp(self.false_positive_rate),
            "heal_rate": _clamp(self.heal_rate),
            "heal_accuracy": _clamp(self.heal_accuracy),
            "time_to_test": _normalize_inverse(
                self.time_to_test, _TIME_BEST, _TIME_WORST
            ),
            "cost_per_test": _normalize_inverse(
                self.cost_per_test, _COST_BEST, _COST_WORST
            ),
        }

    def to_dict(self) -> dict[str, Any]:
        """Serialise to a plain dict (JSON-friendly)."""
        return {
            "discovery_coverage": self.discovery_coverage,
            "flow_coverage": self.flow_coverage,
            "mutation_score": self.mutation_score,
            "false_positive_rate": self.false_positive_rate,
            "heal_rate": self.heal_rate,
            "heal_accuracy": self.heal_accuracy,
            "time_to_test": self.time_to_test,
            "cost_per_test": self.cost_per_test,
            "overall_score": self.overall_score,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BenchmarkMetrics:
        """Deserialise from a plain dict."""
        return cls(
            discovery_coverage=data.get("discovery_coverage", 0.0),
            flow_coverage=data.get("flow_coverage", 0.0),
            mutation_score=data.get("mutation_score", 0.0),
            false_positive_rate=data.get("false_positive_rate", 0.0),
            heal_rate=data.get("heal_rate", 0.0),
            heal_accuracy=data.get("heal_accuracy", 0.0),
            time_to_test=data.get("time_to_test", 0.0),
            cost_per_test=data.get("cost_per_test", 0.0),
            metadata=data.get("metadata", {}),
        )


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------


def _clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    """Clamp *value* to [lo, hi]."""
    return max(lo, min(hi, value))


def score_discovery_coverage(
    found_elements: list[dict[str, Any]],
    ground_truth_elements: list[dict[str, Any]],
) -> float:
    """Compute discovery coverage by matching found elements to ground truth.

    Matching is done by selector first, then by a (type, text) pair fallback.
    Returns a float in [0, 1].
    """
    if not ground_truth_elements:
        return 1.0  # nothing to find

    matched = 0
    used: set[int] = set()

    for gt in ground_truth_elements:
        gt_selector = gt.get("selector", "")
        gt_type = gt.get("type", "")
        gt_text = gt.get("text", "").lower()

        for i, found in enumerate(found_elements):
            if i in used:
                continue
            # Match by selector
            if gt_selector and found.get("selector") == gt_selector:
                matched += 1
                used.add(i)
                break
            # Fallback: type + text substring
            f_type = found.get("type", "")
            f_text = found.get("text", "").lower()
            if gt_type and f_type == gt_type and gt_text and gt_text in f_text:
                matched += 1
                used.add(i)
                break

    return matched / len(ground_truth_elements)


def score_flow_coverage(
    found_flows: list[dict[str, Any]],
    ground_truth_flows: list[dict[str, Any]],
) -> float:
    """Score how many ground-truth flows were identified.

    A ground-truth flow is considered "found" if any discovered flow has a
    matching name (case-insensitive substring) or shares >=50% of the same
    step page URLs.
    """
    if not ground_truth_flows:
        return 1.0

    matched = 0

    for gt in ground_truth_flows:
        gt_name = gt.get("name", "").lower()
        gt_steps = gt.get("steps", [])
        gt_pages = {s.get("page", s.get("url", "")) for s in gt_steps}

        for found in found_flows:
            f_name = found.get("name", "").lower()
            f_steps = found.get("steps", [])
            f_pages = {s.get("page", s.get("url", "")) for s in f_steps}

            # Name match
            if gt_name and f_name and (gt_name in f_name or f_name in gt_name):
                matched += 1
                break

            # Step overlap
            if gt_pages and f_pages:
                overlap = len(gt_pages & f_pages) / len(gt_pages)
                if overlap >= 0.5:
                    matched += 1
                    break

    return matched / len(ground_truth_flows)


def score_mutation_detection(
    mutations_total: int,
    mutations_detected: int,
) -> float:
    """Fraction of mutations detected by the test suite."""
    if mutations_total == 0:
        return 1.0
    return _clamp(mutations_detected / mutations_total)


def score_false_positive_rate(
    total_tests: int,
    tests_passing_on_broken_app: int,
) -> float:
    """Fraction of tests that incorrectly pass on a broken app."""
    if total_tests == 0:
        return 0.0
    return _clamp(tests_passing_on_broken_app / total_tests)


def score_heal_rate(
    broken_tests: int,
    healed_tests: int,
) -> float:
    """Fraction of broken tests that were automatically healed."""
    if broken_tests == 0:
        return 1.0
    return _clamp(healed_tests / broken_tests)


def score_heal_accuracy(
    healed_tests: int,
    correctly_healed: int,
) -> float:
    """Fraction of healed tests that are functionally correct."""
    if healed_tests == 0:
        return 1.0
    return _clamp(correctly_healed / healed_tests)
