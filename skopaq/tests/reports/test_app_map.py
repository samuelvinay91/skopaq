"""Tests for App Map visualization in reports."""
from __future__ import annotations


_EXPLORATION_GRAPH = {
    "app_url": "https://example.com",
    "nodes": [
        {
            "id": "n1",
            "url": "https://example.com",
            "title": "Home",
            "status": "explored",
            "page_type": "dashboard",
            "dom_hash": "h1",
            "elements": [],
            "priority": 0.8,
            "exploration_coverage": 1.0,
            "depth": 0,
            "requires_auth": False,
            "discovered_at": "",
            "last_visited_at": "",
        },
        {
            "id": "n2",
            "url": "https://example.com/about",
            "title": "About",
            "status": "discovered",
            "page_type": "static",
            "dom_hash": "h2",
            "elements": [],
            "priority": 0.3,
            "exploration_coverage": 0.0,
            "depth": 1,
            "requires_auth": False,
            "discovered_at": "",
            "last_visited_at": "",
        },
    ],
    "edges": [
        {
            "id": "e1",
            "source_node_id": "n1",
            "target_node_id": "n2",
            "action": {
                "type": "click",
                "element_selector": "a.about",
                "element_label": "About",
            },
            "preconditions": [],
            "postconditions": [],
            "is_destructive": False,
            "reliability_score": 0.8,
            "execution_count": 3,
            "last_status": "passed",
            "discovered_at": "",
        },
    ],
    "workflows": [],
    "learned_patterns": [],
}


def _make_state(**overrides) -> dict:
    """Build a minimal SupervisorState dict for report construction."""
    state = {
        "app_url": "https://example.com",
        "run_id": "test-run-id-12345678",
        "passed_count": 1,
        "failed_count": 0,
        "test_specs": [],
        "test_results": [],
        "healed_specs": [],
        "agent_log": [],
        "total_cost": 0.01,
    }
    state.update(overrides)
    return state


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_pipeline_report_stores_exploration_graph():
    """PipelineReport.from_supervisor_state should capture exploration_graph."""
    from src.reports.models import PipelineReport

    state = _make_state(exploration_graph=_EXPLORATION_GRAPH)
    report = PipelineReport.from_supervisor_state(state)
    assert report.exploration_graph is not None
    assert report.exploration_graph["app_url"] == "https://example.com"
    assert len(report.exploration_graph["nodes"]) == 2


def test_pipeline_report_to_dict_includes_exploration_graph():
    """to_dict() should include the exploration_graph when present."""
    from src.reports.models import PipelineReport

    state = _make_state(exploration_graph=_EXPLORATION_GRAPH)
    report = PipelineReport.from_supervisor_state(state)
    d = report.to_dict()
    assert "exploration_graph" in d
    assert d["exploration_graph"]["app_url"] == "https://example.com"


def test_pipeline_report_to_dict_none_when_absent():
    """to_dict() should have None for exploration_graph when not provided."""
    from src.reports.models import PipelineReport

    state = _make_state()
    report = PipelineReport.from_supervisor_state(state)
    d = report.to_dict()
    assert "exploration_graph" in d
    assert d["exploration_graph"] is None


def test_html_report_has_app_map():
    """HTML report should render app map when exploration_graph is present."""
    from src.reports.formatters.html_fmt import format_html
    from src.reports.models import PipelineReport

    state = _make_state(exploration_graph=_EXPLORATION_GRAPH)
    report = PipelineReport.from_supervisor_state(state)
    html = format_html(report)

    assert "App Map" in html
    assert "Home" in html
    assert "About" in html
    # Should show node statuses
    assert "explored" in html
    assert "discovered" in html


def test_html_report_no_app_map_when_absent():
    """HTML report should NOT render app map section without exploration_graph."""
    from src.reports.formatters.html_fmt import format_html
    from src.reports.models import PipelineReport

    state = _make_state()
    report = PipelineReport.from_supervisor_state(state)
    html = format_html(report)
    assert "App Map" not in html


def test_html_report_shows_edges():
    """HTML report app map section should show transitions (edges)."""
    from src.reports.formatters.html_fmt import format_html
    from src.reports.models import PipelineReport

    state = _make_state(exploration_graph=_EXPLORATION_GRAPH)
    report = PipelineReport.from_supervisor_state(state)
    html = format_html(report)

    # Edge label "About" (element_label from the action)
    assert "About" in html
    # Reliability score
    assert "0.8" in html or "80" in html


def test_markdown_report_has_app_map():
    """Markdown report should render app map with Mermaid diagram."""
    from src.reports.formatters.markdown_fmt import format_markdown
    from src.reports.models import PipelineReport

    state = _make_state(exploration_graph=_EXPLORATION_GRAPH)
    report = PipelineReport.from_supervisor_state(state)
    md = format_markdown(report)

    assert "App Map" in md
    assert "graph TD" in md  # Mermaid diagram
    assert "Home" in md
    assert "About" in md


def test_markdown_report_no_app_map_when_absent():
    """Markdown report should NOT render app map section without graph."""
    from src.reports.formatters.markdown_fmt import format_markdown
    from src.reports.models import PipelineReport

    state = _make_state()
    report = PipelineReport.from_supervisor_state(state)
    md = format_markdown(report)
    assert "App Map" not in md


def test_markdown_mermaid_has_nodes_and_edges():
    """Mermaid diagram in markdown should include node definitions and edges."""
    from src.reports.formatters.markdown_fmt import format_markdown
    from src.reports.models import PipelineReport

    state = _make_state(exploration_graph=_EXPLORATION_GRAPH)
    report = PipelineReport.from_supervisor_state(state)
    md = format_markdown(report)

    # Mermaid node definitions
    assert 'n1["Home"]' in md
    assert 'n2["About"]' in md
    # Mermaid edge
    assert "n1 -->" in md
    assert "n2" in md
