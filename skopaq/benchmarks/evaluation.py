"""Unified evaluation framework — CLEAR + WebArena + Pass@k scoring.

Three evaluation dimensions:

1. **CLEAR** (Cost, Latency, Efficacy, Assurance, Reliability) — Skopaq's
   proprietary framework measuring the full test-automation pipeline.

2. **WebArena-compatible** — Task success rate on browser-based tasks,
   comparable to the WebArena benchmark for web agent evaluation.

3. **Pass@k** — From AgentBench; measures success rate across k independent
   attempts, accounting for non-determinism in LLM-based agents.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any


# ---------------------------------------------------------------------------
# CLEAR Framework
# ---------------------------------------------------------------------------

@dataclass
class CLEARScore:
    """CLEAR framework scores — Skopaq's proprietary evaluation.

    Each dimension is scored 0-100:
    - Cost: Lower LLM spend per test = higher score
    - Latency: Faster time-to-first-test = higher score
    - Efficacy: Higher mutation detection + discovery coverage = higher score
    - Assurance: Lower false-positive rate + higher heal accuracy = higher score
    - Reliability: Higher heal rate + consistency across runs = higher score
    """
    cost: float = 0.0
    latency: float = 0.0
    efficacy: float = 0.0
    assurance: float = 0.0
    reliability: float = 0.0

    @property
    def composite(self) -> float:
        """Weighted composite (equal weights for now)."""
        return round((self.cost + self.latency + self.efficacy + self.assurance + self.reliability) / 5, 2)

    def to_dict(self) -> dict[str, float]:
        return {
            "cost": self.cost,
            "latency": self.latency,
            "efficacy": self.efficacy,
            "assurance": self.assurance,
            "reliability": self.reliability,
            "composite": self.composite,
        }

    @classmethod
    def from_metrics(cls, metrics: Any, cost_per_test: float = 0.0, time_to_test: float = 0.0) -> CLEARScore:
        """Compute CLEAR scores from BenchmarkMetrics."""
        # Cost: $0.001/test = 100, $1.00/test = 0
        cost_val = cost_per_test if cost_per_test else getattr(metrics, "cost_per_test", 0.0)
        if cost_val <= 0.001:
            cost_score = 100.0
        elif cost_val >= 1.0:
            cost_score = 0.0
        else:
            cost_score = max(0, 100 * (1 - (cost_val - 0.001) / (1.0 - 0.001)))

        # Latency: 60s = 100, 600s = 0
        latency_val = time_to_test if time_to_test else getattr(metrics, "time_to_test", 0.0)
        if latency_val <= 60:
            latency_score = 100.0
        elif latency_val >= 600:
            latency_score = 0.0
        else:
            latency_score = max(0, 100 * (1 - (latency_val - 60) / (600 - 60)))

        # Efficacy: mutation_score * 0.6 + discovery_coverage * 0.4
        mutation = getattr(metrics, "mutation_score", 0.0)
        discovery = getattr(metrics, "discovery_coverage", 0.0)
        efficacy_score = round((mutation * 0.6 + discovery * 0.4) * 100, 2)

        # Assurance: (1 - false_positive_rate) * 0.5 + heal_accuracy * 0.5
        fpr = getattr(metrics, "false_positive_rate", 0.0)
        heal_acc = getattr(metrics, "heal_accuracy", 0.0)
        assurance_score = round(((1 - fpr) * 0.5 + heal_acc * 0.5) * 100, 2)

        # Reliability: heal_rate * 0.6 + flow_coverage * 0.4
        heal_rate = getattr(metrics, "heal_rate", 0.0)
        flow_cov = getattr(metrics, "flow_coverage", 0.0)
        reliability_score = round((heal_rate * 0.6 + flow_cov * 0.4) * 100, 2)

        return cls(
            cost=round(cost_score, 2),
            latency=round(latency_score, 2),
            efficacy=efficacy_score,
            assurance=assurance_score,
            reliability=reliability_score,
        )


# ---------------------------------------------------------------------------
# WebArena-Compatible Task Evaluation
# ---------------------------------------------------------------------------

@dataclass
class WebArenaTask:
    """A single WebArena-style evaluation task.

    Each task defines a browser-based goal with success criteria.
    """
    task_id: str
    intent: str                          # Natural language goal
    category: str                        # navigation, form, data_extraction, etc.
    difficulty: str = "easy"             # easy, medium, hard
    success_criteria: list[str] = field(default_factory=list)
    max_steps: int = 20
    reference_url: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "intent": self.intent,
            "category": self.category,
            "difficulty": self.difficulty,
            "success_criteria": self.success_criteria,
            "max_steps": self.max_steps,
            "reference_url": self.reference_url,
            "tags": self.tags,
        }


@dataclass
class WebArenaResult:
    """Result of a single WebArena-style task attempt."""
    task_id: str
    success: bool
    steps_taken: int = 0
    time_seconds: float = 0.0
    error: str | None = None
    criteria_met: list[str] = field(default_factory=list)
    criteria_missed: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "task_id": self.task_id,
            "success": self.success,
            "steps_taken": self.steps_taken,
            "time_seconds": self.time_seconds,
            "criteria_met": self.criteria_met,
            "criteria_missed": self.criteria_missed,
        }
        if self.error:
            d["error"] = self.error
        return d


@dataclass
class WebArenaEvaluation:
    """Aggregate WebArena-style evaluation results."""
    results: list[WebArenaResult] = field(default_factory=list)

    @property
    def task_success_rate(self) -> float:
        """Fraction of tasks completed successfully."""
        if not self.results:
            return 0.0
        return sum(1 for r in self.results if r.success) / len(self.results)

    @property
    def avg_steps(self) -> float:
        if not self.results:
            return 0.0
        return sum(r.steps_taken for r in self.results) / len(self.results)

    @property
    def avg_time(self) -> float:
        if not self.results:
            return 0.0
        return sum(r.time_seconds for r in self.results) / len(self.results)

    def by_category(self) -> dict[str, float]:
        """Success rate grouped by task category."""
        cats: dict[str, list[bool]] = {}
        for r in self.results:
            # We need the task category — stored in task_id prefix by convention
            cat = r.task_id.rsplit("_", 1)[0] if "_" in r.task_id else "unknown"
            cats.setdefault(cat, []).append(r.success)
        return {cat: sum(s) / len(s) for cat, s in cats.items()}

    def by_difficulty(self, tasks: list[WebArenaTask]) -> dict[str, float]:
        """Success rate grouped by difficulty level."""
        task_map = {t.task_id: t.difficulty for t in tasks}
        diffs: dict[str, list[bool]] = {}
        for r in self.results:
            diff = task_map.get(r.task_id, "unknown")
            diffs.setdefault(diff, []).append(r.success)
        return {d: sum(s) / len(s) for d, s in diffs.items()}

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_success_rate": round(self.task_success_rate, 4),
            "avg_steps": round(self.avg_steps, 2),
            "avg_time_seconds": round(self.avg_time, 2),
            "total_tasks": len(self.results),
            "tasks_passed": sum(1 for r in self.results if r.success),
            "results": [r.to_dict() for r in self.results],
        }


# ---------------------------------------------------------------------------
# Pass@k Scoring (from AgentBench)
# ---------------------------------------------------------------------------

def pass_at_k(n: int, c: int, k: int) -> float:
    """Compute Pass@k — probability of at least one success in k draws.

    From the AgentBench / HumanEval paper:
        Pass@k = 1 - C(n-c, k) / C(n, k)

    where n = total attempts, c = successful attempts, k = draws.

    Args:
        n: Total number of independent attempts.
        c: Number of successful attempts.
        k: Number of draws (1, 3, 5, 8, etc.).

    Returns:
        Probability of at least one success in k draws from n attempts
        with c successes, as a float in [0, 1].
    """
    if n <= 0 or k <= 0:
        return 0.0
    if c >= n:
        return 1.0
    if c == 0:
        return 0.0
    if k >= n:
        return 1.0 if c > 0 else 0.0

    # Use log-space to avoid overflow with large combinatorics
    # Pass@k = 1 - prod_{i=0}^{k-1} (n-c-i) / (n-i)
    result = 1.0
    for i in range(k):
        if n - i == 0:
            break
        result *= (n - c - i) / (n - i)

    return 1.0 - result


@dataclass
class PassAtKResult:
    """Pass@k results across multiple tasks."""
    task_results: dict[str, list[bool]] = field(default_factory=dict)
    # task_id -> list of bool (success/failure per attempt)

    def add_attempt(self, task_id: str, success: bool) -> None:
        self.task_results.setdefault(task_id, []).append(success)

    def compute(self, k: int = 1) -> float:
        """Average Pass@k across all tasks."""
        if not self.task_results:
            return 0.0

        scores = []
        for attempts in self.task_results.values():
            n = len(attempts)
            c = sum(attempts)
            scores.append(pass_at_k(n, c, min(k, n)))

        return sum(scores) / len(scores)

    def to_dict(self) -> dict[str, Any]:
        task_count = len(self.task_results)
        total_attempts = sum(len(a) for a in self.task_results.values())
        return {
            "task_count": task_count,
            "total_attempts": total_attempts,
            "pass_at_1": round(self.compute(1), 4),
            "pass_at_3": round(self.compute(3), 4),
            "pass_at_5": round(self.compute(5), 4),
            "pass_at_8": round(self.compute(8), 4),
        }


# ---------------------------------------------------------------------------
# Unified Evaluation Report
# ---------------------------------------------------------------------------

@dataclass
class EvaluationReport:
    """Unified report combining all three evaluation dimensions."""
    app_name: str
    timestamp: str = ""
    clear_score: CLEARScore = field(default_factory=CLEARScore)
    webarena: WebArenaEvaluation = field(default_factory=WebArenaEvaluation)
    pass_at_k: PassAtKResult = field(default_factory=PassAtKResult)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_name": self.app_name,
            "timestamp": self.timestamp,
            "clear": self.clear_score.to_dict(),
            "webarena": self.webarena.to_dict(),
            "pass_at_k": self.pass_at_k.to_dict(),
            "metadata": self.metadata,
        }
