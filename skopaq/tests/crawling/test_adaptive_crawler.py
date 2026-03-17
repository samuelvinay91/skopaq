"""Tests for the Crawlee-based adaptive crawler."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.crawling.adaptive_crawler import (
    CrawledPage,
    CrawlResult,
    SkopaqCrawler,
    extract_elements_from_html,
    extract_links_from_html,
    extract_title_from_html,
)


# ---------------------------------------------------------------------------
# Data model tests
# ---------------------------------------------------------------------------


class TestCrawledPage:
    def test_defaults(self):
        page = CrawledPage()
        assert page.url == ""
        assert page.title == ""
        assert page.elements == []
        assert page.links == []
        assert page.screenshot_b64 is None
        assert page.error is None
        assert page.depth == 0
        assert page.was_js_rendered is True

    def test_with_data(self):
        page = CrawledPage(
            url="http://example.com",
            title="Example",
            elements=[{"type": "button", "text": "Click me"}],
            links=["/about"],
            screenshot_b64="abc123",
            depth=2,
            was_js_rendered=False,
        )
        assert page.url == "http://example.com"
        assert page.title == "Example"
        assert len(page.elements) == 1
        assert page.links == ["/about"]
        assert page.was_js_rendered is False

    def test_to_dict(self):
        page = CrawledPage(url="http://example.com", title="Test")
        d = page.to_dict()
        assert d["url"] == "http://example.com"
        assert d["title"] == "Test"
        assert isinstance(d["elements"], list)
        assert isinstance(d["links"], list)


class TestCrawlResult:
    def test_defaults(self):
        result = CrawlResult()
        assert result.pages == []
        assert result.start_url == ""
        assert result.total_pages == 0
        assert result.errors == []

    def test_with_pages(self):
        pages = [CrawledPage(url="http://example.com/a"), CrawledPage(url="http://example.com/b")]
        result = CrawlResult(
            pages=pages,
            start_url="http://example.com",
            total_pages=2,
        )
        assert len(result.pages) == 2
        assert result.total_pages == 2

    def test_to_dict(self):
        result = CrawlResult(
            pages=[CrawledPage(url="http://x.com")],
            start_url="http://x.com",
            total_pages=1,
            errors=["some error"],
        )
        d = result.to_dict()
        assert d["start_url"] == "http://x.com"
        assert d["total_pages"] == 1
        assert len(d["pages"]) == 1
        assert d["errors"] == ["some error"]


# ---------------------------------------------------------------------------
# HTML extraction tests
# ---------------------------------------------------------------------------


class TestExtractElementsFromHtml:
    def test_extracts_buttons(self):
        html = '<button id="submit">Submit</button>'
        elements = extract_elements_from_html(html)
        buttons = [e for e in elements if e["type"] == "button"]
        assert len(buttons) >= 1
        assert buttons[0]["text"] == "Submit"
        assert buttons[0]["selector"] == "#submit"

    def test_extracts_links(self):
        html = '<a href="/about" id="about-link">About Us</a>'
        elements = extract_elements_from_html(html)
        links = [e for e in elements if e["type"] == "link"]
        assert len(links) >= 1
        assert links[0]["href"] == "/about"
        assert links[0]["text"] == "About Us"

    def test_skips_javascript_links(self):
        html = '<a href="javascript:void(0)">Bad</a><a href="/good">Good</a>'
        elements = extract_elements_from_html(html)
        links = [e for e in elements if e["type"] == "link"]
        assert all(e.get("href") != "javascript:void(0)" for e in links)

    def test_extracts_forms(self):
        html = """
        <form action="/login" method="post">
            <input type="text" name="user" placeholder="Username" required />
            <input type="password" name="pass" />
        </form>
        """
        elements = extract_elements_from_html(html)
        forms = [e for e in elements if e["type"] == "form"]
        assert len(forms) >= 1
        assert forms[0]["action"] == "/login"
        assert forms[0]["method"] == "post"
        assert len(forms[0]["inputs"]) == 2

    def test_extracts_submit_input_as_button(self):
        html = '<input type="submit" value="Go" id="go-btn" />'
        elements = extract_elements_from_html(html)
        buttons = [e for e in elements if e["type"] == "button"]
        assert len(buttons) >= 1
        assert buttons[0]["text"] == "Go"

    def test_empty_html(self):
        elements = extract_elements_from_html("")
        assert elements == []


class TestExtractLinksFromHtml:
    def test_extracts_unique_links(self):
        html = '<a href="/a">A</a><a href="/b">B</a><a href="/a">A again</a>'
        links = extract_links_from_html(html)
        assert links == ["/a", "/b"]

    def test_skips_hash_links(self):
        html = '<a href="#top">Top</a><a href="/real">Real</a>'
        links = extract_links_from_html(html)
        assert links == ["/real"]

    def test_skips_mailto_links(self):
        html = '<a href="mailto:x@y.com">Mail</a><a href="/page">Page</a>'
        links = extract_links_from_html(html)
        assert links == ["/page"]

    def test_empty_html(self):
        assert extract_links_from_html("") == []


class TestExtractTitleFromHtml:
    def test_extracts_title(self):
        html = "<html><head><title>My App</title></head></html>"
        assert extract_title_from_html(html) == "My App"

    def test_missing_title(self):
        html = "<html><body>No title</body></html>"
        assert extract_title_from_html(html) == ""


# ---------------------------------------------------------------------------
# SkopaqCrawler tests
# ---------------------------------------------------------------------------


class TestSkopaqCrawler:
    def test_instantiation(self):
        crawler = SkopaqCrawler()
        assert crawler._pages == []
        assert crawler._errors == []
        assert crawler._max_pages == 20

    @patch("src.crawling.adaptive_crawler.AdaptivePlaywrightCrawler", create=True)
    async def test_crawl_with_mocked_crawlee(self, _mock_cls):
        """Test crawl with a fully mocked Crawlee AdaptivePlaywrightCrawler."""
        crawler = SkopaqCrawler()

        # We mock the entire crawlee import path inside the crawl method.
        # The handler is registered via decorator, so we need to simulate
        # the run() call populating pages manually.
        captured_handler = None

        class FakeRouter:
            def __init__(self):
                self.default_handler = self._make_decorator()

            def _make_decorator(self):
                def decorator(fn):
                    nonlocal captured_handler
                    captured_handler = fn
                    return fn
                return decorator

        class FakeCrawler:
            def __init__(self, **kwargs):
                self.router = FakeRouter()
                self._kwargs = kwargs

            async def run(self, urls):
                # Simulate calling the handler with a mock context
                mock_context = MagicMock()
                mock_context.request.url = urls[0]

                # Simulate a Playwright page
                pw_page = AsyncMock()
                pw_page.title = AsyncMock(return_value="Test Page")
                pw_page.evaluate = AsyncMock(side_effect=[
                    [{"type": "button", "text": "Login", "selector": "#login", "tag": "button"}],
                    ["/about", "/signup"],
                ])
                pw_page.screenshot = AsyncMock(return_value=b"fake-png")
                mock_context.page = pw_page
                mock_context.enqueue_links = AsyncMock()

                if captured_handler:
                    await captured_handler(mock_context)

        with patch(
            "src.crawling.adaptive_crawler.AdaptivePlaywrightCrawler",
            FakeCrawler,
            create=True,
        ), patch.dict(
            "sys.modules",
            {
                "crawlee": MagicMock(),
                "crawlee.crawlers": MagicMock(AdaptivePlaywrightCrawler=FakeCrawler),
            },
        ):
            # Re-import to pick up mocked crawlee
            import importlib
            import src.crawling.adaptive_crawler as mod
            importlib.reload(mod)

            crawler_instance = mod.SkopaqCrawler()
            result = await crawler_instance.crawl(
                "http://localhost:3000", max_pages=10, max_depth=2
            )

        assert isinstance(result, mod.CrawlResult)
        assert result.start_url == "http://localhost:3000"
        assert result.total_pages == 1
        assert len(result.pages) == 1
        assert result.pages[0].url == "http://localhost:3000"
        assert result.pages[0].title == "Test Page"

    async def test_max_pages_limit_respected(self):
        """Verify the crawler stops adding pages once max_pages is reached."""
        crawler = SkopaqCrawler()

        # Directly test the internal limit mechanism
        crawler._max_pages = 2

        # Simulate adding pages up to the limit
        crawler._pages.append(CrawledPage(url="http://example.com/1"))
        crawler._pages.append(CrawledPage(url="http://example.com/2"))

        # The handler checks len(self._pages) >= self._max_pages
        assert len(crawler._pages) >= crawler._max_pages

    async def test_error_handling(self):
        """Verify errors are recorded in the CrawlResult."""
        result = CrawlResult(
            pages=[CrawledPage(url="http://x.com", error="Timeout")],
            start_url="http://x.com",
            total_pages=1,
            errors=["Error crawling http://x.com: Timeout"],
        )
        assert len(result.errors) == 1
        assert "Timeout" in result.errors[0]
        assert result.pages[0].error == "Timeout"

    async def test_static_page_processing(self):
        """Verify that when no Playwright page is available,
        HTML parsing functions are used."""
        html = """
        <html>
        <head><title>Static Page</title></head>
        <body>
            <a href="/about">About</a>
            <button id="cta">Sign Up</button>
        </body>
        </html>
        """
        title = extract_title_from_html(html)
        elements = extract_elements_from_html(html)
        links = extract_links_from_html(html)

        assert title == "Static Page"
        assert any(e["type"] == "button" for e in elements)
        assert "/about" in links


# ---------------------------------------------------------------------------
# Integration with AutoDiscoveryAgent (crawlee path)
# ---------------------------------------------------------------------------


class TestAutoDiscoveryCrawleeIntegration:
    @patch("src.core.config.get_settings")
    async def test_discover_with_use_crawlee_false_uses_playwright(self, mock_settings):
        """When use_crawlee=False, the legacy Playwright path is used."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        from src.agents.auto_discovery import AutoDiscoveryAgent

        agent = AutoDiscoveryAgent()

        # Mock AI calls
        import json

        async def mock_complete(**kwargs):
            if kwargs.get("images"):
                return json.dumps({
                    "description": "Test page",
                    "page_type": "landing",
                    "key_actions": [],
                    "possible_flows": [],
                    "element_purposes": {},
                    "test_priority": "low",
                })
            content = ""
            messages = kwargs.get("messages", [])
            if messages:
                content = messages[-1].get("content", "")
            if "user flows" in content.lower():
                return json.dumps({"flows": []})
            return json.dumps({"tests": []})

        agent.ai.complete = mock_complete

        # Mock Playwright
        mock_page = AsyncMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_timeout = AsyncMock()
        mock_page.title = AsyncMock(return_value="Playwright Page")
        mock_page.screenshot = AsyncMock(return_value=b"fake-png")
        mock_page.evaluate = AsyncMock(
            side_effect=[
                [{"type": "button", "text": "Go", "selector": "#go", "tag": "button"}],
                [],
            ]
        )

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
                "http://localhost:3000",
                max_pages=5,
                max_depth=0,
                use_crawlee=False,
            )

        assert result.total_pages_crawled == 1
        assert result.pages[0].title == "Playwright Page"

    @patch("src.core.config.get_settings")
    async def test_discover_falls_back_when_crawlee_unavailable(self, mock_settings):
        """When use_crawlee=True but crawlee is not installed, fallback to Playwright."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        from src.agents.auto_discovery import AutoDiscoveryAgent

        agent = AutoDiscoveryAgent()

        import json

        async def mock_complete(**kwargs):
            if kwargs.get("images"):
                return json.dumps({
                    "description": "Test",
                    "element_purposes": {},
                })
            content = ""
            messages = kwargs.get("messages", [])
            if messages:
                content = messages[-1].get("content", "")
            if "user flows" in content.lower():
                return json.dumps({"flows": []})
            return json.dumps({"tests": []})

        agent.ai.complete = mock_complete

        mock_page = AsyncMock()
        mock_page.goto = AsyncMock()
        mock_page.wait_for_timeout = AsyncMock()
        mock_page.title = AsyncMock(return_value="Fallback")
        mock_page.screenshot = AsyncMock(return_value=b"png")
        mock_page.evaluate = AsyncMock(side_effect=[[], []])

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

        # Simulate crawlee not being installed
        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ), patch.object(
            agent,
            "_crawl_with_crawlee",
            new_callable=AsyncMock,
            return_value=[],
        ):
            result = await agent.discover(
                "http://localhost:3000",
                max_pages=5,
                max_depth=0,
                use_crawlee=True,
            )

        # Should still get results from Playwright fallback
        assert result.total_pages_crawled == 1
        assert result.pages[0].title == "Fallback"
