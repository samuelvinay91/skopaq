"""Tests for MCP server HTTP endpoints."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest
from starlette.testclient import TestClient

from src.mcp.server import app, _get_tools


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_tools_singleton():
    """Reset the global SkopaqTools singleton between tests."""
    import src.mcp.server as srv

    srv._tools_instance = None
    yield
    srv._tools_instance = None


@pytest.fixture()
def client():
    return TestClient(app)


# ---------------------------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------------------------


class TestHealth:
    def test_health(self, client: TestClient):
        r = client.get("/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "ok"
        assert body["service"] == "skopaq"


# ---------------------------------------------------------------------------
# tools/list
# ---------------------------------------------------------------------------


class TestToolsList:
    def test_tools_list(self, client: TestClient):
        r = client.post("/mcp", json={"method": "tools/list", "params": {}})
        assert r.status_code == 200
        tools = r.json()["tools"]
        assert len(tools) == 6

        names = [t["name"] for t in tools]
        assert "skopaq_discover" in names
        assert "skopaq_generate" in names
        assert "skopaq_export" in names
        assert "skopaq_run" in names
        assert "skopaq_status" in names
        assert "skopaq_heal" in names

    def test_tools_have_input_schema(self, client: TestClient):
        r = client.post("/mcp", json={"method": "tools/list", "params": {}})
        tools = r.json()["tools"]
        for tool in tools:
            assert "inputSchema" in tool
            assert tool["inputSchema"]["type"] == "object"

    def test_discover_requires_url(self, client: TestClient):
        r = client.post("/mcp", json={"method": "tools/list", "params": {}})
        tools = r.json()["tools"]
        discover = next(t for t in tools if t["name"] == "skopaq_discover")
        assert "url" in discover["inputSchema"]["required"]


# ---------------------------------------------------------------------------
# tools/call
# ---------------------------------------------------------------------------


class TestToolsCall:
    def test_call_status_no_runs(self, client: TestClient):
        """Calling skopaq_status with no prior runs returns no_runs."""
        with patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value.anthropic_api_key = "sk-ant-test"
            mock_settings.return_value.model = "claude-sonnet-4-5"
            mock_settings.return_value.fast_model = "claude-sonnet-4-5"
            mock_settings.return_value.premium_model = "claude-sonnet-4-5"
            mock_settings.return_value.budget_limit = 5.0
            mock_settings.return_value.mcp_api_key = None

            r = client.post("/mcp", json={
                "method": "tools/call",
                "params": {"name": "skopaq_status", "arguments": {}},
            })

        assert r.status_code == 200
        body = r.json()
        content = body["content"]
        assert len(content) == 1
        assert content[0]["type"] == "text"
        data = json.loads(content[0]["text"])
        assert data["status"] == "no_runs"

    def test_call_unknown_tool(self, client: TestClient):
        """Calling an unknown tool returns a 400 error."""
        with patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value.anthropic_api_key = "sk-ant-test"
            mock_settings.return_value.model = "claude-sonnet-4-5"
            mock_settings.return_value.fast_model = "claude-sonnet-4-5"
            mock_settings.return_value.premium_model = "claude-sonnet-4-5"
            mock_settings.return_value.budget_limit = 5.0
            mock_settings.return_value.mcp_api_key = None

            r = client.post("/mcp", json={
                "method": "tools/call",
                "params": {"name": "nonexistent_tool", "arguments": {}},
            })

        assert r.status_code == 400

    def test_call_export(self, client: TestClient):
        """Calling skopaq_export with real ExportEngine produces code."""
        with patch("src.core.config.get_settings") as mock_settings:
            mock_settings.return_value.anthropic_api_key = "sk-ant-test"
            mock_settings.return_value.model = "claude-sonnet-4-5"
            mock_settings.return_value.fast_model = "claude-sonnet-4-5"
            mock_settings.return_value.premium_model = "claude-sonnet-4-5"
            mock_settings.return_value.budget_limit = 5.0
            mock_settings.return_value.mcp_api_key = None

            specs = [{
                "id": "t1",
                "name": "Test",
                "steps": [{"action": "goto", "target": "/"}],
                "assertions": [],
            }]

            r = client.post("/mcp", json={
                "method": "tools/call",
                "params": {
                    "name": "skopaq_export",
                    "arguments": {"specs": specs, "language": "python", "framework": "playwright"},
                },
            })

        assert r.status_code == 200
        body = r.json()
        data = json.loads(body["content"][0]["text"])
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["success"] is True
        assert "page.goto" in data[0]["code"]


# ---------------------------------------------------------------------------
# Unknown method
# ---------------------------------------------------------------------------


class TestUnknownMethod:
    def test_unknown_method(self, client: TestClient):
        r = client.post("/mcp", json={"method": "unknown/method", "params": {}})
        assert r.status_code == 400
        assert "error" in r.json()


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


class TestMCPAuth:
    def test_auth_rejects_no_key(self, client: TestClient):
        """When MCP_API_KEY is set, requests without auth get 401."""
        with patch("src.mcp.server._get_mcp_api_key", return_value="secret-key"):
            r = client.post("/mcp", json={"method": "tools/list", "params": {}})
            assert r.status_code == 401

    def test_auth_accepts_valid_key(self, client: TestClient):
        """With correct Bearer token, request succeeds."""
        with patch("src.mcp.server._get_mcp_api_key", return_value="secret-key"):
            r = client.post(
                "/mcp",
                json={"method": "tools/list", "params": {}},
                headers={"Authorization": "Bearer secret-key"},
            )
            assert r.status_code == 200

    def test_auth_rejects_wrong_key(self, client: TestClient):
        """Wrong Bearer token gets 401."""
        with patch("src.mcp.server._get_mcp_api_key", return_value="secret-key"):
            r = client.post(
                "/mcp",
                json={"method": "tools/list", "params": {}},
                headers={"Authorization": "Bearer wrong-key"},
            )
            assert r.status_code == 401

    def test_no_auth_when_key_not_set(self, client: TestClient):
        """When no MCP_API_KEY is configured, all requests pass through."""
        with patch("src.mcp.server._get_mcp_api_key", return_value=None):
            r = client.post("/mcp", json={"method": "tools/list", "params": {}})
            assert r.status_code == 200
