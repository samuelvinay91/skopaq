"""Autonomous app discovery and test generation.

Crawls a web application, extracts interactive elements, uses Claude Vision
to understand pages, identifies user flows, and generates test suggestions.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
from urllib.parse import urljoin, urlparse
from uuid import uuid4

import structlog
from playwright.async_api import async_playwright

from src.agents.base import BaseAgent
from src.core.prompt_guard import sanitize
from src.storage.models import DiscoveredPage, DiscoveryResult

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# JS snippets executed inside the browser
# ---------------------------------------------------------------------------

_JS_EXTRACT_ELEMENTS = """
() => {
    const elements = [];

    function isVisible(el) {
        if (!el) return false;
        const style = window.getComputedStyle(el);
        if (style.display === 'none' || style.visibility === 'hidden') return false;
        if (parseFloat(style.opacity) < 0.1) return false;
        const rect = el.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
    }

    // Buttons
    document.querySelectorAll('button, [role="button"], input[type="submit"]').forEach(el => {
        elements.push({
            type: 'button',
            text: el.textContent?.trim() || el.value || '',
            selector: el.id ? `#${el.id}` : null,
            tag: el.tagName.toLowerCase(),
            visible: isVisible(el)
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
                selector: el.id ? `#${el.id}` : null,
                visible: isVisible(el)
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
            inputs: inputs,
            visible: isVisible(form)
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
            selector: el.id ? `#${el.id}` : `[name="${el.name}"]`,
            visible: isVisible(el)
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
        use_crawlee: bool = state.get("use_crawlee", True)

        if not app_url:
            state["error"] = "app_url is required for discovery"
            return state

        result = await self.discover(app_url, max_pages=max_pages, use_crawlee=use_crawlee)
        state["discovery"] = result.to_dict()

        # Build ExplorationGraph from discovery results
        try:
            from src.discovery.graph import ExplorationGraph
            from src.discovery.models import PageNode, Element, Transition, Action
            from src.discovery.dom_utils import compute_dom_hash

            graph = ExplorationGraph(app_url=result.app_url)

            # Add nodes from discovered pages
            for page in result.pages:
                elements = [
                    Element(
                        selector=el.get("selector", ""),
                        element_type=el.get("type", "unknown"),
                        label=el.get("text", el.get("label", "")),
                    )
                    for el in page.elements
                ]
                # Use a hash of the URL as a placeholder dom_hash (we don't
                # have raw HTML at this point).
                node = PageNode(
                    url=page.url,
                    title=page.title,
                    dom_hash=compute_dom_hash(page.url),
                    elements=elements,
                )
                graph.add_node(node)

            # Add navigation edges from links
            url_to_node: dict[str, PageNode] = {n.url: n for n in graph.nodes}
            for page in result.pages:
                src_node = url_to_node.get(page.url)
                if not src_node:
                    continue
                for link in page.links:
                    tgt_node = url_to_node.get(link)
                    if tgt_node and tgt_node.id != src_node.id:
                        graph.add_edge(Transition(
                            source_node_id=src_node.id,
                            target_node_id=tgt_node.id,
                            action=Action(
                                type="navigate",
                                element_selector=f'a[href="{link}"]',
                                element_label=tgt_node.title,
                            ),
                        ))

            state["exploration_graph"] = graph.to_dict()
        except Exception as exc:
            self.logger.warning("exploration_graph_build_failed", error=str(exc))

        return state

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    _AUTH_KEYWORDS = frozenset({
        "login", "signin", "sign-in", "sign_in", "log-in", "log_in",
        "auth", "authenticate", "sso", "oauth", "signup", "sign-up",
    })

    def _looks_like_login(self, url: str, title: str, elements: list[dict]) -> bool:
        """Heuristic: does this page look like a login/auth gate?"""
        url_lower = url.lower()
        title_lower = title.lower()

        # URL or title contains auth keywords
        if any(kw in url_lower for kw in self._AUTH_KEYWORDS):
            return True
        if any(kw in title_lower for kw in self._AUTH_KEYWORDS):
            return True

        # Page has a password field
        for el in elements:
            if el.get("type") == "form":
                for inp in el.get("inputs", []):
                    if inp.get("type") == "password":
                        return True
            if el.get("type") == "input" and el.get("inputType") == "password":
                return True

        return False

    async def discover(
        self,
        url: str,
        *,
        max_pages: int = 20,
        max_depth: int = 3,
        use_crawlee: bool = True,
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
        use_crawlee:
            If ``True`` (default), use Crawlee's AdaptivePlaywrightCrawler
            for faster crawling (3-5x speedup). Falls back to the legacy
            Playwright BFS crawler if Crawlee is not installed or if
            explicitly set to ``False``.
        """
        self.logger.info("discovery_start", url=url, max_pages=max_pages, use_crawlee=use_crawlee)

        pages: list[DiscoveredPage] = []

        if use_crawlee:
            pages = await self._crawl_with_crawlee(url, max_pages=max_pages, max_depth=max_depth)

        # Fallback to legacy Playwright crawler
        if not pages:
            if use_crawlee:
                self.logger.info("crawlee_fallback", reason="crawlee unavailable or returned no pages")
            pages = await self._crawl_with_playwright(url, max_pages=max_pages, max_depth=max_depth)

        # AI vision analysis — all pages in parallel (bounded by semaphore)
        vision_sem = asyncio.Semaphore(6)

        async def _analyse_one_page(page_info: DiscoveredPage) -> None:
            if not hasattr(page_info, "_screenshot_b64"):
                return
            screenshot_b64 = page_info._screenshot_b64  # type: ignore[attr-defined]
            if not screenshot_b64:
                return
            async with vision_sem:
                page_analysis = await self._analyse_page(
                    screenshot_b64,
                    page_info.title,
                    page_info.url,
                    page_info.elements,
                )
            enriched_elements = []
            for el in page_info.elements:
                if el.get("type") in ("button", "link", "input"):
                    enriched_elements.append({
                        "type": el["type"],
                        "text": el.get("text", el.get("placeholder", "")),
                        "selector": el.get("selector", ""),
                        "action": "click" if el["type"] in ("button", "link") else "fill",
                        "visible": el.get("visible", True),
                        "purpose": page_analysis.get("element_purposes", {}).get(
                            el.get("text", ""), ""
                        ),
                    })
            if enriched_elements:
                page_info.elements = enriched_elements

        await asyncio.gather(*[_analyse_one_page(p) for p in pages])

        # Flows + test suggestions are independent — run in parallel
        flows_task = asyncio.create_task(self._analyse_flows(pages))
        tests_task = asyncio.create_task(
            self._generate_test_suggestions_simple(url, pages, [])
        )
        flows = await flows_task
        test_suggestions = await tests_task

        # --- Auth detection (multi-signal) ---
        auth_detected = False
        login_url = ""

        # Signal 1: Traditional login form (password fields, auth keywords in URL)
        for p in pages:
            if self._looks_like_login(p.url, p.title, p.elements + p.forms):
                auth_detected = True
                login_url = p.url
                self.logger.info("auth_detected", signal="login_form", login_url=p.url)
                break

        # Signal 2: AI vision classified a page as login/signup/auth
        if not auth_detected:
            for p in pages:
                page_type = getattr(p, "_page_type", "other")
                if page_type in ("login", "signup", "auth"):
                    auth_detected = True
                    login_url = p.url
                    self.logger.info("auth_detected", signal="vision_classification", page_type=page_type, url=p.url)
                    break

        # Signal 3: Landing page redirected to a login path
        if not auth_detected and pages:
            landing = pages[0]
            final_url = getattr(landing, "_final_url", None)
            if not isinstance(final_url, str):
                final_url = landing.url
            final_path = urlparse(final_url).path.lower()
            if any(kw in final_path for kw in self._AUTH_KEYWORDS):
                auth_detected = True
                login_url = final_url
                self.logger.info("auth_detected", signal="redirect", original=url, final=final_url)

        # Signal 4: Cross-domain redirect (OAuth/SSO - e.g., Supabase, Auth0)
        if not auth_detected and pages:
            landing = pages[0]
            final_url = getattr(landing, "_final_url", None)
            if not isinstance(final_url, str):
                final_url = landing.url
            original_domain = urlparse(url).netloc
            final_domain = urlparse(final_url).netloc
            if final_domain and final_domain != original_domain:
                auth_detected = True
                login_url = final_url
                self.logger.info("auth_detected", signal="cross_domain_redirect", original=url, final=final_url)

        # Signal 5: All pages share the same minimal structure (auth wall)
        # If >=3 pages have <=2 interactive elements, likely behind auth
        if not auth_detected and len(pages) >= 3:
            sparse_pages = sum(1 for p in pages if len(p.elements) <= 2)
            if sparse_pages >= len(pages) * 0.7:
                auth_detected = True
                login_url = url
                self.logger.info(
                    "auth_detected",
                    signal="sparse_pages",
                    sparse=sparse_pages,
                    total=len(pages),
                )

        # Signal 6: Client-side auth — elements exist in DOM but most are hidden
        # (SPAs with Supabase Auth, Firebase Auth, Auth0, etc. render the full
        # layout but hide navigation/content behind a JS auth check)
        if not auth_detected and len(pages) >= 2:
            total_nav_elements = 0
            hidden_nav_elements = 0
            for p in pages:
                for el in p.elements:
                    if el.get("type") in ("link", "button"):
                        total_nav_elements += 1
                        if not el.get("visible", True):
                            hidden_nav_elements += 1
            if total_nav_elements >= 5 and hidden_nav_elements >= total_nav_elements * 0.6:
                auth_detected = True
                login_url = url
                self.logger.info(
                    "auth_detected",
                    signal="hidden_elements",
                    hidden=hidden_nav_elements,
                    total=total_nav_elements,
                )

        result = DiscoveryResult(
            pages=pages,
            flows=flows,
            test_suggestions=test_suggestions,
            app_url=url,
            total_pages_crawled=len(pages),
            auth_detected=auth_detected,
            login_url=login_url,
        )

        self.logger.info(
            "discovery_complete",
            pages=len(pages),
            flows=len(flows),
            tests=len(test_suggestions),
        )
        return result

    # ------------------------------------------------------------------
    # Crawlee-based crawling
    # ------------------------------------------------------------------

    async def _crawl_with_crawlee(
        self,
        url: str,
        *,
        max_pages: int = 20,
        max_depth: int = 3,
    ) -> list[DiscoveredPage]:
        """Crawl using Crawlee's AdaptivePlaywrightCrawler.

        Returns an empty list if Crawlee is not installed.
        """
        try:
            from src.crawling import SkopaqCrawler
        except (ImportError, ModuleNotFoundError):
            self.logger.debug("crawlee_not_available")
            return []

        try:
            crawler = SkopaqCrawler()
            crawl_result = await crawler.crawl(
                url, max_pages=max_pages, max_depth=max_depth
            )
        except Exception as exc:
            self.logger.warning("crawlee_crawl_failed", error=str(exc))
            return []

        pages: list[DiscoveredPage] = []
        for crawled in crawl_result.pages:
            elements_data = crawled.elements or []

            # Build element dicts matching DiscoveredPage schema
            elements = []
            for el in elements_data:
                if el.get("type") in ("button", "link", "input"):
                    elements.append({
                        "type": el["type"],
                        "text": el.get("text", el.get("placeholder", "")),
                        "selector": el.get("selector", ""),
                        "action": "click" if el["type"] in ("button", "link") else "fill",
                    })

            forms = [el for el in elements_data if el.get("type") == "form"]

            discovered = DiscoveredPage(
                url=crawled.url,
                title=crawled.title,
                elements=elements,
                forms=forms,
                links=crawled.links,
            )

            # Stash screenshot for AI analysis (temporary attr)
            discovered._screenshot_b64 = crawled.screenshot_b64  # type: ignore[attr-defined]
            pages.append(discovered)

        return pages

    # ------------------------------------------------------------------
    # Legacy Playwright-based crawling
    # ------------------------------------------------------------------

    async def _crawl_with_playwright(
        self,
        url: str,
        *,
        max_pages: int = 20,
        max_depth: int = 3,
    ) -> list[DiscoveredPage]:
        """Crawl using the legacy Playwright BFS approach."""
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

        return pages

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
            await page.goto(url, wait_until="domcontentloaded", timeout=15_000)
            await page.wait_for_timeout(300)  # brief settle for late-loading elements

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
                        "visible": el.get("visible", True),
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
            # Stash AI page_type + final URL for auth detection
            discovered._page_type = page_analysis.get("page_type", "other")  # type: ignore[attr-defined]
            discovered._final_url = page.url  # type: ignore[attr-defined]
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
            f"URL: {sanitize(url)}\nTitle: {sanitize(title)}\n"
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
        """Generate executable test suggestions using multi-step planning.

        Uses ``_plan_and_execute()`` to decompose test generation into
        sub-tasks: categorise surfaces, prioritise, then generate tests
        for each category separately.
        """
        if not pages and not flows:
            return []

        page_summary = [
            {"url": p.url, "title": p.title, "forms": len(p.forms), "links": len(p.links)}
            for p in pages
        ]

        task = (
            f"Generate comprehensive E2E test specifications for {sanitize(app_url)}.\n"
            f"The app has {len(pages)} pages and {len(flows)} user flows.\n"
            "For each test provide: name, description, priority, steps "
            "(goto/click/fill/select/wait), and assertions "
            "(url_contains/element_visible/text_contains).\n"
            "Focus on critical paths first, then edge cases."
        )

        context = {
            "app_url": app_url,
            "pages": page_summary[:10],  # Cap to avoid token bloat
            "flows": flows[:10],
        }

        try:
            plan_result = await self._plan_and_execute(
                task=task,
                context=context,
                max_steps=5,
            )

            # Parse the final synthesised result for test specs
            final = plan_result.get("final_result", "")
            data = _robust_json_parse(final)
            tests = data.get("tests", [])
            if tests:
                return tests

            # Fallback: collect tests from individual steps
            all_tests = []
            for step in plan_result.get("steps", []):
                step_data = _robust_json_parse(step.get("result", ""))
                all_tests.extend(step_data.get("tests", []))
            if all_tests:
                return all_tests

        except Exception as exc:
            self.logger.warning("plan_based_generation_failed", error=str(exc))

        # Fallback: single-shot generation (always tried if planning produced nothing)
        return await self._generate_test_suggestions_simple(app_url, pages, flows)

    async def _generate_test_suggestions_simple(
        self,
        app_url: str,
        pages: list[DiscoveredPage],
        flows: list[dict],
    ) -> list[dict]:
        """Single-shot fallback for test generation (no planning)."""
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
