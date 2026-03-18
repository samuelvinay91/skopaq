"""Tests for DeepExplorerAgent."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.deep_explorer import DeepExplorerAgent
from src.discovery.graph import ExplorationGraph
from src.discovery.models import Element, PageNode


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_agent() -> DeepExplorerAgent:
    """Create a DeepExplorerAgent with mocked settings."""
    with patch("src.core.config.get_settings") as mock_settings:
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0
        return DeepExplorerAgent()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestDeepExplorerAgent:
    def test_inherits_base_agent(self):
        from src.agents.base import BaseAgent

        agent = _make_agent()
        assert isinstance(agent, BaseAgent)

    def test_system_prompt(self):
        agent = _make_agent()
        prompt = agent._get_system_prompt()
        assert "exploration" in prompt.lower() or "explore" in prompt.lower()

    async def test_classify_element_worth_exploring(self):
        agent = _make_agent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"explore": true, "reason": "submit button"}'
            result = await agent._classify_element(
                Element(selector="button.submit", element_type="button", label="Submit Order"),
                page_context="Checkout page",
            )
            assert result["explore"] is True

    async def test_classify_element_skip_decorative(self):
        agent = _make_agent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"explore": false, "reason": "decorative icon"}'
            result = await agent._classify_element(
                Element(selector="i.icon-star", element_type="button", label=""),
                page_context="Product page",
            )
            assert result["explore"] is False

    async def test_classify_element_fallback_on_exception(self):
        """On AI failure, _classify_element falls back to type-based heuristics."""
        agent = _make_agent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.side_effect = Exception("API unavailable")

            # Buttons are worth exploring by default
            result = await agent._classify_element(
                Element(selector="#submit", element_type="button", label="Submit"),
                page_context="Form page",
            )
            assert result["explore"] is True

            # Inputs are worth exploring by default
            result_input = await agent._classify_element(
                Element(selector="#email", element_type="input", label="Email"),
                page_context="Form page",
            )
            assert result_input["explore"] is True

    async def test_generate_form_data(self):
        agent = _make_agent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"email": "test@example.com", "name": "Test User"}'
            data = await agent._generate_form_data([
                {"type": "email", "name": "email", "placeholder": "Your email"},
                {"type": "text", "name": "name", "placeholder": "Full name"},
            ])
            assert "email" in data
            assert "@" in data["email"]

    async def test_generate_form_data_fallback_on_exception(self):
        """On AI failure, _generate_form_data falls back to type-based defaults."""
        agent = _make_agent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.side_effect = Exception("API unavailable")
            data = await agent._generate_form_data([
                {"type": "email", "name": "email"},
                {"type": "text", "name": "name"},
                {"type": "password", "name": "password"},
            ])
            assert "email" in data
            assert "@" in data["email"]
            assert "name" in data
            assert "password" in data

    def test_explore_node_plan(self):
        """Verify we can identify unexplored elements on a node."""
        agent = _make_agent()
        node = PageNode(
            url="https://example.com/checkout",
            title="Checkout",
            priority=0.9,
            elements=[
                Element(selector="#email", element_type="input", label="Email", explored=False),
                Element(selector="#submit", element_type="button", label="Submit", explored=False),
                Element(selector=".logo", element_type="link", label="Home", explored=True),
            ],
        )
        unexplored = [e for e in node.elements if not e.explored]
        assert len(unexplored) == 2

    async def test_explore_node_marks_elements(self):
        """_explore_node iterates unexplored elements and marks them explored."""
        agent = _make_agent()
        graph = ExplorationGraph(app_url="https://example.com")
        node = PageNode(
            url="https://example.com/checkout",
            title="Checkout",
            priority=0.9,
            elements=[
                Element(selector="#email", element_type="input", label="Email", explored=False),
                Element(selector="#submit", element_type="button", label="Submit", explored=False),
            ],
        )
        graph.add_node(node)

        from src.discovery.budget import BudgetTracker

        budget = BudgetTracker(total_budget=15.0)

        # Mock _classify_element to always say "explore"
        with patch.object(agent, "_classify_element", new_callable=AsyncMock) as mock_classify:
            mock_classify.return_value = {"explore": True, "reason": "important element"}
            explored = await agent._explore_node(graph, node, budget)

        assert explored >= 1
        # At least one element should be marked explored
        explored_count = sum(1 for e in node.elements if e.explored)
        assert explored_count >= 1

    async def test_execute_reads_graph_from_state(self):
        """execute() reads exploration_graph from state and explores high-priority nodes."""
        agent = _make_agent()

        graph = ExplorationGraph(app_url="https://example.com")
        node = PageNode(
            url="https://example.com",
            title="Home",
            priority=0.8,
            elements=[
                Element(selector="#nav-link", element_type="link", label="About", explored=False),
            ],
        )
        graph.add_node(node)

        state = {
            "exploration_graph": graph,
        }

        with patch.object(agent, "_explore_node", new_callable=AsyncMock) as mock_explore:
            mock_explore.return_value = 1
            result = await agent.execute(state)

        assert "exploration_graph" in result
        # _explore_node should have been called for the high-priority node
        mock_explore.assert_called_once()

    async def test_execute_without_graph_returns_error(self):
        """execute() returns an error when exploration_graph is missing from state."""
        agent = _make_agent()
        result = await agent.execute({})
        assert "error" in result

    async def test_interact_with_element_click(self):
        """_interact_with_element clicks buttons and links."""
        agent = _make_agent()
        graph = ExplorationGraph(app_url="https://example.com")
        node = PageNode(url="https://example.com", title="Home")
        graph.add_node(node)

        element = Element(selector="#btn", element_type="button", label="Click Me")

        page = AsyncMock()
        page.click = AsyncMock()
        page.url = "https://example.com"
        page.title = AsyncMock(return_value="Home")
        page.content = AsyncMock(return_value="<html></html>")
        page.wait_for_load_state = AsyncMock()

        await agent._interact_with_element(graph, node, element, page)
        page.click.assert_called_once_with("#btn", timeout=5000)

    async def test_interact_with_element_fill(self):
        """_interact_with_element fills input fields."""
        agent = _make_agent()
        graph = ExplorationGraph(app_url="https://example.com")
        node = PageNode(url="https://example.com", title="Form")
        graph.add_node(node)

        element = Element(selector="#email", element_type="input", label="Email")

        page = AsyncMock()
        page.fill = AsyncMock()
        page.url = "https://example.com"
        page.title = AsyncMock(return_value="Form")
        page.content = AsyncMock(return_value="<html></html>")
        page.wait_for_load_state = AsyncMock()

        with patch.object(agent, "_generate_form_data", new_callable=AsyncMock) as mock_gen:
            mock_gen.return_value = {"email": "test@test.com"}
            await agent._interact_with_element(graph, node, element, page)

        page.fill.assert_called_once_with("#email", "test@test.com", timeout=5000)

    async def test_explore_with_browser_detects_new_page(self):
        """explore_with_browser records a new node when URL changes after interaction."""
        agent = _make_agent()
        graph = ExplorationGraph(app_url="https://example.com")
        node = PageNode(
            url="https://example.com",
            title="Home",
            dom_hash="hash1",
            elements=[
                Element(selector="#about-link", element_type="link", label="About", explored=False),
            ],
        )
        graph.add_node(node)

        from src.discovery.budget import BudgetTracker

        budget = BudgetTracker(total_budget=15.0)

        # Set up page mock that changes URL after click
        url_holder = {"url": "https://example.com"}
        page = AsyncMock()
        type(page).url = property(lambda self: url_holder["url"])
        page.title = AsyncMock(return_value="About")
        page.content = AsyncMock(return_value="<html><body>About page</body></html>")
        page.click = AsyncMock()
        page.wait_for_load_state = AsyncMock()
        page.go_back = AsyncMock()

        # After click, URL changes
        async def _click_changes_url(*args, **kwargs):
            url_holder["url"] = "https://example.com/about"

        page.click.side_effect = _click_changes_url

        with patch.object(agent, "_classify_element", new_callable=AsyncMock) as mock_cls:
            mock_cls.return_value = {"explore": True, "reason": "nav link"}
            explored = await agent.explore_with_browser(graph, node, page, budget)

        assert explored >= 1
        # A new node should have been added for the /about page
        assert len(graph.nodes) >= 2
        urls = [n.url for n in graph.nodes]
        assert "https://example.com/about" in urls
