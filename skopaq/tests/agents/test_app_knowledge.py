"""Tests for AppKnowledgeAgent — semantic analysis of discovered apps."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.app_knowledge import AppKnowledge, AppKnowledgeAgent


# ---------------------------------------------------------------------------
# Helpers — canned AI responses
# ---------------------------------------------------------------------------


def _page_classification_response() -> str:
    """Fake AI response for page classification."""
    return json.dumps({
        "pages": [
            {
                "url": "/login",
                "type": "auth",
                "purpose": "User authentication",
                "key_elements": ["email input", "password input", "login button"],
            },
            {
                "url": "/dashboard",
                "type": "dashboard",
                "purpose": "Main overview after login",
                "key_elements": ["stats cards", "recent activity"],
            },
        ]
    })


def _user_workflows_response() -> str:
    """Fake AI response for user workflow generation."""
    return json.dumps({
        "workflows": [
            {
                "persona": "new_user",
                "name": "First-time signup and onboarding",
                "steps": [
                    {"page": "/signup", "action": "fill registration form", "expected": "account created"},
                    {"page": "/onboarding", "action": "complete profile", "expected": "dashboard shown"},
                ],
            },
            {
                "persona": "returning_user",
                "name": "Login and check dashboard",
                "steps": [
                    {"page": "/login", "action": "enter credentials", "expected": "redirected to dashboard"},
                    {"page": "/dashboard", "action": "view stats", "expected": "stats displayed"},
                ],
            },
        ]
    })


def _component_inventory_response() -> str:
    """Fake AI response for component inventory."""
    return json.dumps({
        "components": [
            {
                "type": "nav",
                "count": 2,
                "pages_found_on": ["/", "/dashboard"],
                "selectors": ["nav.main-nav", "nav.sidebar"],
            },
            {
                "type": "modal",
                "count": 1,
                "pages_found_on": ["/settings"],
                "selectors": [".modal-dialog"],
            },
        ]
    })


def _data_model_response() -> str:
    """Fake AI response for data model inference."""
    return json.dumps({
        "entities": [
            {
                "entity": "User",
                "fields": ["email", "password", "name"],
                "relationships": [{"type": "has_many", "target": "Todo"}],
            }
        ]
    })


def _business_rules_response() -> str:
    """Fake AI response for business rules."""
    return json.dumps({
        "rules": [
            {
                "rule": "Email must be valid format",
                "page": "/signup",
                "element": "#email",
                "type": "validation",
            },
            {
                "rule": "Password is required",
                "page": "/login",
                "element": "#password",
                "type": "required",
            },
        ]
    })


def _state_transitions_response() -> str:
    """Fake AI response for state transitions."""
    return json.dumps({
        "transitions": [
            {
                "from_state": "logged_out",
                "to_state": "logged_in",
                "trigger": "submit login form",
                "page": "/login",
            }
        ]
    })


def _sample_discovery() -> dict:
    """Minimal discovery result dict (as produced by AutoDiscoveryAgent)."""
    return {
        "app_url": "http://localhost:3000",
        "pages": [
            {
                "url": "/login",
                "title": "Login",
                "elements": [
                    {"type": "input", "text": "", "selector": "#email", "action": "fill"},
                    {"type": "input", "text": "", "selector": "#password", "action": "fill"},
                    {"type": "button", "text": "Login", "selector": "#login-btn", "action": "click"},
                ],
                "forms": [
                    {
                        "action": "/api/login",
                        "method": "POST",
                        "inputs": [
                            {"type": "email", "name": "email", "required": True},
                            {"type": "password", "name": "password", "required": True},
                        ],
                    }
                ],
                "links": ["/signup", "/forgot-password"],
            },
            {
                "url": "/dashboard",
                "title": "Dashboard",
                "elements": [
                    {"type": "button", "text": "New Item", "selector": "#new-btn", "action": "click"},
                ],
                "forms": [],
                "links": ["/settings", "/profile"],
            },
        ],
        "flows": [
            {
                "name": "User Login",
                "description": "Log in with email and password",
                "start_url": "/login",
                "steps": [
                    {"page": "/login", "action": "fill credentials"},
                    {"page": "/login", "action": "click submit"},
                    {"page": "/dashboard", "action": "verify login"},
                ],
            }
        ],
        "total_pages_crawled": 2,
    }


# ---------------------------------------------------------------------------
# Content-routing mock for ai.complete
# ---------------------------------------------------------------------------


def _make_content_routing_mock():
    """Return an async function that routes AI responses based on prompt content."""

    async def mock_complete(**kwargs):
        messages = kwargs.get("messages", [])
        content = messages[-1].get("content", "") if messages else ""
        system = kwargs.get("system", "")

        # Page classification
        if "classify" in content.lower() and "page" in content.lower():
            return _page_classification_response()
        # User workflows
        if "workflow" in content.lower() or "persona" in content.lower():
            return _user_workflows_response()
        # Component inventory
        if "component" in content.lower() or "reusable" in content.lower():
            return _component_inventory_response()
        # Data model
        if "data model" in content.lower() or "entities" in content.lower():
            return _data_model_response()
        # Business rules
        if "business rule" in content.lower() or "validation" in content.lower():
            return _business_rules_response()
        # State transitions
        if "state" in content.lower() and "transition" in content.lower():
            return _state_transitions_response()
        # Task planner decompose
        if "decompose" in content.lower() or "task planner" in system.lower():
            return json.dumps({"steps": []})
        # Default — return empty JSON
        return json.dumps({})

    return mock_complete


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestAppKnowledge:
    """Tests for the AppKnowledge dataclass."""

    def test_to_dict(self):
        knowledge = AppKnowledge(
            app_url="http://example.com",
            page_taxonomy=[{"url": "/", "type": "landing"}],
        )
        d = knowledge.to_dict()
        assert d["app_url"] == "http://example.com"
        assert len(d["page_taxonomy"]) == 1
        assert d["user_workflows"] == []

    def test_from_dict(self):
        data = {
            "app_url": "http://example.com",
            "page_taxonomy": [{"url": "/", "type": "landing"}],
            "user_workflows": [],
            "component_inventory": [],
            "data_model": [],
            "business_rules": [],
            "state_transitions": [],
        }
        knowledge = AppKnowledge.from_dict(data)
        assert knowledge.app_url == "http://example.com"
        assert len(knowledge.page_taxonomy) == 1

    def test_from_dict_defaults(self):
        knowledge = AppKnowledge.from_dict({})
        assert knowledge.app_url == ""
        assert knowledge.page_taxonomy == []


class TestAppKnowledgeAgent:

    @patch("src.core.config.get_settings")
    def test_system_prompt(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        prompt = agent._get_system_prompt()
        assert "web-application architect" in prompt
        assert "page classification" in prompt
        assert "JSON" in prompt

    @patch("src.core.config.get_settings")
    async def test_analyze_returns_page_taxonomy(self, mock_settings):
        """analyze() classifies pages and returns them in page_taxonomy."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        discovery = _sample_discovery()
        knowledge = await agent.analyze(discovery)

        assert isinstance(knowledge, AppKnowledge)
        assert knowledge.app_url == "http://localhost:3000"
        assert len(knowledge.page_taxonomy) == 2
        assert knowledge.page_taxonomy[0]["type"] == "auth"
        assert knowledge.page_taxonomy[1]["type"] == "dashboard"

    @patch("src.core.config.get_settings")
    async def test_analyze_generates_user_workflows(self, mock_settings):
        """analyze() produces user workflows for multiple personas."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        discovery = _sample_discovery()
        knowledge = await agent.analyze(discovery)

        assert len(knowledge.user_workflows) == 2
        personas = {w["persona"] for w in knowledge.user_workflows}
        assert "new_user" in personas
        assert "returning_user" in personas
        assert knowledge.user_workflows[0]["steps"]

    @patch("src.core.config.get_settings")
    async def test_analyze_extracts_components(self, mock_settings):
        """analyze() catalogs reusable UI components."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        discovery = _sample_discovery()
        knowledge = await agent.analyze(discovery)

        assert len(knowledge.component_inventory) == 2
        types = {c["type"] for c in knowledge.component_inventory}
        assert "nav" in types
        assert "modal" in types

    @patch("src.core.config.get_settings")
    async def test_execute_populates_state(self, mock_settings):
        """execute() stores AppKnowledge dict into state['app_knowledge']."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        state = {"discovery": _sample_discovery()}
        updated = await agent.execute(state)

        assert "app_knowledge" in updated
        assert updated["app_knowledge"]["app_url"] == "http://localhost:3000"
        assert isinstance(updated["app_knowledge"]["page_taxonomy"], list)
        assert isinstance(updated["app_knowledge"]["user_workflows"], list)

    @patch("src.core.config.get_settings")
    async def test_execute_error_when_discovery_missing(self, mock_settings):
        """execute() sets error in state when discovery is not present."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        state = await agent.execute({})

        assert "error" in state
        assert "discovery" in state["error"]

    @patch("src.core.config.get_settings")
    async def test_analyze_empty_discovery(self, mock_settings):
        """analyze() returns empty AppKnowledge when discovery has no pages."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        discovery = {"app_url": "http://localhost:3000", "pages": [], "flows": []}
        knowledge = await agent.analyze(discovery)

        assert knowledge.app_url == "http://localhost:3000"
        assert knowledge.page_taxonomy == []
        assert knowledge.user_workflows == []
        assert knowledge.component_inventory == []

    @patch("src.core.config.get_settings")
    async def test_analyze_infers_data_model(self, mock_settings):
        """analyze() infers entities from forms."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        discovery = _sample_discovery()
        knowledge = await agent.analyze(discovery)

        assert len(knowledge.data_model) == 1
        assert knowledge.data_model[0]["entity"] == "User"
        assert "email" in knowledge.data_model[0]["fields"]

    @patch("src.core.config.get_settings")
    async def test_analyze_detects_business_rules(self, mock_settings):
        """analyze() identifies business validation rules."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        discovery = _sample_discovery()
        knowledge = await agent.analyze(discovery)

        assert len(knowledge.business_rules) == 2
        rule_types = {r["type"] for r in knowledge.business_rules}
        assert "validation" in rule_types

    @patch("src.core.config.get_settings")
    async def test_analyze_extracts_state_transitions(self, mock_settings):
        """analyze() maps state transitions from pages and flows."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        agent = AppKnowledgeAgent()
        agent.ai.complete = _make_content_routing_mock()

        discovery = _sample_discovery()
        knowledge = await agent.analyze(discovery)

        assert len(knowledge.state_transitions) == 1
        t = knowledge.state_transitions[0]
        assert t["from_state"] == "logged_out"
        assert t["to_state"] == "logged_in"
