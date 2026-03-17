"""Autonomous app discovery and test generation.

Crawls a web application, extracts interactive elements, uses Claude Vision
to understand pages, identifies user flows, and generates test suggestions.
"""

from __future__ import annotations

import base64
import json
import re
from urllib.parse import urljoin, urlparse
from uuid import uuid4

import structlog
from playwright.async_api import async_playwright

from src.agents.base import BaseAgent
from src.storage.models import DiscoveredPage, DiscoveryResult

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# JS snippets executed inside the browser
# ---------------------------------------------------------------------------

_JS_EXTRACT_ELEMENTS = """
() => {
    const elements = [];

    // Buttons
    document.querySelectorAll('button, [role="button"], input[type="submit"]').forEach(el => {
        elements.push({
            type: 'button',
            text: el.textContent?.trim() || el.value || '',
            selector: el.id ? `#${el.id}` : null,
            tag: el.tagName.toLowerCase()
        });
    });

    // Links
    document.querySelectorAll('a[href]').forEach(el => {
        const href = el.getAttribute('href');
        if (href && !href.startsWith('#') && !href.startsWith('javascript:')) {
            elements.push({
                type: 'link',
                text: el.textContent?.trim() || '',
                href: href,
                selector: el.id ? `#${el.id}` : null
            });
        }
    });

    // Forms
    document.querySelectorAll('form').forEach(form => {
        const inputs = [];
        form.querySelectorAll('input, textarea, select').forEach(input => {
            inputs.push({
                type: input.type || input.tagName.toLowerCase(),
                name: input.name || input.id,
                placeholder: input.placeholder || '',
                required: input.required
            });
        });
        elements.push({
            type: 'form',
            action: form.action,
            method: form.method,
            inputs: inputs
        });
    });

    // Standalone inputs (outside forms)
    document.querySelectorAll(
        'input:not(form input), textarea:not(form textarea)'
    ).forEach(el => {
        elements.push({
            type: 'input',
            inputType: el.type,
            placeholder: el.placeholder || '',
            name: el.name || el.id,
            selector: el.id ? `#${el.id}` : `[name="${el.name}"]`
        });
    });

    return elements;
}
"""

