"""Tests for AutoDiscoveryAgent — crawl, analyse, and generate test suggestions."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents.auto_discovery import AutoDiscoveryAgent, _robust_json_parse
from src.storage.models import DiscoveredPage, DiscoveryResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _vision_response() -> str:
    """Fake Claude Vision JSON for a login page."""
    return json.dumps({
        "description": "Login page for the application",
        "page_type": "login",
        "key_actions": ["Enter credentials", "Click login"],
        "possible_flows": ["User login flow"],
        "element_purposes": {"Login": "Submit credentials"},
        "test_priority": "critical",
    })


def _flows_response() -> str:
    """Fake AI response for flow analysis."""
    return json.dumps({
        "flows": [
            {
                "name": "User Login",
                "description": "Log in with email and password",
                "category": "authentication",
                "priority": "critical",
                "start_url": "/login",
                "steps": [
                    {"page": "/login", "action": "fill credentials"},
                    {"page": "/login", "action": "click submit"},
                    {"page": "/dashboard", "action": "verify login"},
                ],
            }
        ]
    })


def _tests_response() -> str:
    """Fake AI response for test suggestions."""
    return json.dumps({
        "tests": [
            {
                "name": "Login happy path",
                "description": "User logs in successfully",
                "priority": "critical",
                "steps": [
                    {"action": "goto", "target": "/login"},
                    {"action": "fill", "target": "#email", "value": "a@b.com"},
                    {"action": "click", "target": "text=Login"},
                ],
                "assertions": [
                    {"type": "url_matches", "expected": "/dashboard"},
                ],
            }
        ]
    })


def _make_mock_page(
    *,
    title: str = "Test Page",
    elements: list[dict] | None = None,
    links: list[str] | None = None,
) -> AsyncMock:
    """Build an AsyncMock that behaves like a Playwright page."""
    page = AsyncMock()
    page.goto = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.title = AsyncMock(return_value=title)
    page.screenshot = AsyncMock(return_value=b"fake-png-bytes")

    if elements is None:
        elements = [
            {"type": "button", "text": "Login", "selector": "#login-btn", "tag": "button"},
            {"type": "link", "text": "Sign up", "href": "/signup", "selector": None},
        ]
    if links is None:
        links = ["/about", "/signup"]

    # page.evaluate is called twice per page: once for elements, once for links
    page.evaluate = AsyncMock(side_effect=[elements, links])

    return page


@pytest.fixture()
def mock_page():
    return _make_mock_page()


# ---------------------------------------------------------------------------
# robust_json_parse tests
# ---------------------------------------------------------------------------


class TestRobustJsonParse:
    def test_parses_clean_json(self):
        assert _robust_json_parse('{"a": 1}') == {"a": 1}

    def test_strips_markdown_fence(self):
        raw = '```json\n{"x": 2}\n```'
        assert _robust_json_parse(raw) == {"x": 2}

    def test_handles_trailing_comma(self):
        raw = '{"items": [1, 2, 3,]}'
        assert _robust_json_parse(raw) == {"items": [1, 2, 3]}

    def test_returns_empty_dict_on_garbage(self):
        assert _robust_json_parse("not json at all") == {}


# ---------------------------------------------------------------------------
# AutoDiscoveryAgent tests
# ---------------------------------------------------------------------------


class TestAutoDiscoveryAgent:

    @patch("src.core.config.get_settings")
    def test_system_prompt(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()
        prompt = agent._get_system_prompt()
        assert "web-application analyst" in prompt

    @patch("src.core.config.get_settings")
    async def test_discover_returns_result(self, mock_settings):
        """Full discover() call with mocked Playwright and AI returns DiscoveryResult."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()

        # _generate_test_suggestions uses _plan_and_execute (multi-step),
        # falling back to _generate_test_suggestions_simple (single-shot).
        # The mock routes based on message content keywords.
        async def mock_complete(**kwargs):
            messages = kwargs.get("messages", [])
            content = messages[-1].get("content", "") if messages else ""

            # Vision analysis (has images kwarg)
            if kwargs.get("images"):
                return _vision_response()
            # Flow analysis
            if "user flows" in content.lower():
                return _flows_response()
            # Default: return test suggestions (works for planning
            # steps, synthesis, and single-shot fallback)
            return _tests_response()

        agent.ai.complete = mock_complete

        # Mock Playwright context manager chain
        mock_page = _make_mock_page(title="My App")
        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)

        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            result = await agent.discover("http://localhost:3000", max_pages=5)

        assert isinstance(result, DiscoveryResult)
        assert result.app_url == "http://localhost:3000"
        assert result.total_pages_crawled == 1
        assert len(result.pages) == 1
        assert result.pages[0].title == "My App"
        assert len(result.flows) == 1
        assert result.flows[0]["name"] == "User Login"
        assert len(result.test_suggestions) == 1
        assert result.test_suggestions[0]["name"] == "Login happy path"

    @patch("src.core.config.get_settings")
    async def test_discover_extracts_links(self, mock_settings):
        """Verify that links returned by JS evaluation end up in DiscoveredPage.links."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()

        expected_links = ["/pricing", "/docs", "/contact"]
        mock_page = _make_mock_page(links=expected_links)

        # Route AI calls based on content
        async def mock_complete(**kwargs):
            messages = kwargs.get("messages", [])
            content = messages[-1].get("content", "") if messages else ""
            system = kwargs.get("system", "")
            if kwargs.get("images"):
                return _vision_response()
            if "user flows" in content.lower():
                return json.dumps({"flows": []})
            if "decompose" in content.lower() or "task planner" in system.lower():
                return json.dumps({"steps": []})
            return json.dumps({"tests": []})

        agent.ai.complete = mock_complete

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)

        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            # max_depth=0 prevents following links, so only the start page is crawled
            result = await agent.discover(
                "http://localhost:3000", max_pages=5, max_depth=0
            )

        assert result.pages[0].links == expected_links

    @patch("src.core.config.get_settings")
    async def test_discover_respects_max_pages(self, mock_settings):
        """Crawl should stop once max_pages is reached."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()

        # Each crawled page triggers: elements eval, links eval, vision call
        # We set up pages that link to each other: / -> /a, /b, /c, /d
        # With max_pages=2 only two pages should be crawled.
        def make_evaluate_side_effects(links: list[str]):
            elements = [
                {"type": "link", "text": "Link", "href": lnk, "selector": None}
                for lnk in links
            ]
            return [elements, links]

        # The page's evaluate will be called multiple times across crawls.
        # Page 1 (/) returns links to /a, /b, /c, /d
        # Page 2 (/a) returns links to /x, /y — but we should stop before page 3
        page1_effects = make_evaluate_side_effects(["/a", "/b", "/c", "/d"])
        page2_effects = make_evaluate_side_effects(["/x", "/y"])

        mock_page = AsyncMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_timeout = AsyncMock()
        mock_page.title = AsyncMock(return_value="Page")
        mock_page.screenshot = AsyncMock(return_value=b"png")
        mock_page.evaluate = AsyncMock(side_effect=page1_effects + page2_effects)

        # Route AI calls based on content
        async def mock_complete(**kwargs):
            messages = kwargs.get("messages", [])
            content = messages[-1].get("content", "") if messages else ""
            system = kwargs.get("system", "")
            if kwargs.get("images"):
                return _vision_response()
            if "user flows" in content.lower():
                return json.dumps({"flows": []})
            if "decompose" in content.lower() or "task planner" in system.lower():
                return json.dumps({"steps": []})
            return json.dumps({"tests": []})

        agent.ai.complete = mock_complete

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)

        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            result = await agent.discover(
                "http://localhost:3000", max_pages=2, max_depth=3
            )

        assert result.total_pages_crawled == 2
        assert len(result.pages) == 2

    @patch("src.core.config.get_settings")
    async def test_execute_populates_state(self, mock_settings):
        """execute() stores the DiscoveryResult dict into state['discovery']."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()

        async def mock_complete(**kwargs):
            messages = kwargs.get("messages", [])
            content = messages[-1].get("content", "") if messages else ""
            system = kwargs.get("system", "")
            if kwargs.get("images"):
                return _vision_response()
            if "user flows" in content.lower():
                return _flows_response()
            if "decompose" in content.lower() or "task planner" in system.lower():
                return json.dumps({"steps": [{"step": 1, "description": "Generate tests"}]})
            if "synthesize" in content.lower():
                return _tests_response()
            return _tests_response()

        agent.ai.complete = mock_complete

        mock_page = _make_mock_page()
        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)

        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            state = {"app_url": "http://localhost:3000", "max_pages": 5}
            updated = await agent.execute(state)

        assert "discovery" in updated
        assert updated["discovery"]["app_url"] == "http://localhost:3000"
        assert isinstance(updated["discovery"]["pages"], list)

    @patch("src.core.config.get_settings")
    async def test_auth_detected_hidden_elements(self, mock_settings):
        """Signal 6: auth detected when most nav elements are hidden (client-side auth)."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()

        # Simulate Supabase Auth pattern: elements exist but are hidden
        hidden_elements = [
            {"type": "link", "text": "Dashboard", "href": "/dashboard", "selector": None, "visible": False},
            {"type": "link", "text": "Projects", "href": "/projects", "selector": None, "visible": False},
            {"type": "link", "text": "Tests", "href": "/tests", "selector": None, "visible": False},
            {"type": "link", "text": "Chat", "href": "/chat", "selector": None, "visible": False},
            {"type": "button", "text": "New Project", "selector": None, "tag": "button", "visible": False},
            {"type": "link", "text": "Settings", "href": "/settings", "selector": None, "visible": False},
            {"type": "button", "text": "Logo", "selector": None, "tag": "button", "visible": True},
        ]

        async def mock_complete(**kwargs):
            if kwargs.get("images"):
                return json.dumps({
                    "description": "Dashboard page", "page_type": "dashboard",
                    "key_actions": [], "possible_flows": [],
                    "element_purposes": {}, "test_priority": "medium",
                })
            content = (kwargs.get("messages", [{}])[-1]).get("content", "")
            if "user flows" in content.lower():
                return json.dumps({"flows": []})
            return json.dumps({"tests": []})

        agent.ai.complete = mock_complete

        # Need 2+ pages with mostly hidden elements for Signal 6
        # Page 1 (/) links to /dashboard, page 2 (/dashboard) has no new links
        page1_elements = list(hidden_elements)
        page2_elements = list(hidden_elements)

        # Track current URL so the mock page.url updates after goto()
        current_url = {"value": "https://app.example.com"}

        mock_page = AsyncMock()

        async def _mock_goto(url_arg, **kw):
            current_url["value"] = url_arg

        mock_page.goto = AsyncMock(side_effect=_mock_goto)
        mock_page.wait_for_timeout = AsyncMock()
        mock_page.title = AsyncMock(return_value="App - Dashboard")
        mock_page.screenshot = AsyncMock(return_value=b"png")
        # url property — changes after goto()
        type(mock_page).url = property(lambda self: current_url["value"])

        # evaluate is called twice per page (elements, links)
        # Page 1: hidden_elements + links to /dashboard
        # Page 2: hidden_elements + no new links
        mock_page.evaluate = AsyncMock(side_effect=[
            page1_elements, ["/dashboard"],  # page 1
            page2_elements, [],               # page 2
        ])

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)
        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()
        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)
        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            result = await agent.discover(
                "https://app.example.com", max_pages=5, max_depth=1
            )

        assert len(result.pages) >= 2, f"Expected 2+ pages, got {len(result.pages)}"
        assert result.auth_detected is True, (
            f"Expected auth_detected=True for hidden elements. "
            f"Pages: {len(result.pages)}, "
            f"Elements visible flags: {[{e.get('text'): e.get('visible') for e in p.elements} for p in result.pages]}"
        )

    @patch("src.core.config.get_settings")
    async def test_execute_builds_exploration_graph(self, mock_settings):
        """execute() should populate state['exploration_graph'] with nodes and edges."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()

        # Build two discovered pages that link to each other
        page_home = DiscoveredPage(
            url="https://example.com/",
            title="Home",
            elements=[
                {"type": "button", "text": "Sign Up", "selector": "#signup-btn"},
                {"type": "link", "text": "About", "selector": "#about-link"},
            ],
            forms=[],
            links=["https://example.com/about"],
        )
        page_about = DiscoveredPage(
            url="https://example.com/about",
            title="About Us",
            elements=[
                {"type": "link", "text": "Home", "selector": "#home-link"},
            ],
            forms=[],
            links=["https://example.com/"],
        )

        fake_result = DiscoveryResult(
            pages=[page_home, page_about],
            flows=[],
            test_suggestions=[],
            app_url="https://example.com",
            total_pages_crawled=2,
        )

        # Mock discover() to return our fake result
        agent.discover = AsyncMock(return_value=fake_result)

        state: dict[str, Any] = {
            "app_url": "https://example.com",
            "discovery": None,
            "exploration_graph": None,
        }
        updated = await agent.execute(state)

        # discovery should be set
        assert updated["discovery"] is not None

        # exploration_graph should be populated
        graph_dict = updated["exploration_graph"]
        assert graph_dict is not None
        assert graph_dict["app_url"] == "https://example.com"

        # Two pages => two nodes
        assert len(graph_dict["nodes"]) == 2

        # Verify node URLs
        node_urls = {n["url"] for n in graph_dict["nodes"]}
        assert "https://example.com/" in node_urls
        assert "https://example.com/about" in node_urls

        # Each page links to the other => at least 2 edges
        assert len(graph_dict["edges"]) >= 2

        # Verify edges are "navigate" actions
        for edge in graph_dict["edges"]:
            assert edge["action"]["type"] == "navigate"

        # Verify the graph can be deserialized
        from src.discovery.graph import ExplorationGraph
        restored = ExplorationGraph.from_dict(graph_dict)
        assert len(restored.nodes) == 2
        assert len(restored.edges) >= 2

    @patch("src.core.config.get_settings")
    async def test_execute_requires_app_url(self, mock_settings):
        """execute() sets an error when app_url is missing."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AutoDiscoveryAgent()
        state = await agent.execute({})

        assert "error" in state
        assert "app_url" in state["error"]
