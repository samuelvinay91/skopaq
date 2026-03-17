"""Tests for APITesterAgent — HTTP execution, assertions, and variable chaining."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from src.agents.api_tester import APITesterAgent
from src.storage.models import TestAssertion, TestResult, TestSpec, TestStatus, TestStep


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_response(
    status_code: int = 200,
    json_body: dict | list | None = None,
    text: str = "",
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    """Build a fake ``httpx.Response``."""
    resp_headers = headers or {"content-type": "application/json"}
    if json_body is not None:
        import json

        content = json.dumps(json_body).encode()
    else:
        content = text.encode()
    return httpx.Response(
        status_code=status_code,
        content=content,
        headers=resp_headers,
        request=httpx.Request("GET", "http://test"),
    )


def _make_agent() -> APITesterAgent:
    """Create an APITesterAgent with mocked settings."""
    with patch("src.core.config.get_settings") as mock_settings:
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"
        mock_settings.return_value.fast_model = "claude-sonnet-4-5"
        mock_settings.return_value.premium_model = "claude-sonnet-4-5"
        mock_settings.return_value.budget_limit = 5.0
        return APITesterAgent()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_api_get_request():
    """GET returning 200 with JSON body results in PASSED."""
    agent = _make_agent()

    spec = TestSpec(
        name="Get users",
        steps=[TestStep(action="get", target="/api/users")],
        assertions=[TestAssertion(type="status_code", expected="200")],
    )

    mock_resp = _mock_response(200, json_body=[{"id": 1, "name": "Ada"}])

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_resp):
        result = await agent.run_test(spec, base_url="http://localhost:3000")

    assert isinstance(result, TestResult)
    assert result.status == TestStatus.PASSED
    assert result.error_message is None
    assert result.steps_passed == 1
    assert result.steps_failed == 0


async def test_api_post_request():
    """POST with body sends the correct method and returns PASSED on 201."""
    agent = _make_agent()

    # Use execute() with raw dict steps so expected_status=201 is preserved.
    state = {
        "test_specs": [
            {
                "name": "Create user",
                "steps": [
                    {
                        "action": "post",
                        "target": "/api/users",
                        "value": '{"name": "Grace"}',
                        "expected_status": 201,
                    }
                ],
                "assertions": [{"type": "status_code", "expected": "201"}],
            }
        ],
        "app_url": "http://localhost:3000",
    }

    mock_resp = _mock_response(201, json_body={"id": 42, "name": "Grace"})

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp) as m:
        updated = await agent.execute(state)

    results = updated["test_results"]
    assert len(results) == 1
    assert results[0].status == TestStatus.PASSED

    # Verify the POST was called with the right URL and body
    m.assert_awaited_once()
    call_args = m.call_args
    assert call_args[0][0] == "http://localhost:3000/api/users"
    assert call_args[1]["json"] == {"name": "Grace"}


async def test_api_failed_assertion():
    """Status code mismatch detected by assertion results in FAILED."""
    agent = _make_agent()

    # Server returns 404 — the step allows any status (expected_status matches),
    # but the *assertion* expects 200 which should fail.
    state = {
        "test_specs": [
            {
                "name": "Get missing page",
                "steps": [
                    {
                        "action": "get",
                        "target": "/api/missing",
                        "expected_status": 404,  # step passes (404 == 404)
                    }
                ],
                "assertions": [{"type": "status_code", "expected": "200"}],
            }
        ],
        "app_url": "http://localhost:3000",
    }

    mock_resp = _mock_response(404, json_body={"error": "not found"})

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_resp):
        updated = await agent.execute(state)

    results = updated["test_results"]
    assert len(results) == 1
    assert results[0].status == TestStatus.FAILED
    assert results[0].error_message is not None
    assert "Assertion failed" in results[0].error_message


async def test_api_variable_extraction():
    """Extract a value from response and use it in the next request."""
    agent = _make_agent()

    state = {
        "test_specs": [
            {
                "name": "Create then fetch user",
                "steps": [
                    {
                        "action": "post",
                        "target": "/api/users",
                        "value": '{"name": "Ada"}',
                        "expected_status": 201,
                        "extract": {"user_id": "$.id"},
                    },
                    {
                        "action": "get",
                        "target": "/api/users/{{user_id}}",
                        "expected_status": 200,
                    },
                ],
                "assertions": [{"type": "status_code", "expected": "200"}],
            }
        ],
        "app_url": "http://localhost:3000",
    }

    create_resp = _mock_response(201, json_body={"id": 99, "name": "Ada"})
    fetch_resp = _mock_response(200, json_body={"id": 99, "name": "Ada"})

    with (
        patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=create_resp),
        patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=fetch_resp) as gm,
    ):
        updated = await agent.execute(state)

    results = updated["test_results"]
    assert len(results) == 1
    assert results[0].status == TestStatus.PASSED

    # Verify GET was called with the extracted user_id in the URL
    gm.assert_awaited_once()
    get_url = gm.call_args[0][0]
    assert "/api/users/99" in get_url


async def test_api_response_contains():
    """Verify response_contains assertion checks body content."""
    agent = _make_agent()

    spec = TestSpec(
        name="Check user name in response",
        steps=[TestStep(action="get", target="/api/users/1")],
        assertions=[TestAssertion(type="response_contains", expected="Ada")],
    )

    mock_resp = _mock_response(200, json_body={"id": 1, "name": "Ada Lovelace"})

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_resp):
        result = await agent.run_test(spec, base_url="http://localhost:3000")

    assert result.status == TestStatus.PASSED


async def test_api_response_contains_fails():
    """response_contains assertion fails when expected string is absent."""
    agent = _make_agent()

    spec = TestSpec(
        name="Check missing name",
        steps=[TestStep(action="get", target="/api/users/1")],
        assertions=[TestAssertion(type="response_contains", expected="NONEXISTENT")],
    )

    mock_resp = _mock_response(200, json_body={"id": 1, "name": "Ada"})

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock, return_value=mock_resp):
        result = await agent.run_test(spec, base_url="http://localhost:3000")

    assert result.status == TestStatus.FAILED
    assert "Assertion failed" in result.error_message
