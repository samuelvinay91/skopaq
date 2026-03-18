"""DeepExplorerAgent — element-level exploration of application pages.

Given an ExplorationGraph with discovered pages, this agent iterates over
unexplored interactive elements (buttons, links, inputs, selects), classifies
each via an LLM call, and interacts with them in the browser to discover
new page states, transitions, and navigation edges.

Key methods:
    _classify_element   — LLM decides if element is worth exploring (with fallback).
    _generate_form_data — LLM generates realistic form values (with fallback).
    _explore_node       — walks unexplored elements on a single page node.
    explore_with_browser — full Playwright-driven exploration loop.
    _interact_with_element — click/fill/select based on element type.
"""

from __future__ import annotations

import json
from typing import Any

from src.agents.base import BaseAgent
from src.discovery.dom_utils import compute_dom_hash
from src.discovery.graph import ExplorationGraph
from src.discovery.models import Action, Element, PageNode, Transition


# Elements whose type is in this set are worth exploring by default when the
# LLM call fails.
_EXPLORABLE_TYPES = {"button", "link", "input", "select", "textarea", "a"}

# Default form-field values keyed by HTML input type.
_DEFAULT_FIELD_VALUES: dict[str, str] = {
    "email": "test@example.com",
    "text": "Test Value",
    "password": "TestPass123!",
    "number": "42",
    "tel": "+15555555555",
    "url": "https://example.com",
    "search": "test query",
    "date": "2026-01-15",
    "datetime-local": "2026-01-15T10:00",
    "time": "10:00",
    "month": "2026-01",
    "week": "2026-W03",
    "color": "#336699",
    "range": "50",
}


