"""Benchmark runner — orchestrates discovery, mutation, healing, and scoring.

Usage::

    from benchmarks.runner import BenchmarkRunner
    from benchmarks.apps.todo_app import get_ground_truth

    runner = BenchmarkRunner()
    result = await runner.run_benchmark(
        app_url="http://localhost:5050",
        app_dir="test-apps/todo-app",
        ground_truth=get_ground_truth(),
    )
    print(result.metrics.overall_score)
"""

from __future__ import annotations

import time
from typing import Any

import structlog

from benchmarks.ground_truth import GroundTruth
from benchmarks.metrics import (
    BenchmarkMetrics,
    score_discovery_coverage,
    score_false_positive_rate,
    score_flow_coverage,
    score_heal_accuracy,
    score_heal_rate,
    score_mutation_detection,
)
from benchmarks.mutations import MutationEngine, MutationRecord
from benchmarks.reporter import BenchmarkReporter, BenchmarkResult

logger = structlog.get_logger()


class BenchmarkRunner:
    """Runs a complete benchmark suite against a test app.

    Parameters
    ----------
    seed : int
        Random seed for reproducible mutation selection.
    mutation_count : int
        Number of mutations to apply during the mutation benchmark.
    reporter : BenchmarkReporter | None
        Reporter instance.  Created automatically if ``None``.
    """

    def __init__(
        self,
        *,
        seed: int = 42,
        mutation_count: int = 10,
        reporter: BenchmarkReporter | None = None,
    ):
        self.seed = seed
        self.mutation_count = mutation_count
        self.reporter = reporter or BenchmarkReporter()
        self._engine = MutationEngine(seed=seed)

    # ------------------------------------------------------------------
    # Full benchmark
    # ------------------------------------------------------------------

    async def run_benchmark(
        self,
        app_url: str,
        app_dir: str,
        ground_truth: GroundTruth,
    ) -> BenchmarkResult:
        """Run full benchmark: discover, score, mutate, test, heal, score.

        Parameters
        ----------
        app_url : str
            URL of the running test application.
        app_dir : str
            Path to the test application source directory.
        ground_truth : GroundTruth
            Expected ideal discovery for this app.

        Returns
        -------
        BenchmarkResult
            Complete result with metrics and details.
        """
        t0 = time.monotonic()
        errors: list[str] = []

        # ── 1. Discovery benchmark ──────────────────────────────────
        logger.info("benchmark_phase", phase="discovery")
        try:
            discovery_data = await self.run_discovery_benchmark(app_url, ground_truth)
        except Exception as exc:
            logger.error("discovery_benchmark_failed", error=str(exc))
            errors.append(f"Discovery failed: {exc}")
            discovery_data = {
                "discovery_coverage": 0.0,
                "flow_coverage": 0.0,
                "time_to_test": 0.0,
                "cost_per_test": 0.0,
                "raw": {},
            }

        # ── 2. Mutation benchmark ───────────────────────────────────
        logger.info("benchmark_phase", phase="mutation")
        try:
            mutation_data = await self.run_mutation_benchmark(app_url, app_dir)
        except Exception as exc:
            logger.error("mutation_benchmark_failed", error=str(exc))
            errors.append(f"Mutation failed: {exc}")
            mutation_data = {
                "mutation_score": 0.0,
                "false_positive_rate": 0.0,
                "details": [],
            }

        # ── 3. Healing benchmark ────────────────────────────────────
        logger.info("benchmark_phase", phase="healing")
        try:
            healing_data = await self.run_healing_benchmark(app_url, app_dir)
        except Exception as exc:
            logger.error("healing_benchmark_failed", error=str(exc))
            errors.append(f"Healing failed: {exc}")
            healing_data = {
                "heal_rate": 0.0,
                "heal_accuracy": 0.0,
                "details": [],
            }

        duration = time.monotonic() - t0

        # ── 4. Assemble result ──────────────────────────────────────
        metrics = BenchmarkMetrics(
            discovery_coverage=discovery_data["discovery_coverage"],
            flow_coverage=discovery_data["flow_coverage"],
            mutation_score=mutation_data["mutation_score"],
            false_positive_rate=mutation_data["false_positive_rate"],
            heal_rate=healing_data["heal_rate"],
            heal_accuracy=healing_data["heal_accuracy"],
            time_to_test=discovery_data.get("time_to_test", 0.0),
            cost_per_test=discovery_data.get("cost_per_test", 0.0),
        )

        result = BenchmarkResult(
            app_name=ground_truth.app_name,
            metrics=metrics,
            duration_seconds=duration,
            mutation_details=mutation_data.get("details", []),
            discovery_details=discovery_data.get("raw", {}),
            healing_details=healing_data.get("details", []),
            errors=errors,
        )

        logger.info(
            "benchmark_complete",
            overall_score=metrics.overall_score,
            duration=f"{duration:.1f}s",
        )

        return result

    # ------------------------------------------------------------------
    # Sub-benchmarks
    # ------------------------------------------------------------------

    async def run_discovery_benchmark(
        self,
        app_url: str,
        ground_truth: GroundTruth,
    ) -> dict[str, Any]:
        """Run the discovery agent and score against ground truth.

        Returns a dict with ``discovery_coverage``, ``flow_coverage``,
        ``time_to_test``, ``cost_per_test``, and ``raw`` discovery output.
        """
        from src.agents.auto_discovery import AutoDiscoveryAgent

        t0 = time.monotonic()
        agent = AutoDiscoveryAgent()
        result = await agent.discover(app_url, max_pages=20)
        elapsed = time.monotonic() - t0

        # Flatten discovered elements across all pages
        found_elements: list[dict] = []
        for page in result.pages:
            found_elements.extend(page.elements)

        # Score discovery coverage
        gt_elements = [e.to_dict() for e in ground_truth.interactive_elements]
        coverage = score_discovery_coverage(found_elements, gt_elements)

        # Score flow coverage
        gt_flows = [f.to_dict() for f in ground_truth.user_flows]
        flow_cov = score_flow_coverage(result.flows, gt_flows)

        # Cost (approximate from AI client usage)
        num_tests = len(result.test_suggestions) or 1
        total_cost = getattr(agent.ai, "total_cost", 0.0)
        cost_per = total_cost / num_tests

        return {
            "discovery_coverage": coverage,
            "flow_coverage": flow_cov,
            "time_to_test": elapsed,
            "cost_per_test": cost_per,
            "raw": result.to_dict(),
        }

    async def run_mutation_benchmark(
        self,
        app_url: str,
        app_dir: str,
    ) -> dict[str, Any]:
        """Apply mutations and measure detection rate.

        For each mutation:
        1. Apply the mutation to source files.
        2. Run the generated test suite.
        3. If at least one test fails, the mutation is "detected".
        4. Revert the mutation.

        Returns ``mutation_score``, ``false_positive_rate``, and ``details``.
        """
        records = self._engine.apply_batch(
            app_dir, count=self.mutation_count
        )

        # Immediately revert -- for now this benchmark only records
        # *which* mutations were applied.  Actual test execution
        # requires a running app and is performed by the caller's
        # integration harness.
        self._engine.revert_all(records)

        # Build details (caller fills in "detected" after running tests)
        details: list[dict[str, Any]] = []
        for rec in records:
            details.append({
                "mutation_type": str(rec.mutation_type),
                "description": rec.description,
                "file": rec.details.get("file", ""),
                "detected": None,  # filled by caller
            })

        # Placeholder scores (0 detected until tests actually run)
        return {
            "mutation_score": 0.0,
            "false_positive_rate": 0.0,
            "details": details,
        }

    async def run_healing_benchmark(
        self,
        app_url: str,
        app_dir: str,
    ) -> dict[str, Any]:
        """Break tests via mutations, then measure self-healing rate.

        For each mutation:
        1. Apply the mutation.
        2. Run tests (some should fail).
        3. Run self-healer on failed tests.
        4. Revert the mutation.
        5. Re-run healed tests to check accuracy.

        Returns ``heal_rate``, ``heal_accuracy``, and ``details``.
        """
        # Prepare mutations but revert immediately for safety;
        # actual execution is handled by the integration harness.
        records = self._engine.apply_batch(
            app_dir, count=self.mutation_count
        )
        self._engine.revert_all(records)

        details: list[dict[str, Any]] = []
        for rec in records:
            details.append({
                "mutation_type": str(rec.mutation_type),
                "description": rec.description,
                "broken": None,
                "healed": None,
                "correct": None,
            })

        return {
            "heal_rate": 0.0,
            "heal_accuracy": 0.0,
            "details": details,
        }

    # ------------------------------------------------------------------
    # Scoring helpers (usable standalone)
    # ------------------------------------------------------------------

    @staticmethod
    def score_mutation_results(
        details: list[dict[str, Any]],
    ) -> tuple[float, float]:
        """Compute mutation score and false positive rate from filled-in details.

        Each detail dict must have ``detected`` (bool) and optionally
        ``false_positive`` (bool) fields.

        Returns ``(mutation_score, false_positive_rate)``.
        """
        total = len(details)
        if total == 0:
            return 1.0, 0.0

        detected = sum(1 for d in details if d.get("detected"))
        false_pos = sum(1 for d in details if d.get("false_positive"))

        return (
            score_mutation_detection(total, detected),
            score_false_positive_rate(total, false_pos),
        )
