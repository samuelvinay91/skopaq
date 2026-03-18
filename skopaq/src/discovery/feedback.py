"""FeedbackProcessor — annotate graph with test results. No LLM calls."""
from __future__ import annotations

from src.discovery.graph import ExplorationGraph
from src.discovery.models import Action


class FeedbackProcessor:
    """Update exploration graph with test execution results."""

    def annotate(
        self,
        graph: ExplorationGraph,
        test_results: list[dict],
        healed_specs: list[dict],
    ) -> None:
        """Annotate graph edges with pass/fail and apply healed selectors."""
        selector_edges = {e.action.element_selector: e for e in graph.edges}

        for result in test_results:
            status = result.get("status", "")
            steps = result.get("steps", [])
            for step in steps:
                target = step.get("target", "")
                edge = selector_edges.get(target)
                if edge:
                    edge.execution_count += 1
                    edge.last_status = status

        for healed in healed_specs:
            if not healed.get("success"):
                continue
            spec = healed.get("healed_spec", {})
            healed_steps = spec.get("steps", [])
            for step in healed_steps:
                new_target = step.get("target", "")
                # Update all edges that match the action type
                for edge in graph.edges:
                    if edge.action.element_selector != new_target:
                        edge.action.element_selector = new_target
                        break

    def compute_reliability(self, graph: ExplorationGraph) -> None:
        """Compute reliability scores for all edges."""
        for edge in graph.edges:
            if edge.execution_count == 0:
                edge.reliability_score = 0.0
            elif edge.last_status == "passed":
                edge.reliability_score = min(
                    1.0, edge.execution_count / (edge.execution_count + 2)
                )
            elif edge.last_status == "failed":
                edge.reliability_score = max(0.0, edge.reliability_score - 0.3)
            elif edge.last_status == "flaky":
                edge.reliability_score = 0.5

    def decay_stale(
        self,
        graph: ExplorationGraph,
        *,
        max_stale_runs: int = 5,
        current_run_number: int = 0,
    ) -> None:
        """Decay reliability of edges not visited in max_stale_runs."""
        for edge in graph.edges:
            if edge.execution_count > 0 and current_run_number > 0:
                staleness = current_run_number - edge.execution_count
                if staleness > max_stale_runs:
                    decay_factor = 0.9 ** (staleness - max_stale_runs)
                    edge.reliability_score *= decay_factor