class DeepExplorerAgent(BaseAgent):
    """Explores interactive elements on discovered pages.

    Designed to run during the *deep_exploration* phase of the discovery
    pipeline.  It reads ``state["exploration_graph"]`` (an
    :class:`ExplorationGraph`), selects high-priority nodes, classifies their
    elements, and optionally drives a Playwright page to interact with them.
    """

    DEFAULT_TIER: str = "fast"

    # ------------------------------------------------------------------
    # BaseAgent interface
    # ------------------------------------------------------------------

    def _get_system_prompt(self) -> str:
        return (
            "You are an autonomous web-application exploration agent.  Your job "
            "is to systematically explore every interactive element on a page — "
            "buttons, links, form fields, menus — to map the application's "
            "navigation graph.  For each element you must decide whether it is "
            "worth exploring (state-changing, navigation-triggering) or merely "
            "decorative / low-value.  Respond concisely in JSON."
        )

    async def execute(self, state: dict) -> dict:
        """Run element-level exploration on the graph in *state*.

        Expected state keys:
            exploration_graph: ExplorationGraph  — the graph to explore.

        Returns updated state with the mutated graph.
        """
        graph: ExplorationGraph | None = state.get("exploration_graph")
        if graph is None:
            return {**state, "error": "exploration_graph is required in state"}

        from src.discovery.budget import BudgetTracker

        budget: BudgetTracker = state.get("budget", BudgetTracker(total_budget=15.0))

        nodes = graph.get_high_priority_nodes(min_priority=0.3)
        total_explored = 0

        for node in nodes:
            if budget.is_exhausted:
                self.logger.info("deep_explore_budget_exhausted")
                break

            unexplored = graph.get_unexplored_elements(node.id)
            if not unexplored:
                continue

            self.logger.info(
                "deep_explore_node",
                url=node.url,
                unexplored_count=len(unexplored),
            )
            explored = await self._explore_node(graph, node, budget)
            total_explored += explored

        self.logger.info("deep_explore_done", total_explored=total_explored)
        return {**state, "exploration_graph": graph, "elements_explored": total_explored}

    # ------------------------------------------------------------------
    # Element classification
    # ------------------------------------------------------------------

    async def _classify_element(
        self,
        element: Element,
        page_context: str,
    ) -> dict[str, Any]:
        """Decide whether *element* is worth exploring.

        Asks the LLM to judge; on failure falls back to a type-based heuristic.

        Returns ``{"explore": bool, "reason": str}``.
        """
        try:
            prompt = (
                f"Page context: {page_context}\n"
                f"Element: selector={element.selector}, type={element.element_type}, "
                f"label={element.label!r}\n\n"
                "Should we explore this element (click/fill/interact)?  "
                'Respond JSON: {{"explore": true/false, "reason": "..."}}'
            )
            raw = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                tier="fast",
                json_mode=True,
                max_tokens=256,
            )
            result = self._parse_json_safe(raw, {"explore": True, "reason": "default"})
            # Normalise to bool
            result["explore"] = bool(result.get("explore", True))
            return result
        except Exception:
            # Heuristic fallback
            worth = element.element_type.lower() in _EXPLORABLE_TYPES
            return {"explore": worth, "reason": "fallback_heuristic"}

    # ------------------------------------------------------------------
    # Form-data generation
    # ------------------------------------------------------------------

    async def _generate_form_data(
        self,
        fields: list[dict[str, Any]],
    ) -> dict[str, str]:
        """Generate realistic form-field values for *fields*.

        Each field dict should have at least ``name`` and ``type`` keys.
        Falls back to type-based defaults on failure.
        """
        try:
            prompt = (
                "Generate realistic test data for these form fields.  "
                "Return a JSON object mapping field name to value.\n\n"
                f"Fields: {json.dumps(fields)}"
            )
            raw = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                tier="fast",
                json_mode=True,
                max_tokens=512,
            )
            data = self._parse_json_safe(raw, {})
            if data:
                return {str(k): str(v) for k, v in data.items()}
        except Exception:
            pass

        # Fallback: type-based defaults
        result: dict[str, str] = {}
        for f in fields:
            name = f.get("name", f.get("id", "field"))
            ftype = f.get("type", "text").lower()
            result[name] = _DEFAULT_FIELD_VALUES.get(ftype, "test value")
        return result

    # ------------------------------------------------------------------
    # Node-level exploration (no browser)
    # ------------------------------------------------------------------

    async def _explore_node(
        self,
        graph: ExplorationGraph,
        node: PageNode,
        budget: "BudgetTracker",
    ) -> int:
        """Classify and mark unexplored elements on *node*.

        This is the *offline* variant — it classifies elements but does not
        drive a browser.  Returns the number of elements explored.

        For browser-driven exploration, use :meth:`explore_with_browser`.
        """
        from src.discovery.budget import BudgetTracker

        unexplored = [e for e in node.elements if not e.explored]
        explored_count = 0

        for element in unexplored:
            if budget.is_exhausted:
                break

            classification = await self._classify_element(
                element,
                page_context=f"{node.title} ({node.url})",
            )

            element.explored = True
            explored_count += 1

            if classification.get("explore"):
                element.state_changing = True

            # Rough cost estimate per classification call
            budget.spend(0.002, phase="deep_exploration")

        # Update coverage
        if node.elements:
            node.exploration_coverage = sum(
                1 for e in node.elements if e.explored
            ) / len(node.elements)

        return explored_count

    # ------------------------------------------------------------------
    # Browser-driven exploration
    # ------------------------------------------------------------------

    async def explore_with_browser(
        self,
        graph: ExplorationGraph,
        node: PageNode,
        page: Any,
        budget: "BudgetTracker",
    ) -> int:
        """Explore *node* using a live Playwright *page*.

        For each unexplored element classified as worth exploring:
        1. Interact with it (click, fill, select).
        2. Check if the URL or DOM hash changed.
        3. If so, record a new PageNode + Transition edge.
        4. Navigate back to the original page.

        Returns the number of elements explored.
        """
        from src.discovery.budget import BudgetTracker

        unexplored = [e for e in node.elements if not e.explored]
        explored_count = 0
        original_url = node.url

        for element in unexplored:
            if budget.is_exhausted:
                break

            classification = await self._classify_element(
                element,
                page_context=f"{node.title} ({node.url})",
            )

            element.explored = True
            explored_count += 1
            budget.spend(0.002, phase="deep_exploration")

            if not classification.get("explore"):
                continue

            element.state_changing = True

            try:
                await self._interact_with_element(graph, node, element, page)

                # Check if we navigated to a new page
                current_url = page.url
                current_title = await page.title()
                current_html = await page.content()
                current_hash = compute_dom_hash(current_html)

                if current_url != original_url or current_hash != node.dom_hash:
                    # Discovered a new page state
                    existing = graph.find_node(current_url, current_hash)
                    if existing is None:
                        new_node = PageNode(
                            url=current_url,
                            title=current_title,
                            dom_hash=current_hash,
                            depth=node.depth + 1,
                            status="discovered",
                        )
                        new_id = graph.add_node(new_node)
                    else:
                        new_id = existing.id

                    # Record the transition
                    transition = Transition(
                        source_node_id=node.id,
                        target_node_id=new_id,
                        action=Action(
                            type="click" if element.element_type != "input" else "fill",
                            element_selector=element.selector,
                            element_label=element.label,
                        ),
                    )
                    graph.add_edge(transition)

                    self.logger.info(
                        "deep_explore_new_state",
                        from_url=original_url,
                        to_url=current_url,
                        element=element.selector,
                    )

                    # Navigate back
                    if current_url != original_url:
                        try:
                            await page.go_back()
                            await page.wait_for_load_state("domcontentloaded", timeout=5000)
                        except Exception:
                            self.logger.debug("deep_explore_goback_failed")

            except Exception as exc:
                self.logger.debug(
                    "deep_explore_interact_error",
                    element=element.selector,
                    error=str(exc),
                )

        # Update coverage
        if node.elements:
            node.exploration_coverage = sum(
                1 for e in node.elements if e.explored
            ) / len(node.elements)

        return explored_count

    # ------------------------------------------------------------------
    # Element interaction
    # ------------------------------------------------------------------

    async def _interact_with_element(
        self,
        graph: ExplorationGraph,
        node: PageNode,
        element: Element,
        page: Any,
    ) -> None:
        """Interact with a single element on the live Playwright *page*.

        - **button / link / a**: click
        - **input / textarea**: generate data and fill
        - **select**: select first option
        """
        etype = element.element_type.lower()
        timeout = 5000  # ms

        if etype in ("button", "link", "a"):
            await page.click(element.selector, timeout=timeout)
        elif etype in ("input", "textarea"):
            form_data = await self._generate_form_data(
                [{"type": etype, "name": element.label or element.selector}]
            )
            value = next(iter(form_data.values()), "test")
            await page.fill(element.selector, value, timeout=timeout)
        elif etype == "select":
            # Attempt to select the first non-empty option
            try:
                await page.select_option(element.selector, index=1, timeout=timeout)
            except Exception:
                await page.select_option(element.selector, index=0, timeout=timeout)
        else:
            # Generic fallback — try clicking
            await page.click(element.selector, timeout=timeout)

        # Give the page a moment to settle
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=3000)
        except Exception:
            pass
