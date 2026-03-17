"""Shared test fixtures for the Skopaq test suite."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# LiteLLM mocks
# ---------------------------------------------------------------------------

@pytest.fixture()
def mock_litellm():
    """Mock litellm.acompletion for agent tests."""
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"test": true}'))]
    mock_response.usage = MagicMock(prompt_tokens=50, completion_tokens=25)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock:
        yield mock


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
