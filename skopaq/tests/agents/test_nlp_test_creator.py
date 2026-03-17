"""Tests for NLPTestCreator — plain-English to TestSpec conversion."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.nlp_test_creator import NLPTestCreator
from src.storage.models import TestSpec


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _single_spec_response() -> str:
    """Fake AI response for a single test spec."""
    return json.dumps({
        "id": "add-to-cart-test",
        "name": "Add item to cart",
        "description": "Verify that a user can add an item to the shopping cart",
        "steps": [
            {"action": "goto", "target": "/products"},
            {"action": "click", "target": "text=Add to Cart"},
            {"action": "click", "target": "[data-testid=cart-icon]"},
        ],
        "assertions": [
            {"type": "element_visible", "target": ".cart-item"},
            {"type": "text_contains", "target": ".cart-count", "expected": "1"},
        ],
        "tags": ["shopping", "cart"],
    })


def _signup_spec_response() -> str:
    """Fake AI response for a signup test spec."""
    return json.dumps({
        "id": "signup-flow",
        "name": "User signup",
        "description": "Verify new user can create an account",
        "steps": [
            {"action": "goto", "target": "/signup"},
            {"action": "fill", "target": "#email", "value": "new@user.com"},
            {"action": "fill", "target": "#password", "value": "Str0ng!Pass"},
            {"action": "click", "target": "text=Create Account"},
        ],
        "assertions": [
            {"type": "url_matches", "expected": "/welcome"},
        ],
        "tags": ["auth", "signup"],
    })


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestNLPTestCreator:

    @patch("src.core.config.get_settings")
    def test_system_prompt(self, mock_settings):
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        prompt = creator._get_system_prompt()
        assert "QA automation expert" in prompt
        assert "JSON" in prompt

    @patch("src.core.config.get_settings")
    async def test_create_from_description(self, mock_settings):
        """create() turns a plain-English description into a TestSpec."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        creator.ai.complete = AsyncMock(return_value=_single_spec_response())

        spec = await creator.create("Test that a user can add items to cart")

        assert isinstance(spec, TestSpec)
        assert spec.id == "add-to-cart-test"
        assert spec.name == "Add item to cart"
        assert len(spec.steps) == 3
        assert spec.steps[0].action == "goto"
        assert spec.steps[0].target == "/products"
        assert len(spec.assertions) == 2
        assert spec.assertions[0].type == "element_visible"
        assert "cart" in spec.tags

    @patch("src.core.config.get_settings")
    async def test_create_with_context_and_url(self, mock_settings):
        """create() passes context and app_url into the prompt."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        creator.ai.complete = AsyncMock(return_value=_single_spec_response())

        spec = await creator.create(
            "Test that a user can add items to cart",
            context="E-commerce app with /products and /cart pages",
            app_url="http://localhost:3000",
        )

        # Verify the prompt passed to AI includes the context and URL
        call_args = creator.ai.complete.call_args
        prompt_messages = call_args.kwargs.get("messages") or call_args[1].get("messages")
        prompt_text = prompt_messages[0]["content"]
        assert "E-commerce app" in prompt_text
        assert "http://localhost:3000" in prompt_text

        assert isinstance(spec, TestSpec)

    @patch("src.core.config.get_settings")
    async def test_create_multiple(self, mock_settings):
        """create_multiple() generates one spec per description."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        creator.ai.complete = AsyncMock(
            side_effect=[_single_spec_response(), _signup_spec_response()]
        )

        specs = await creator.create_multiple([
            "Test that a user can add items to cart",
            "Verify new user can create an account",
        ])

        assert len(specs) == 2
        assert all(isinstance(s, TestSpec) for s in specs)
        assert specs[0].id == "add-to-cart-test"
        assert specs[1].id == "signup-flow"

    @patch("src.core.config.get_settings")
    async def test_create_handles_markdown_fence(self, mock_settings):
        """JSON wrapped in markdown code fences is parsed correctly."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        fenced = "```json\n" + _single_spec_response() + "\n```"
        creator.ai.complete = AsyncMock(return_value=fenced)

        spec = await creator.create("Add items to cart")
        assert spec.id == "add-to-cart-test"

    @patch("src.core.config.get_settings")
    async def test_create_handles_invalid_json(self, mock_settings):
        """Unparseable AI output returns a minimal spec instead of crashing."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        creator.ai.complete = AsyncMock(return_value="I cannot generate JSON right now.")

        spec = await creator.create("Some test description")

        # Should return a fallback spec rather than raise
        assert isinstance(spec, TestSpec)
        assert spec.name == "Generated test"
        assert "Some test description" in spec.description

    @patch("src.core.config.get_settings")
    async def test_execute_with_single_description(self, mock_settings):
        """execute() reads state['description'] and writes state['test_specs']."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        creator.ai.complete = AsyncMock(return_value=_single_spec_response())

        state = {"description": "Test add to cart"}
        updated = await creator.execute(state)

        assert "test_specs" in updated
        assert len(updated["test_specs"]) == 1
        assert isinstance(updated["test_specs"][0], dict)
        assert updated["test_specs"][0]["id"] == "add-to-cart-test"

    @patch("src.core.config.get_settings")
    async def test_execute_with_multiple_descriptions(self, mock_settings):
        """execute() reads state['descriptions'] (plural) for batch mode."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        creator.ai.complete = AsyncMock(
            side_effect=[_single_spec_response(), _signup_spec_response()]
        )

        state = {"descriptions": ["Add to cart", "User signup"]}
        updated = await creator.execute(state)

        assert len(updated["test_specs"]) == 2

    @patch("src.core.config.get_settings")
    async def test_execute_error_without_description(self, mock_settings):
        """execute() sets error when no descriptions are provided."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        state = await creator.execute({})

        assert "error" in state
        assert "description" in state["error"].lower()

    @patch("src.core.config.get_settings")
    async def test_spec_to_dict_roundtrip(self, mock_settings):
        """Verify to_dict() produces all expected keys."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0

        creator = NLPTestCreator()
        creator.ai.complete = AsyncMock(return_value=_single_spec_response())

        spec = await creator.create("Add to cart test")
        d = spec.to_dict()

        for key in ("id", "name", "description", "steps", "assertions", "tags"):
            assert key in d, f"Missing key: {key}"

        # Steps have at least action and target
        assert d["steps"][0]["action"] == "goto"
        assert d["steps"][0]["target"] == "/products"
