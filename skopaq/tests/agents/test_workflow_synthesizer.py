"""Tests for WorkflowSynthesizer."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.workflow_synthesizer import WorkflowSynthesizer
from src.discovery.graph import ExplorationGraph
from src.discovery.models import Action, PageNode, Transition, Workflow


class TestWorkflowSynthesizer:

    @patch("src.core.config.get_settings")
    def test_inherits_base_agent(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        from src.agents.base import BaseAgent

        agent = WorkflowSynthesizer()
        assert isinstance(agent, BaseAgent)

    def _build_checkout_graph(self) -> ExplorationGraph:
        g = ExplorationGraph(app_url="https://shop.com")
        login = PageNode(
            url="https://shop.com/login", title="Login", id="login",
            dom_hash="h1", page_type="auth", priority=0.9,
        )
        dash = PageNode(
            url="https://shop.com/", title="Dashboard", id="dash",
            dom_hash="h2", page_type="dashboard", priority=0.7,
        )
        products = PageNode(
            url="https://shop.com/products", title="Products", id="products",
            dom_hash="h3", page_type="product_list", priority=0.8,
        )
        cart = PageNode(
            url="https://shop.com/cart", title="Cart", id="cart",
            dom_hash="h4", page_type="form", priority=0.9,
        )
        checkout = PageNode(
            url="https://shop.com/checkout", title="Checkout", id="checkout",
            dom_hash="h5", page_type="form", priority=1.0,
        )

        for n in [login, dash, products, cart, checkout]:
            g.add_node(n)

        edges = [
            ("login", "dash", "submit", "button.login", "Log In"),
            ("dash", "products", "click", "a.products", "Products"),
            ("products", "cart", "click", "button.add-to-cart", "Add to Cart"),
            ("cart", "checkout", "click", "button.checkout", "Checkout"),
        ]
        for src, tgt, atype, sel, label in edges:
            g.add_edge(Transition(
                source_node_id=src,
                target_node_id=tgt,
                action=Action(type=atype, element_selector=sel, element_label=label),
            ))
        return g

    @patch("src.core.config.get_settings")
    def test_find_critical_paths(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        paths = agent._find_critical_paths(g)
        assert len(paths) >= 1
        path_nodes: set[str] = set()
        for path in paths:
            for edge in path:
                path_nodes.add(edge.source_node_id)
                path_nodes.add(edge.target_node_id)
        assert "checkout" in path_nodes

    @patch("src.core.config.get_settings")
    def test_find_form_chains(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        chains = agent._find_form_chains(g)
        # cart -> checkout is a form-to-form chain
        assert len(chains) >= 1

    @pytest.mark.asyncio
    @patch("src.core.config.get_settings")
    async def test_synthesize_workflows(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = json.dumps(
                [{"index": 0, "priority": 0.95, "name": "Checkout flow"}]
            )
            workflows = await agent.synthesize(g)
            assert len(workflows) >= 1

    @pytest.mark.asyncio
    @patch("src.core.config.get_settings")
    async def test_generate_test_specs(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        # Build a Workflow from the graph edges (actions extracted from transitions)
        wf = Workflow(
            name="Checkout",
            description="Full checkout flow",
            steps=[edge.action for edge in g.edges],
            priority=0.9,
        )
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = json.dumps(
                {"assertions": [{"type": "element_visible", "target": ".success"}]}
            )
            specs = await agent._workflow_to_test_specs(wf)
            assert len(specs) >= 1
            assert specs[0].name
            assert len(specs[0].steps) > 0

    @pytest.mark.asyncio
    @patch("src.core.config.get_settings")
    async def test_execute_updates_state(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()

        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = json.dumps(
                [{"index": 0, "priority": 0.95, "name": "Checkout flow"}]
            )
            state = {"exploration_graph": g}
            updated = await agent.execute(state)
            assert "test_specs" in updated
            assert "workflows" in updated

    @pytest.mark.asyncio
    @patch("src.core.config.get_settings")
    async def test_execute_error_without_graph(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        state = await agent.execute({})
        assert "error" in state

    @patch("src.core.config.get_settings")
    def test_system_prompt(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        prompt = agent._get_system_prompt()
        assert "workflow" in prompt.lower()

    @patch("src.core.config.get_settings")
    def test_find_critical_paths_empty_graph(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = WorkflowSynthesizer()
        g = ExplorationGraph(app_url="https://empty.com")
        paths = agent._find_critical_paths(g)
        assert paths == []
