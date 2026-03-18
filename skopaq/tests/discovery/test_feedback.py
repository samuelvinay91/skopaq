"""Tests for FeedbackProcessor — no LLM calls."""
import pytest
from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode, Transition, Action
from src.discovery.feedback import FeedbackProcessor


class TestFeedbackProcessor:
    def _build_graph_with_edges(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", id="n1", dom_hash="h1")
        n2 = PageNode(url="https://example.com/about", title="About", id="n2", dom_hash="h2")
        g.add_node(n1)
        g.add_node(n2)
        edge = Transition(
            id="e1", source_node_id="n1", target_node_id="n2",
            action=Action(type="click", element_selector="a.about", element_label="About"),
        )
        g.add_edge(edge)
        return g

    def test_annotate_passed(self):
        g = self._build_graph_with_edges()
        results = [{"test_id": "t1", "status": "passed", "steps": [
            {"action": "click", "target": "a.about"},
        ]}]
        fp = FeedbackProcessor()
        fp.annotate(g, results, healed_specs=[])
        edge = g.edges[0]
        assert edge.execution_count == 1
        assert edge.last_status == "passed"

    def test_annotate_failed(self):
        g = self._build_graph_with_edges()
        results = [{"test_id": "t1", "status": "failed", "steps": [
            {"action": "click", "target": "a.about"},
        ]}]
        fp = FeedbackProcessor()
        fp.annotate(g, results, healed_specs=[])
        edge = g.edges[0]
        assert edge.last_status == "failed"

    def test_reliability_scoring(self):
        g = self._build_graph_with_edges()
        edge = g.edges[0]
        edge.execution_count = 4
        edge.last_status = "passed"
        fp = FeedbackProcessor()
        fp.compute_reliability(g)
        assert edge.reliability_score > 0.0

    def test_healing_updates_selector(self):
        g = self._build_graph_with_edges()
        healed = [{
            "test_id": "t1",
            "success": True,
            "healed_spec": {
                "steps": [{"action": "click", "target": "a.about-new"}],
            },
        }]
        fp = FeedbackProcessor()
        fp.annotate(g, [], healed_specs=healed)
        edge = g.edges[0]
        assert edge.action.element_selector == "a.about-new"

    def test_decay_stale_edges(self):
        g = self._build_graph_with_edges()
        edge = g.edges[0]
        edge.reliability_score = 0.9
        edge.execution_count = 10
        fp = FeedbackProcessor()
        fp.decay_stale(g, max_stale_runs=5, current_run_number=16)
        assert edge.reliability_score < 0.9
