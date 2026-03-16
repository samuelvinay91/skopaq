"""Shared test fixtures for the Skopaq test suite."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest


# ---------------------------------------------------------------------------
# Anthropic client mocks
# ---------------------------------------------------------------------------

@pytest.fixture()
def mock_anthropic_client():
    """Synchronous Anthropic client mock.

    Returns a MagicMock whose ``.messages.create()`` returns a response
    with ``.content[0].text`` and ``.usage`` attributes.
    """
    client = MagicMock()

    content_block = MagicMock()
    content_block.text = "mock response text"

    usage = MagicMock()
    usage.input_tokens = 100
    usage.output_tokens = 50

    response = MagicMock()
    response.content = [content_block]
    response.usage = usage

    client.messages.create.return_value = response
    return client


@pytest.fixture()
def mock_async_anthropic_client():
    """Asynchronous Anthropic client mock.

    Returns an AsyncMock whose ``.messages.create()`` returns a response
    with ``.content[0].text`` and ``.usage`` attributes.
    """
    client = AsyncMock()

    content_block = MagicMock()
    content_block.text = "mock response text"

    usage = MagicMock()
    usage.input_tokens = 100
    usage.output_tokens = 50

    response = MagicMock()
    response.content = [content_block]
    response.usage = usage

    client.messages.create.return_value = response
    return client


# ---------------------------------------------------------------------------
# Sample test specifications
# ---------------------------------------------------------------------------

@pytest.fixture()
def sample_test_spec() -> dict:
    """Sample UI test spec — Login Flow Test with 4 steps and 2 assertions."""
    return {
        "name": "Login Flow Test",
        "description": "Verify user can log in with valid credentials",
        "url": "http://localhost:3000/login",
        "steps": [
            {"action": "navigate", "target": "http://localhost:3000/login"},
            {"action": "fill", "selector": "#email", "value": "user@example.com"},
            {"action": "fill", "selector": "#password", "value": "password123"},
            {"action": "click", "selector": "button[type='submit']"},
        ],
        "assertions": [
            {"type": "url_contains", "value": "/dashboard"},
            {"type": "element_visible", "selector": "[data-testid='welcome-message']"},
        ],
    }


@pytest.fixture()
def sample_api_test_spec() -> dict:
    """Sample API test spec — User API Test."""
    return {
        "name": "User API Test",
        "description": "Verify user CRUD operations via REST API",
        "base_url": "http://localhost:8000/api/v1",
        "requests": [
            {
                "method": "POST",
                "path": "/users",
                "headers": {"Content-Type": "application/json"},
                "body": {"name": "Test User", "email": "test@example.com"},
                "expected_status": 201,
            },
            {
                "method": "GET",
                "path": "/users/{id}",
                "expected_status": 200,
            },
        ],
    }


# ---------------------------------------------------------------------------
# Playwright page mock
# ---------------------------------------------------------------------------

@pytest.fixture()
def mock_playwright_page():
    """AsyncMock Playwright page with common navigation/interaction methods."""
    page = AsyncMock()

    page.goto = AsyncMock(return_value=None)
    page.click = AsyncMock(return_value=None)
    page.fill = AsyncMock(return_value=None)
    page.screenshot = AsyncMock(return_value=b"fake-screenshot-bytes")
    page.wait_for_selector = AsyncMock(return_value=AsyncMock())
    page.wait_for_load_state = AsyncMock(return_value=None)
    page.evaluate = AsyncMock(return_value=None)
    page.query_selector = AsyncMock(return_value=AsyncMock())
    page.query_selector_all = AsyncMock(return_value=[])
    page.title = AsyncMock(return_value="Test Page")
    page.url = "http://localhost:3000"
    page.content = AsyncMock(return_value="<html><body>Test</body></html>")
    page.close = AsyncMock(return_value=None)

    return page