_JS_EXTRACT_LINKS = """
() => {
    const links = [];
    document.querySelectorAll('a[href]').forEach(el => {
        const href = el.getAttribute('href');
        if (href
            && !href.startsWith('#')
            && !href.startsWith('javascript:')
            && !href.startsWith('mailto:')) {
            links.push(href);
        }
    });
    return [...new Set(links)];
}
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _robust_json_parse(content: str) -> dict:
    """Best-effort JSON extraction from LLM output.

    Handles markdown code fences, trailing commas, comments, and truncated
    output (common when max_tokens is reached).
    """
    # Strip markdown code fences
    if "```json" in content:
        content = content.split("```json")[1].split("```")[0]
    elif "```" in content:
        content = content.split("```")[1].split("```")[0]
    content = content.strip()

    # Fast path
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass

    # Remove trailing commas and JS comments
    content = re.sub(r",\s*([}\]])", r"\1", content)
    content = re.sub(r"//.*?$", "", content, flags=re.MULTILINE)
    content = re.sub(r"/\*.*?\*/", "", content, flags=re.DOTALL)

    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass

    # Extract first top-level JSON object
    start = content.find("{")
    end = content.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(content[start : end + 1])
        except json.JSONDecodeError:
            pass

    logger.warning("json_parse_failed", preview=content[:200])
    return {}


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class AutoDiscoveryAgent(BaseAgent):
    """Discovers app structure by crawling pages and analysing with AI.

    Usage::

        agent = AutoDiscoveryAgent()
        result = await agent.discover("http://localhost:3000")
        for page in result.pages:
            print(page.url, page.title)
    """

    def _get_system_prompt(self) -> str:
        return (
            "You are an expert web-application analyst.  Given a screenshot "
            "and element list you identify what the page does, its interactive "
            "elements, and the user flows it supports.  Always reply in JSON."
        )

    # ------------------------------------------------------------------
    # BaseAgent interface
    # ------------------------------------------------------------------

    async def execute(self, state: dict) -> dict:
        """Run discovery and store the result in *state['discovery']*."""
        app_url: str = state.get("app_url", "")
        max_pages: int = state.get("max_pages", 20)

        if not app_url:
            state["error"] = "app_url is required for discovery"
            return state

        result = await self.discover(app_url, max_pages=max_pages)
        state["discovery"] = result.to_dict()
        return state

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def discover(
        self,
        url: str,
        *,
        max_pages: int = 20,
        max_depth: int = 3,
    ) -> DiscoveryResult:
        """Crawl *url*, analyse pages with vision, and return a :class:`DiscoveryResult`.

        Parameters
        ----------
        url:
            Starting URL (e.g. ``http://localhost:3000``).
        max_pages:
            Stop after visiting this many pages.
        max_depth:
            Maximum link-follow depth from the start page.
        """
        self.logger.info("discovery_start", url=url, max_pages=max_pages)

        base_domain = urlparse(url).netloc
        visited: set[str] = set()
        pages: list[DiscoveredPage] = []

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context(viewport={"width": 1920, "height": 1080})
            page = await context.new_page()

            await self._crawl(
                page,
                url,
                depth=0,
                max_depth=max_depth,
                max_pages=max_pages,
                base_domain=base_domain,
                visited=visited,
                pages=pages,
            )

            await browser.close()

        # Analyse flows
        flows = await self._analyse_flows(pages)

        # Generate test suggestions
        test_suggestions = await self._generate_test_suggestions(url, pages, flows)

        result = DiscoveryResult(
            pages=pages,
            flows=flows,
            test_suggestions=test_suggestions,
            app_url=url,
            total_pages_crawled=len(pages),
        )

        self.logger.info(
            "discovery_complete",
            pages=len(pages),
            flows=len(flows),
            tests=len(test_suggestions),
        )
        return result

    # ------------------------------------------------------------------
    # Crawling
    # ------------------------------------------------------------------

    async def _crawl(
        self,
        page,
        url: str,
        *,
        depth: int,
        max_depth: int,
        max_pages: int,
        base_domain: str,
        visited: set[str],
        pages: list[DiscoveredPage],
    ) -> None:
        """BFS crawl of a single page, recursing into discovered links."""
        if url in visited or depth > max_depth or len(pages) >= max_pages:
            return

        # Stay within the original domain
        if urlparse(url).netloc != base_domain:
            return

        visited.add(url)
        self.logger.debug("crawl_page", url=url, depth=depth)

        try:
            await page.goto(url, wait_until="networkidle", timeout=30_000)
            await page.wait_for_timeout(1000)

            title = await page.title()

            # Screenshot for vision analysis
            screenshot_bytes: bytes = await page.screenshot()
            screenshot_b64 = base64.b64encode(screenshot_bytes).decode()

            # Extract interactive elements via JS
            elements_data: list[dict] = await page.evaluate(_JS_EXTRACT_ELEMENTS)

            # Extract links for further crawling
            raw_links: list[str] = await page.evaluate(_JS_EXTRACT_LINKS)

            # Ask Claude Vision to understand the page
            page_analysis = await self._analyse_page(
                screenshot_b64, title, url, elements_data
            )

            # Build element dicts for the DiscoveredPage model
            elements = []
            for el in elements_data:
                if el.get("type") in ("button", "link", "input"):
                    elements.append({
                        "type": el["type"],
                        "text": el.get("text", el.get("placeholder", "")),
                        "selector": el.get("selector", ""),
                        "action": "click" if el["type"] in ("button", "link") else "fill",
                        "purpose": page_analysis.get("element_purposes", {}).get(
                            el.get("text", ""), ""
                        ),
                    })

            forms = [el for el in elements_data if el.get("type") == "form"]

            discovered = DiscoveredPage(
                url=url,
                title=title,
                elements=elements,
                forms=forms,
                links=raw_links,
            )
            pages.append(discovered)

            # Recurse into discovered links (cap per page to avoid explosion)
            for link in raw_links[:10]:
                full_url = urljoin(url, link)
                await self._crawl(
                    page,
                    full_url,
                    depth=depth + 1,
                    max_depth=max_depth,
                    max_pages=max_pages,
                    base_domain=base_domain,
                    visited=visited,
                    pages=pages,
                )

        except Exception as exc:
            self.logger.warning("crawl_failed", url=url, error=str(exc))

    # ------------------------------------------------------------------
    # AI analysis helpers
    # ------------------------------------------------------------------

    async def _analyse_page(
        self,
        screenshot_b64: str,
        title: str,
        url: str,
        elements: list[dict],
    ) -> dict:
        """Use Claude Vision to understand a single page."""
        prompt = (
            f"Analyze this web page screenshot.\n\n"
            f"URL: {url}\nTitle: {title}\n"
            f"Elements found: {len(elements)} (buttons, links, forms, inputs)\n\n"
            "Respond with JSON:\n"
            "{\n"
            '  "description": "What is this page for?",\n'
            '  "page_type": "login|signup|dashboard|settings|list|detail|form|landing|other",\n'
            '  "key_actions": ["main actions user can take"],\n'
            '  "possible_flows": ["user journeys that could start/continue here"],\n'
            '  "element_purposes": {"element text": "what it does"},\n'
            '  "test_priority": "critical|high|medium|low"\n'
            "}"
        )

        try:
            screenshot_raw = base64.b64decode(screenshot_b64)
            raw = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                images=[screenshot_raw],
                max_tokens=2048,
            )
            return _robust_json_parse(raw)
        except Exception as exc:
            self.logger.warning("vision_analysis_failed", error=str(exc))
            return {"description": title, "possible_flows": []}

    async def _analyse_flows(self, pages: list[DiscoveredPage]) -> list[dict]:
        """Identify user flows spanning multiple pages."""
        if not pages:
            return []

        pages_summary = [
            {
                "url": p.url,
                "title": p.title,
                "forms": len(p.forms),
                "links": len(p.links),
            }
            for p in pages
        ]

        prompt = (
            "Analyze these discovered pages and identify complete user flows.\n\n"
            f"DISCOVERED PAGES:\n{json.dumps(pages_summary, indent=2)}\n\n"
            "Respond with JSON:\n"
            "{\n"
            '  "flows": [\n'
            "    {\n"
            '      "name": "User Login Flow",\n'
            '      "description": "User logs into the application",\n'
            '      "category": "authentication|checkout|profile|navigation",\n'
            '      "priority": "critical|high|medium|low",\n'
            '      "start_url": "/login",\n'
            '      "steps": [\n'
            '        {"page": "/login", "action": "fill email and password"},\n'
            '        {"page": "/login", "action": "click login button"},\n'
            '        {"page": "/dashboard", "action": "verify logged in"}\n'
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}"
        )

        try:
            raw = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=4096,
            )
            data = _robust_json_parse(raw)
            flows = []
            for f in data.get("flows", []):
                flows.append({
                    "id": f.get("id", str(uuid4())),
                    "name": f.get("name", ""),
                    "description": f.get("description", ""),
                    "start_url": f.get("start_url", "/"),
                    "steps": f.get("steps", []),
                    "priority": f.get("priority", "medium"),
                    "category": f.get("category", "user_journey"),
                })
            return flows
        except Exception as exc:
            self.logger.error("flow_analysis_failed", error=str(exc))
            return []

    async def _generate_test_suggestions(
        self,
        app_url: str,
        pages: list[DiscoveredPage],
        flows: list[dict],
    ) -> list[dict]:
        """Generate executable test suggestions from flows and pages."""
        if not pages and not flows:
            return []

        context_parts: list[str] = []
        if flows:
            context_parts.append(f"DISCOVERED FLOWS:\n{json.dumps(flows, indent=2)}")
        if pages:
            summary = [
                {"url": p.url, "title": p.title, "forms": len(p.forms), "links": len(p.links)}
                for p in pages
            ]
            context_parts.append(f"DISCOVERED PAGES:\n{json.dumps(summary, indent=2)}")

        prompt = (
            "Generate executable test specifications for this web application.\n\n"
            + "\n".join(context_parts)
            + f"\n\nAPP URL: {app_url}\n\n"
            "Respond with JSON:\n"
            "{\n"
            '  "tests": [\n'
            "    {\n"
            '      "name": "Test name",\n'
            '      "description": "What this tests",\n'
            '      "priority": "critical|high|medium|low",\n'
            '      "steps": [\n'
            '        {"action": "goto", "target": "/login"},\n'
            '        {"action": "fill", "target": "#email", "value": "test@example.com"},\n'
            '        {"action": "click", "target": "text=Login"}\n'
            "      ],\n"
            '      "assertions": [\n'
            '        {"type": "url_matches", "expected": "/dashboard"},\n'
            '        {"type": "element_visible", "target": "text=Welcome"}\n'
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}"
        )

        try:
            raw = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                max_tokens=4096,
            )
            data = _robust_json_parse(raw)
            return data.get("tests", [])
        except Exception as exc:
            self.logger.error("test_generation_failed", error=str(exc))
            return []
