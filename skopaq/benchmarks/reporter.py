"""Generate benchmark reports in JSON and Markdown formats.

Produces two outputs:
1. **JSON** -- machine-readable, suitable for CI/CD tracking over time.
2. **Markdown** -- human-readable comparison tables for docs or READMEs.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from benchmarks.metrics import BenchmarkMetrics


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------


@dataclass
class BenchmarkResult:
    """Full output of a benchmark run.

    Attributes
    ----------
    app_name : str
        Name of the test application.
    metrics : BenchmarkMetrics
        Computed metrics for this run.
    timestamp : str
        ISO-8601 timestamp of when the benchmark was run.
    version : str
        Skopaq version string.
    duration_seconds : float
        Total wall-clock time for the benchmark run.
    mutation_details : list[dict]
        Per-mutation records (type, detected, description).
    discovery_details : dict
        Raw discovery output for reference.
    healing_details : list[dict]
        Per-test healing records.
    errors : list[str]
        Any errors encountered during the benchmark.
    """

    app_name: str = ""
    metrics: BenchmarkMetrics = field(default_factory=BenchmarkMetrics)
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    version: str = "0.1.0"
    duration_seconds: float = 0.0
    mutation_details: list[dict[str, Any]] = field(default_factory=list)
    discovery_details: dict[str, Any] = field(default_factory=dict)
    healing_details: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_name": self.app_name,
            "metrics": self.metrics.to_dict(),
            "timestamp": self.timestamp,
            "version": self.version,
            "duration_seconds": self.duration_seconds,
            "mutation_details": self.mutation_details,
            "discovery_details": self.discovery_details,
            "healing_details": self.healing_details,
            "errors": self.errors,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BenchmarkResult:
        return cls(
            app_name=data.get("app_name", ""),
            metrics=BenchmarkMetrics.from_dict(data.get("metrics", {})),
            timestamp=data.get("timestamp", ""),
            version=data.get("version", "0.1.0"),
            duration_seconds=data.get("duration_seconds", 0.0),
            mutation_details=data.get("mutation_details", []),
            discovery_details=data.get("discovery_details", {}),
            healing_details=data.get("healing_details", []),
            errors=data.get("errors", []),
        )


# ---------------------------------------------------------------------------
# Reporter
# ---------------------------------------------------------------------------


class BenchmarkReporter:
    """Generates JSON and Markdown reports from benchmark results."""

    # ------------------------------------------------------------------
    # JSON
    # ------------------------------------------------------------------

    def to_json(self, result: BenchmarkResult) -> str:
        """Serialise a single result to a JSON string."""
        return json.dumps(result.to_dict(), indent=2)

    def save_json(self, result: BenchmarkResult, path: str | Path) -> None:
        """Write JSON report to *path*."""
        Path(path).write_text(self.to_json(result), encoding="utf-8")

    # ------------------------------------------------------------------
    # Markdown
    # ------------------------------------------------------------------

    def to_markdown(
        self,
        result: BenchmarkResult,
        *,
        competitors: dict[str, dict[str, Any]] | None = None,
    ) -> str:
        """Generate a Markdown report.

        Parameters
        ----------
        result : BenchmarkResult
            The Skopaq benchmark result.
        competitors : dict | None
            Optional mapping of ``{competitor_name: {metric_name: value}}``.
            When provided, a comparison table is included.
        """
        lines: list[str] = []
        m = result.metrics

        lines.append(f"# Benchmark Report: {result.app_name}")
        lines.append("")
        lines.append(f"**Version:** {result.version}  ")
        lines.append(f"**Date:** {result.timestamp}  ")
        lines.append(f"**Duration:** {result.duration_seconds:.1f}s  ")
        lines.append(f"**Overall Score:** {m.overall_score:.1f}/100")
        lines.append("")

        # ── Metric table ─────────────────────────────────────────────
        lines.append("## Metrics")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("|--------|-------|")
        lines.append(f"| Discovery Coverage | {m.discovery_coverage:.1%} |")
        lines.append(f"| Flow Coverage | {m.flow_coverage:.1%} |")
        lines.append(f"| Mutation Score | {m.mutation_score:.1%} |")
        lines.append(f"| False Positive Rate | {m.false_positive_rate:.1%} |")
        lines.append(f"| Heal Rate | {m.heal_rate:.1%} |")
        lines.append(f"| Heal Accuracy | {m.heal_accuracy:.1%} |")
        lines.append(f"| Time to Test | {m.time_to_test:.1f}s |")
        lines.append(f"| Cost per Test | ${m.cost_per_test:.4f} |")
        lines.append("")

        # ── Comparison table ─────────────────────────────────────────
        if competitors:
            lines.append("## Comparison")
            lines.append("")
            cols = ["Skopaq"] + list(competitors.keys())
            header = "| Metric | " + " | ".join(cols) + " |"
            sep = "|--------| " + " | ".join("---" for _ in cols) + " |"
            lines.append(header)
            lines.append(sep)

            rows = [
                ("Discovery Coverage", "discovery_coverage", True),
                ("Flow Coverage", "flow_coverage", True),
                ("Mutation Score", "mutation_score", True),
                ("False Positive Rate", "false_positive_rate", True),
                ("Heal Rate", "heal_rate", True),
                ("Heal Accuracy", "heal_accuracy", True),
                ("Time to Test", "time_to_test", False),
                ("Cost per Test", "cost_per_test", False),
            ]

            for label, key, is_pct in rows:
                skopaq_val = getattr(m, key)
                if is_pct:
                    cells = [f"{skopaq_val:.1%}"]
                elif key == "cost_per_test":
                    cells = [f"${skopaq_val:.4f}"]
                else:
                    cells = [f"{skopaq_val:.1f}s"]

                for comp_name in competitors:
                    cval = competitors[comp_name].get(key)
                    if cval is None:
                        cells.append("N/A")
                    elif is_pct:
                        cells.append(f"{cval:.1%}")
                    elif key == "cost_per_test":
                        cells.append(f"${cval:.4f}")
                    else:
                        cells.append(f"{cval:.1f}s")

                lines.append(f"| {label} | " + " | ".join(cells) + " |")

            lines.append("")

        # ── Mutation details ─────────────────────────────────────────
        if result.mutation_details:
            lines.append("## Mutation Details")
            lines.append("")
            lines.append("| Type | Detected | Description |")
            lines.append("|------|----------|-------------|")
            for md in result.mutation_details:
                detected = "Yes" if md.get("detected") else "No"
                lines.append(
                    f"| {md.get('mutation_type', '?')} | {detected} "
                    f"| {md.get('description', '')[:60]} |"
                )
            lines.append("")

        # ── Errors ───────────────────────────────────────────────────
        if result.errors:
            lines.append("## Errors")
            lines.append("")
            for err in result.errors:
                lines.append(f"- {err}")
            lines.append("")

        return "\n".join(lines)

    def save_markdown(
        self,
        result: BenchmarkResult,
        path: str | Path,
        *,
        competitors: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        """Write Markdown report to *path*."""
        md = self.to_markdown(result, competitors=competitors)
        Path(path).write_text(md, encoding="utf-8")
