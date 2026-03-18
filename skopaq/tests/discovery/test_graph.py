"""Tests for ExplorationGraph operations."""
import pytest
from src.discovery.models import PageNode, Element, Transition, Action, LearnedPattern
from src.discovery.graph import ExplorationGraph


class TestExplorationGraphBasic:
    def test_create_empty(self):
        g = ExplorationGraph(app_url="https://example.com")
        assert g.app_url == "https://example.com"
        assert g.app_id  # derived from domain
        assert len(g.nodes) == 0
        assert len(g.edges) == 0

    def test_add_node(self):
        g = ExplorationGraph(app_url="https://example.com")
        node = PageNode(url="https://example.com", title="Home")
        node_id = g.add_node(node)
        assert node_id == node.id
        assert len(g.nodes) == 1

    def test_add_duplicate_node_updates(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", dom_hash="abc123")
        n2 = PageNode(url="https://example.com", title="Home v2", dom_hash="abc123")
        g.add_node(n1)
        g.add_node(n2)
        assert len(g.nodes) == 1

    def test_add_node_new_variant(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", dom_hash="abc")
        n2 = PageNode(url="https://example.com", title="Home v2", dom_hash="def")
        g.add_node(n1)
        g.add_node(n2)
        assert len(g.nodes) == 2

    def test_add_edge(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home")
        n2 = PageNode(url="https://example.com/about", title="About")
        g.add_node(n1)
        g.add_node(n2)
        action = Action(type="click", element_selector="a.about", element_label="About")
        edge = Transition(source_node_id=n1.id, target_node_id=n2.id, action=action)
        edge_id = g.add_edge(edge)
        assert len(g.edges) == 1
        assert edge_id == edge.id

    def test_find_node(self):
        g = ExplorationGraph(app_url="https://example.com")
        node = PageNode(url="https://example.com", title="Home", dom_hash="abc")
        g.add_node(node)
        found = g.find_node("https://example.com", "abc")
        assert found is not None
        assert found.id == node.id
        assert g.find_node("https://other.com", "abc") is None

    def test_get_unexplored_elements(self):
        g = ExplorationGraph(app_url="https://example.com")
        node = PageNode(
            url="https://example.com", title="Home",
            elements=[
                Element(selector="#btn1", element_type="button", label="Btn1", explored=True),
                Element(selector="#btn2", element_type="button", label="Btn2", explored=False),
                Element(selector="#btn3", element_type="button", label="Btn3", explored=False),
            ],
        )
        g.add_node(node)
        unexplored = g.get_unexplored_elements(node.id)
        assert len(unexplored) == 2

    def test_get_coverage(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://a.com", title="A", exploration_coverage=1.0)
        n2 = PageNode(url="https://b.com", title="B", exploration_coverage=0.5)
        g.add_node(n1)
        g.add_node(n2)
        assert g.get_coverage() == pytest.approx(0.75)

    def test_get_coverage_empty(self):
        g = ExplorationGraph(app_url="https://example.com")
        assert g.get_coverage() == 0.0


class TestExplorationGraphSerialization:
    def test_to_dict_roundtrip(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", dom_hash="h1")
        n2 = PageNode(url="https://example.com/about", title="About", dom_hash="h2")
        g.add_node(n1)
        g.add_node(n2)
        action = Action(type="navigate", element_selector="a", element_label="About")
        g.add_edge(Transition(source_node_id=n1.id, target_node_id=n2.id, action=action))
        g.learned_patterns.append(LearnedPattern(
            trigger="cookie-banner", classification="dismissable_overlay",
            action="dismiss", confidence=1.0, source_run_id="run-1",
        ))
        d = g.to_dict()
        restored = ExplorationGraph.from_dict(d)
        assert restored.app_url == g.app_url
        assert len(restored.nodes) == 2
        assert len(restored.edges) == 1
        assert len(restored.learned_patterns) == 1

    def test_to_mermaid(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", id="n1")
        n2 = PageNode(url="https://example.com/about", title="About", id="n2")
        g.add_node(n1)
        g.add_node(n2)
        action = Action(type="click", element_selector="a", element_label="About link")
        g.add_edge(Transition(source_node_id="n1", target_node_id="n2", action=action))
        mermaid = g.to_mermaid()
        assert "graph TD" in mermaid
        assert "n1" in mermaid
        assert "n2" in mermaid


class TestExplorationGraphAnalysis:
    def _build_linear_graph(self):
        g = ExplorationGraph(app_url="https://example.com")
        a = PageNode(url="https://example.com", title="A", id="a", dom_hash="ha")
        b = PageNode(url="https://example.com/b", title="B", id="b", dom_hash="hb")
        c = PageNode(url="https://example.com/c", title="C", id="c", dom_hash="hc")
        g.add_node(a)
        g.add_node(b)
        g.add_node(c)
        g.add_edge(Transition(
            source_node_id="a", target_node_id="b",
            action=Action(type="click", element_selector="a.b", element_label="B"),
        ))
        g.add_edge(Transition(
            source_node_id="b", target_node_id="c",
            action=Action(type="click", element_selector="a.c", element_label="C"),
        ))
        return g

    def test_find_paths(self):
        g = self._build_linear_graph()
        paths = g.find_paths("a", "c")
        assert len(paths) == 1
        assert len(paths[0]) == 2

    def test_find_paths_no_path(self):
        g = self._build_linear_graph()
        paths = g.find_paths("c", "a")
        assert len(paths) == 0

    def test_get_high_priority_nodes(self):
        g = ExplorationGraph(app_url="https://example.com")
        g.add_node(PageNode(url="https://a.com", title="High", priority=0.9, dom_hash="h1"))
        g.add_node(PageNode(url="https://b.com", title="Low", priority=0.2, dom_hash="h2"))
        g.add_node(PageNode(url="https://c.com", title="Med", priority=0.6, dom_hash="h3"))
        high = g.get_high_priority_nodes(min_priority=0.5)
        assert len(high) == 2

    def test_add_edge_deduplicates(self):
        """Adding the same edge (source+target+selector) twice updates instead of duplicating."""
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", id="n1", dom_hash="h1")
        n2 = PageNode(url="https://example.com/about", title="About", id="n2", dom_hash="h2")
        g.add_node(n1)
        g.add_node(n2)
        e1 = Transition(
            source_node_id="n1", target_node_id="n2",
            action=Action(type="click", element_selector="a.about", element_label="About"),
            reliability_score=0.5,
        )
        e2 = Transition(
            source_node_id="n1", target_node_id="n2",
            action=Action(type="click", element_selector="a.about", element_label="About v2"),
            reliability_score=0.8,
        )
        id1 = g.add_edge(e1)
        id2 = g.add_edge(e2)
        assert len(g.edges) == 1  # deduplicated
        assert id1 == id2  # returns existing edge id
        assert g.edges[0].action.element_label == "About v2"  # action updated
        assert g.edges[0].reliability_score == 0.8  # max reliability kept
