"""DOM hashing and distillation utilities.

compute_dom_hash: structural hash ignoring dynamic content (timestamps, tokens).
distill_dom: extract interactive elements for LLM consumption without vision.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any


def compute_dom_hash(html: str) -> str:
    """Compute structural hash of HTML, ignoring dynamic content."""
    if not html:
        return hashlib.md5(b"").hexdigest()
    # Strip text content between tags so dynamic values don't affect hash
    structural = re.sub(r">([^<]+)<", "><", html)
    # Blank out attributes that carry dynamic/session values
    structural = re.sub(
        r'(value|data-\w+|style|nonce|csrf|token)="[^"]*"',
        r'\1=""',
        structural,
    )
    # Normalise whitespace
    structural = re.sub(r"\s+", " ", structural).strip()
    return hashlib.md5(structural.encode()).hexdigest()


def distill_dom(html: str) -> dict[str, list[dict[str, Any]]]:
    """Extract interactive elements from HTML for LLM consumption."""
    if not html:
        return {"links": [], "forms": [], "buttons": [], "inputs": [], "selects": []}

    links = [
        {
            "href": m.group(1),
            "text": re.sub(r"<[^>]+>", "", m.group(2)).strip(),
        }
        for m in re.finditer(
            r'<a\s+[^>]*href="([^"]*)"[^>]*>(.*?)</a>', html, re.DOTALL
        )
    ]

    forms = [
        {"action": m.group(1)}
        for m in re.finditer(r'<form\s+[^>]*action="([^"]*)"[^>]*>', html)
    ]

    buttons: list[dict[str, Any]] = []
    for m in re.finditer(r"<button\b[^>]*>(.*?)</button>", html, re.DOTALL):
        text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        type_match = re.search(r'type="([^"]*)"', m.group(0))
        buttons.append(
            {"text": text, "type": type_match.group(1) if type_match else "button"}
        )

    inputs: list[dict[str, Any]] = []
    for m in re.finditer(r"<input\b([^>]*)>", html):
        attrs = m.group(1)
        inputs.append(
            {
                "type": _attr(attrs, "type") or "text",
                "placeholder": _attr(attrs, "placeholder") or "",
                "id": _attr(attrs, "id") or "",
                "name": _attr(attrs, "name") or "",
            }
        )

    selects: list[dict[str, Any]] = []
    for m in re.finditer(r"<select\b([^>]*)>", html):
        attrs = m.group(1)
        selects.append(
            {"id": _attr(attrs, "id") or "", "name": _attr(attrs, "name") or ""}
        )

    return {
        "links": links,
        "forms": forms,
        "buttons": buttons,
        "inputs": inputs,
        "selects": selects,
    }


def _attr(attrs_str: str, name: str) -> str | None:
    """Extract a single attribute value from an attribute string."""
    m = re.search(rf'{name}="([^"]*)"', attrs_str)
    return m.group(1) if m else None
