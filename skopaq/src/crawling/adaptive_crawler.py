"""Fast adaptive web crawler using Crawlee.

Uses AdaptivePlaywrightCrawler which automatically detects whether
pages need JavaScript rendering or can be fetched with plain HTTP.
For JS-rendered pages, uses Playwright. For static pages, uses httpx.
This yields 3-5x speedup over pure Playwright crawling.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import structlog

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# JS snippets (shared with auto_discovery.py)
# ---------------------------------------------------------------------------

JS_EXTRACT_ELEMENTS = """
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

JS_EXTRACT_LINKS = """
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
# Data models
# ---------------------------------------------------------------------------


@dataclass
class CrawledPage:
    """Data extracted from a single crawled page."""

    url: str = ""
    title: str = ""
    elements: list[dict[str, Any]] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    screenshot_b64: str | None = None
    error: str | None = None
    depth: int = 0
    was_js_rendered: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "elements": self.elements,
            "links": self.links,
            "screenshot_b64": self.screenshot_b64,
            "error": self.error,
            "depth": self.depth,
            "was_js_rendered": self.was_js_rendered,
        }


@dataclass
class CrawlResult:
    """Complete output of a crawl run."""

    pages: list[CrawledPage] = field(default_factory=list)
    start_url: str = ""
    total_pages: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "pages": [p.to_dict() for p in self.pages],
            "start_url": self.start_url,
            "total_pages": self.total_pages,
            "errors": self.errors,
        }


# ---------------------------------------------------------------------------
# HTML element extraction for non-JS pages
# ---------------------------------------------------------------------------


def extract_elements_from_html(html: str) -> list[dict[str, Any]]:
    """Extract interactive elements from raw HTML using regex.

    This is used for pages that Crawlee serves via plain HTTP (no JS
    rendering needed). It mirrors the JS_EXTRACT_ELEMENTS logic but
    operates on the HTML string directly.
    """
    elements: list[dict[str, Any]] = []

    # Buttons: <button ...>text</button> and <input type="submit" ...>
    for m in re.finditer(
        r'<button[^>]*>(.*?)</button>',
        html,
        re.DOTALL | re.IGNORECASE,
    ):
        text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        # Try to extract id
        id_match = re.search(r'id=["\']([^"\']+)["\']', m.group(0))
        elements.append({
            "type": "button",
            "text": text,
            "selector": f"#{id_match.group(1)}" if id_match else None,
            "tag": "button",
        })

    for m in re.finditer(
        r'<input[^>]*type=["\']submit["\'][^>]*/?>',
        html,
        re.IGNORECASE,
    ):
        val_match = re.search(r'value=["\']([^"\']*)["\']', m.group(0))
        id_match = re.search(r'id=["\']([^"\']+)["\']', m.group(0))
        elements.append({
            "type": "button",
            "text": val_match.group(1) if val_match else "",
            "selector": f"#{id_match.group(1)}" if id_match else None,
            "tag": "input",
        })

    # Links: <a href="...">text</a>
    for m in re.finditer(
        r'<a\s[^>]*href=["\']([^"\'#][^"\']*)["\'][^>]*>(.*?)</a>',
        html,
        re.DOTALL | re.IGNORECASE,
    ):
        href = m.group(1)
        if href.startswith("javascript:") or href.startswith("mailto:"):
            continue
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        id_match = re.search(r'id=["\']([^"\']+)["\']', m.group(0))
        elements.append({
            "type": "link",
            "text": text,
            "href": href,
            "selector": f"#{id_match.group(1)}" if id_match else None,
        })

    # Forms
    for m in re.finditer(
        r'<form[^>]*>(.*?)</form>',
        html,
        re.DOTALL | re.IGNORECASE,
    ):
        form_html = m.group(0)
        action_match = re.search(r'action=["\']([^"\']*)["\']', form_html)
        method_match = re.search(r'method=["\']([^"\']*)["\']', form_html)

        inputs: list[dict[str, Any]] = []
        for inp in re.finditer(
            r'<(?:input|textarea|select)[^>]*/?>',
            m.group(1),
            re.IGNORECASE,
        ):
            inp_html = inp.group(0)
            type_match = re.search(r'type=["\']([^"\']*)["\']', inp_html)
            name_match = re.search(r'name=["\']([^"\']*)["\']', inp_html)
            ph_match = re.search(r'placeholder=["\']([^"\']*)["\']', inp_html)
            inputs.append({
                "type": type_match.group(1) if type_match else "text",
                "name": name_match.group(1) if name_match else "",
                "placeholder": ph_match.group(1) if ph_match else "",
                "required": "required" in inp_html.lower(),
            })

        elements.append({
            "type": "form",
            "action": action_match.group(1) if action_match else "",
            "method": method_match.group(1) if method_match else "get",
            "inputs": inputs,
        })

    # Standalone inputs outside forms (simplified — may include form inputs too)
    for m in re.finditer(
        r'<(?:input|textarea)[^>]*/?>',
        html,
        re.IGNORECASE,
    ):
        inp_html = m.group(0)
        type_match = re.search(r'type=["\']([^"\']*)["\']', inp_html)
        inp_type = type_match.group(1) if type_match else "text"
        if inp_type == "submit":
            continue  # Already captured as button
        name_match = re.search(r'name=["\']([^"\']*)["\']', inp_html)
        id_match = re.search(r'id=["\']([^"\']+)["\']', inp_html)
        ph_match = re.search(r'placeholder=["\']([^"\']*)["\']', inp_html)
        name = name_match.group(1) if name_match else ""
        elements.append({
            "type": "input",
            "inputType": inp_type,
            "placeholder": ph_match.group(1) if ph_match else "",
            "name": name or (id_match.group(1) if id_match else ""),
            "selector": (
                f"#{id_match.group(1)}"
                if id_match
                else (f'[name="{name}"]' if name else None)
            ),
        })

    return elements


def extract_links_from_html(html: str) -> list[str]:
    """Extract unique links from raw HTML."""
    links: list[str] = []
    for m in re.finditer(
        r'<a\s[^>]*href=["\']([^"\'#][^"\']*)["\']',
        html,
        re.IGNORECASE,
    ):
        href = m.group(1)
        if href.startswith("javascript:") or href.startswith("mailto:"):
            continue
        if href not in links:
            links.append(href)
    return links


def extract_title_from_html(html: str) -> str:
    """Extract <title> text from HTML."""
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.DOTALL | re.IGNORECASE)
    return m.group(1).strip() if m else ""


# ---------------------------------------------------------------------------
# Crawler
# ---------------------------------------------------------------------------


class SkopaqCrawler:
    """Fast adaptive web crawler using Crawlee.

    Uses AdaptivePlaywrightCrawler which automatically detects whether
    pages need JavaScript rendering or can be fetched with plain HTTP.
    For JS-rendered pages, uses Playwright. For static pages, uses httpx.
    This yields 3-5x speedup over pure Playwright crawling.
    """

    def __init__(self) -> None:
        self._pages: list[CrawledPage] = []
        self._errors: list[str] = []
        self._max_pages: int = 20

    async def crawl(
        self,
        start_url: str,
        *,
        max_pages: int = 20,
        max_depth: int = 5,
    ) -> CrawlResult:
        """Crawl a web app and return structured results.

        Parameters
        ----------
        start_url:
            The starting URL to crawl from.
        max_pages:
            Maximum number of pages to crawl.
        max_depth:
            Maximum link-follow depth from the start page.

        Returns
        -------
        CrawlResult
            Structured crawl results including pages, elements, links,
            and screenshots.
        """
        from crawlee import CrawlingContext
        from crawlee.crawlers import AdaptivePlaywrightCrawler

        self._pages = []
        self._errors = []
        self._max_pages = max_pages

        base_domain = urlparse(start_url).netloc

        crawler = AdaptivePlaywrightCrawler(
            max_requests_per_crawl=max_pages,
            max_crawl_depth=max_depth,
        )

        @crawler.router.default_handler
        async def handler(context: CrawlingContext) -> None:
            url = context.request.url

            # Stay within the original domain
            if urlparse(url).netloc != base_domain:
                return

            # Respect max_pages limit
            if len(self._pages) >= self._max_pages:
                return

            page_data = CrawledPage(url=url)

            try:
                # Determine if we have a Playwright page (JS-rendered)
                # or just HTTP response (static page)
                pw_page = getattr(context, "page", None)

                if pw_page is not None:
                    # JS-rendered path: use Playwright page
                    page_data.was_js_rendered = True
                    page_data.title = await pw_page.title()

                    # Extract elements via JS
                    page_data.elements = await pw_page.evaluate(
                        JS_EXTRACT_ELEMENTS
                    )

                    # Extract links via JS
                    raw_links = await pw_page.evaluate(JS_EXTRACT_LINKS)
                    page_data.links = raw_links

                    # Take screenshot for AI vision analysis
                    screenshot_bytes: bytes = await pw_page.screenshot()
                    page_data.screenshot_b64 = base64.b64encode(
                        screenshot_bytes
                    ).decode()

                else:
                    # Static page path: parse HTML
                    page_data.was_js_rendered = False
                    body = getattr(context, "body", b"")
                    html = (
                        body.decode("utf-8", errors="replace")
                        if isinstance(body, bytes)
                        else str(body)
                    )
                    page_data.title = extract_title_from_html(html)
                    page_data.elements = extract_elements_from_html(html)
                    page_data.links = extract_links_from_html(html)
                    # No screenshot for static pages

                # Enqueue discovered links
                absolute_links = []
                for link in page_data.links:
                    abs_url = urljoin(url, link)
                    if urlparse(abs_url).netloc == base_domain:
                        absolute_links.append(abs_url)

                await context.enqueue_links(
                    urls=absolute_links,
                )

            except Exception as exc:
                error_msg = f"Error crawling {url}: {exc}"
                page_data.error = str(exc)
                self._errors.append(error_msg)
                logger.warning("crawl_page_error", url=url, error=str(exc))

            self._pages.append(page_data)

        logger.info(
            "crawlee_crawl_start",
            url=start_url,
            max_pages=max_pages,
            max_depth=max_depth,
        )

        await crawler.run([start_url])

        result = CrawlResult(
            pages=self._pages,
            start_url=start_url,
            total_pages=len(self._pages),
            errors=self._errors,
        )

        logger.info(
            "crawlee_crawl_complete",
            pages=len(self._pages),
            errors=len(self._errors),
        )

        return result
