"""App knowledge agent — deep semantic analysis of discovered web applications.

Takes discovery results from AutoDiscoveryAgent and builds a rich semantic
model covering page taxonomy, user workflows, component inventory, data model
inference, business rule detection, and state machine extraction.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import structlog

from src.agents.base import BaseAgent

logger = structlog.get_logger()


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass
class AppKnowledge:
    """Semantic model of a web application."""

    app_url: str = ""
    page_taxonomy: list[dict[str, Any]] = field(default_factory=list)
    user_workflows: list[dict[str, Any]] = field(default_factory=list)
    component_inventory: list[dict[str, Any]] = field(default_factory=list)
    data_model: list[dict[str, Any]] = field(default_factory=list)
    business_rules: list[dict[str, Any]] = field(default_factory=list)
    state_transitions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_url": self.app_url,
            "page_taxonomy": self.page_taxonomy,
            "user_workflows": self.user_workflows,
            "component_inventory": self.component_inventory,
            "data_model": self.data_model,
            "business_rules": self.business_rules,
            "state_transitions": self.state_transitions,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppKnowledge:
        return cls(
            app_url=data.get("app_url", ""),
            page_taxonomy=data.get("page_taxonomy", []),
            user_workflows=data.get("user_workflows", []),
            component_inventory=data.get("component_inventory", []),
            data_model=data.get("data_model", []),
            business_rules=data.get("business_rules", []),
            state_transitions=data.get("state_transitions", []),
        )


# ---------------------------------------------------------------------------
# Page types recognised by the classifier
# ---------------------------------------------------------------------------

PAGE_TYPES = [
    "landing",
    "dashboard",
    "form",
    "list",
    "detail",
    "auth",
    "error",
    "settings",
    "docs",
    "other",
]


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class AppKnowledgeAgent(BaseAgent):
    """Builds a semantic model of an app from discovery results.

    Usage::

        agent = AppKnowledgeAgent()
        knowledge = await agent.analyze(discovery_dict)
        print(knowledge.page_taxonomy)
    """

    def _get_system_prompt(self) -> str:
        return (
            "You are an expert web-application architect and analyst. "
            "Given information about a web application's pages, elements, forms, "
            "and navigation links you produce structured semantic analysis "
            "covering page classification, user workflows, reusable UI components, "
            "data model inference, business rules, and state transitions. "
            "Always respond in valid JSON."
        )

    # ------------------------------------------------------------------
    # BaseAgent interface
    # ------------------------------------------------------------------

    async def execute(self, state: dict) -> dict:
        """Analyse discovery results and store knowledge in state.

        Requires ``state["discovery"]`` to be set (by AutoDiscoveryAgent).
        Writes ``state["app_knowledge"]`` with the full :class:`AppKnowledge`
        dict.
        """
        discovery = state.get("discovery")

        if not discovery:
            state["error"] = "discovery results are required for app knowledge analysis"
            return state

        knowledge = await self.analyze(discovery)
        state["app_knowledge"] = knowledge.to_dict()

        # Broadcast knowledge update
        try:
            await self._broadcast(
                topic="app_knowledge_updated",
                payload=knowledge.to_dict(),
            )
        except Exception as exc:
            self.logger.debug("broadcast_failed", error=str(exc))

        return state

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def analyze(self, discovery: dict[str, Any]) -> AppKnowledge:
        """Run full semantic analysis using multi-step planning.

        Parameters
        ----------
        discovery:
            A ``DiscoveryResult.to_dict()`` dict with ``pages``, ``flows``,
            ``app_url``, etc.

        Returns
        -------
        AppKnowledge
            Complete semantic model of the application.
        """
        app_url = discovery.get("app_url", "")
        pages = discovery.get("pages", [])
        flows = discovery.get("flows", [])

        self.logger.info(
            "app_knowledge_start",
            app_url=app_url,
            page_count=len(pages),
            flow_count=len(flows),
        )

        # Use _plan_and_execute to decompose the analysis
        task = (
            f"Perform deep semantic analysis of the web application at {app_url}. "
            f"The app has {len(pages)} discovered pages and {len(flows)} user flows. "
            "Analyze: 1) page classification, 2) user persona workflows, "
            "3) reusable UI components, 4) data model inference from forms/APIs, "
            "5) business rules and validation, 6) app state transitions."
        )

        context = {
            "app_url": app_url,
            "pages": pages[:15],  # Cap to manage token budget
            "flows": flows[:10],
        }

        try:
            plan_result = await self._plan_and_execute(
                task=task,
                context=context,
                max_steps=6,
            )
            # Try to extract structured knowledge from the synthesis
            final = plan_result.get("final_result", "")
            parsed = self._parse_json_safe(final, {})
            if parsed:
                knowledge = self._build_knowledge_from_parsed(app_url, parsed)
                if knowledge.page_taxonomy:
                    self.logger.info(
                        "app_knowledge_complete",
                        pages=len(knowledge.page_taxonomy),
                        workflows=len(knowledge.user_workflows),
                        components=len(knowledge.component_inventory),
                    )
                    return knowledge
        except Exception as exc:
            self.logger.warning("plan_based_analysis_failed", error=str(exc))

        # Fallback: run individual analysis steps directly
        page_taxonomy = await self._classify_pages(pages)
        user_workflows = await self._generate_user_workflows(pages, flows)
        component_inventory = await self._extract_components(pages)
        data_model = await self._infer_data_model(pages)
        business_rules = await self._detect_business_rules(pages)
        state_transitions = await self._extract_state_transitions(pages, flows)

        knowledge = AppKnowledge(
            app_url=app_url,
            page_taxonomy=page_taxonomy,
            user_workflows=user_workflows,
            component_inventory=component_inventory,
            data_model=data_model,
            business_rules=business_rules,
            state_transitions=state_transitions,
        )

        self.logger.info(
            "app_knowledge_complete",
            pages=len(knowledge.page_taxonomy),
            workflows=len(knowledge.user_workflows),
            components=len(knowledge.component_inventory),
        )

        return knowledge

    # ------------------------------------------------------------------
    # Individual analysis steps (fallback path)
    # ------------------------------------------------------------------

    async def _classify_pages(self, pages: list[dict]) -> list[dict]:
        """Classify each page into a semantic type."""
        if not pages:
            return []

        pages_summary = []
        for p in pages:
            pages_summary.append({
                "url": p.get("url", ""),
                "title": p.get("title", ""),
                "forms": len(p.get("forms", [])),
                "links": len(p.get("links", [])),
                "elements": len(p.get("elements", [])),
            })

        prompt = (
            "Classify each of these web pages into a type and describe its purpose.\n\n"
            f"PAGES:\n{json.dumps(pages_summary, indent=2)}\n\n"
            f"Valid page types: {', '.join(PAGE_TYPES)}\n\n"
            "Respond with JSON:\n"
            '{"pages": [\n'
            '  {"url": "...", "type": "auth|dashboard|form|...", '
            '"purpose": "...", "key_elements": ["..."]}\n'
            "]}"
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=2048,
        )

        data = self._parse_json_safe(raw, {"pages": []})
        return data.get("pages", [])

    async def _generate_user_workflows(
        self, pages: list[dict], flows: list[dict]
    ) -> list[dict]:
        """Generate realistic multi-page user journeys for different personas."""
        if not pages:
            return []

        pages_summary = [
            {"url": p.get("url", ""), "title": p.get("title", "")}
            for p in pages
        ]

        prompt = (
            "Generate realistic user workflows for different personas.\n\n"
            f"PAGES:\n{json.dumps(pages_summary, indent=2)}\n"
            f"EXISTING FLOWS:\n{json.dumps(flows[:5], indent=2)}\n\n"
            "Personas to consider: new_user, returning_user, admin\n\n"
            "Respond with JSON:\n"
            '{"workflows": [\n'
            "  {\n"
            '    "persona": "new_user|returning_user|admin",\n'
            '    "name": "Workflow name",\n'
            '    "steps": [\n'
            '      {"page": "/url", "action": "what user does", '
            '"expected": "what should happen"}\n'
            "    ]\n"
            "  }\n"
            "]}"
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=3072,
        )

        data = self._parse_json_safe(raw, {"workflows": []})
        return data.get("workflows", [])

    async def _extract_components(self, pages: list[dict]) -> list[dict]:
        """Catalog reusable UI patterns found across pages."""
        if not pages:
            return []

        elements_by_page: list[dict] = []
        for p in pages:
            elements_by_page.append({
                "url": p.get("url", ""),
                "elements": p.get("elements", [])[:20],
                "forms": p.get("forms", [])[:5],
            })

        prompt = (
            "Identify reusable UI component patterns across these pages.\n\n"
            f"PAGES WITH ELEMENTS:\n{json.dumps(elements_by_page, indent=2)}\n\n"
            "Look for: modals, dropdowns, tables, navigation bars, cards, "
            "tabs, accordions, search bars, pagination, breadcrumbs.\n\n"
            "Respond with JSON:\n"
            '{"components": [\n'
            "  {\n"
            '    "type": "modal|dropdown|table|nav|card|tab|accordion|search|pagination|breadcrumb",\n'
            '    "count": 3,\n'
            '    "pages_found_on": ["/page1", "/page2"],\n'
            '    "selectors": ["selector1", "selector2"]\n'
            "  }\n"
            "]}"
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=2048,
        )

        data = self._parse_json_safe(raw, {"components": []})
        return data.get("components", [])

    async def _infer_data_model(self, pages: list[dict]) -> list[dict]:
        """Infer entities and relationships from forms and page structure."""
        if not pages:
            return []

        forms_data: list[dict] = []
        for p in pages:
            for form in p.get("forms", []):
                forms_data.append({
                    "page_url": p.get("url", ""),
                    "action": form.get("action", ""),
                    "method": form.get("method", ""),
                    "inputs": form.get("inputs", []),
                })

        if not forms_data:
            return []

        prompt = (
            "Infer the data model (entities and relationships) from these forms.\n\n"
            f"FORMS:\n{json.dumps(forms_data, indent=2)}\n\n"
            "Respond with JSON:\n"
            '{"entities": [\n'
            "  {\n"
            '    "entity": "User",\n'
            '    "fields": ["email", "password", "name"],\n'
            '    "relationships": [{"type": "has_many", "target": "Todo"}]\n'
            "  }\n"
            "]}"
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=2048,
        )

        data = self._parse_json_safe(raw, {"entities": []})
        return data.get("entities", [])

    async def _detect_business_rules(self, pages: list[dict]) -> list[dict]:
        """Identify validation rules, permissions, and required fields."""
        if not pages:
            return []

        page_details: list[dict] = []
        for p in pages:
            page_details.append({
                "url": p.get("url", ""),
                "forms": p.get("forms", [])[:5],
                "elements": [
                    e for e in p.get("elements", [])
                    if e.get("type") in ("input", "button")
                ][:15],
            })

        prompt = (
            "Identify business rules from these page forms and elements.\n\n"
            f"PAGES:\n{json.dumps(page_details, indent=2)}\n\n"
            "Look for: required fields, validation patterns, permissions, "
            "field constraints, conditional visibility.\n\n"
            "Respond with JSON:\n"
            '{"rules": [\n'
            "  {\n"
            '    "rule": "Email must be valid format",\n'
            '    "page": "/signup",\n'
            '    "element": "#email",\n'
            '    "type": "validation|permission|required|constraint"\n'
            "  }\n"
            "]}"
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=2048,
        )

        data = self._parse_json_safe(raw, {"rules": []})
        return data.get("rules", [])

    async def _extract_state_transitions(
        self, pages: list[dict], flows: list[dict]
    ) -> list[dict]:
        """Map application state transitions from pages and flows."""
        if not pages:
            return []

        pages_summary = [
            {"url": p.get("url", ""), "title": p.get("title", "")}
            for p in pages
        ]

        prompt = (
            "Map the application state machine from these pages and flows.\n\n"
            f"PAGES:\n{json.dumps(pages_summary, indent=2)}\n"
            f"FLOWS:\n{json.dumps(flows[:5], indent=2)}\n\n"
            "Identify state transitions like: logged_out -> logged_in, "
            "browsing -> checkout -> payment -> confirmation.\n\n"
            "Respond with JSON:\n"
            '{"transitions": [\n'
            "  {\n"
            '    "from_state": "logged_out",\n'
            '    "to_state": "logged_in",\n'
            '    "trigger": "submit login form",\n'
            '    "page": "/login"\n'
            "  }\n"
            "]}"
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=2048,
        )

        data = self._parse_json_safe(raw, {"transitions": []})
        return data.get("transitions", [])

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _build_knowledge_from_parsed(
        self, app_url: str, parsed: dict
    ) -> AppKnowledge:
        """Build AppKnowledge from a parsed JSON response (plan synthesis)."""
        return AppKnowledge(
            app_url=app_url,
            page_taxonomy=parsed.get("page_taxonomy", parsed.get("pages", [])),
            user_workflows=parsed.get("user_workflows", parsed.get("workflows", [])),
            component_inventory=parsed.get(
                "component_inventory", parsed.get("components", [])
            ),
            data_model=parsed.get("data_model", parsed.get("entities", [])),
            business_rules=parsed.get("business_rules", parsed.get("rules", [])),
            state_transitions=parsed.get(
                "state_transitions", parsed.get("transitions", [])
            ),
        )
