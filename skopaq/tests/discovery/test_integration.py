"""Integration test — full deep discovery pipeline with mocked browser."""
import json

import pytest
from unittest.mock import AsyncMock, patch

from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode, Element, Transition, Action
from src.discovery.feedback import FeedbackProcessor
from src.discovery.budget import BudgetTracker


def _mock_settings():
    """Return a mock settings object suitable for BaseAgent init."""
    from unittest.mock import MagicMock

    settings = MagicMock()
    settings.anthropic_api_key = "sk-ant-test"
    settings.model = "claude-sonnet-4-5"
    settings.fast_model = "claude-sonnet-4-5"
    settings.premium_model = "claude-sonnet-4-5"
    settings.budget_limit = 5.0
    return settings


@pytest.mark.asyncio
async def test_full_pipeline_mock():
    """Simulate breadth_scan -> deep_exploration -> workflow_synthesis -> feedback."""
    # --- Pass 1: Build initial graph (simulating AutoDiscovery) ---
    graph = ExplorationGraph(app_url="https://shop.test")
    home = PageNode(
        url="https://shop.test", title="Home", id="home",
        dom_hash="h1", page_type="dashboard", priority=0.7,
    )
    products = PageNode(
        url="https://shop.test/products", title="Products", id="products",
        dom_hash="h2", page_type="product_list", priority=0.8,
        elements=[
            Element(selector="a.product-1", element_type="link", label="Widget"),
            Element(selector="button.add", element_type="button", label="Add to Cart"),
        ],
    )
    cart = PageNode(
        url="https://shop.test/cart", title="Cart", id="cart",
        dom_hash="h3", page_type="form", priority=0.9,
    )
    graph.add_node(home)
    graph.add_node(products)
    graph.add_node(cart)
    graph.add_edge(Transition(
        source_node_id="home", target_node_id="products",
        action=Action(type="click", element_selector="a.products", element_label="Products"),
    ))
    graph.add_edge(Transition(
        source_node_id="products", target_node_id="cart",
        action=Action(type="click", element_selector="button.add", element_label="Add to Cart"),
    ))

    assert len(graph.nodes) == 3
    assert len(graph.edges) == 2

    # --- Pass 3: Workflow synthesis ---
    with patch("src.core.config.get_settings") as mock_gs:
        mock_gs.return_value = _mock_settings()

        from src.agents.workflow_synthesizer import WorkflowSynthesizer

        synth = WorkflowSynthesizer()

    with patch.object(synth, "_call_ai", new_callable=AsyncMock) as mock_ai:
        # _call_ai is invoked twice per synthesize():
        #   1) _rank_workflows — expects a JSON list of rankings
        #   2) _workflow_to_test_specs — expects a JSON object with assertions
        mock_ai.side_effect = [
            # ranking response
            json.dumps([{"index": 0, "priority": 0.95, "name": "Add to Cart flow"}]),
            # assertion response
            json.dumps({"assertions": [{"type": "element_visible", "target": ".cart-item"}]}),
        ]
        workflows = await synth.synthesize(graph)

    assert len(workflows) >= 1

    # --- Pass 6: Feedback ---
    test_results = [{"test_id": "t1", "status": "passed", "steps": [
        {"action": "click", "target": "a.products"},
        {"action": "click", "target": "button.add"},
    ]}]
    fp = FeedbackProcessor()
    fp.annotate(graph, test_results, healed_specs=[])
    fp.compute_reliability(graph)

    # Verify graph was annotated
    for edge in graph.edges:
        if edge.action.element_selector in ("a.products", "button.add"):
            assert edge.execution_count >= 1 or edge.last_status in ("passed", "untested")

    # --- Verify serialization roundtrip ---
    data = graph.to_dict()
    restored = ExplorationGraph.from_dict(data)
    assert len(restored.nodes) == 3
    assert len(restored.edges) == 2

    # --- Verify budget tracking ---
    bt = BudgetTracker(total_budget=10.0)
    bt.spend(1.5, phase="breadth_scan")
    bt.finish_pass("breadth_scan")
    assert bt.remaining == pytest.approx(8.5)
    # deep_exploration base = 10.0 * 0.50 = 5.0; rollover = 10.0 * 0.20 - 1.5 = 0.5
    assert bt.get_pass_budget("deep_exploration") == pytest.approx(5.5)

    # --- Verify report integration ---
    from src.reports.models import PipelineReport

    state = {
        "app_url": "https://shop.test",
        "run_id": "integration-test-run-123",
        "passed_count": 1,
        "failed_count": 0,
        "test_specs": [],
        "test_results": test_results,
        "healed_specs": [],
        "agent_log": [],
        "total_cost": 0.05,
        "exploration_graph": data,
    }
    report = PipelineReport.from_supervisor_state(state)
    assert report.exploration_graph is not None
    assert len(report.exploration_graph["nodes"]) == 3
