"""Smoke tests for the MCP server — verifies health and tool endpoints in-process."""

import pytest
import httpx

from src.mcp.server import app


@pytest.mark.asyncio
async def test_health_endpoint():
    """GET /health returns 200 with status ok."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"


@pytest.mark.asyncio
async def test_mcp_tools_list():
    """POST /mcp with tools/list returns exactly 6 tool definitions."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "method": "tools/list", "id": 1},
        )

    assert resp.status_code == 200
    body = resp.json()
    tools = body["tools"]
    assert len(tools) == 6

    tool_names = {t["name"] for t in tools}
    assert tool_names == {
        "skopaq_discover",
        "skopaq_generate",
        "skopaq_export",
        "skopaq_run",
        "skopaq_status",
        "skopaq_heal",
    }


@pytest.mark.asyncio
async def test_mcp_invalid_method():
    """POST /mcp with an unknown method returns 400 with error message."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        resp = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "method": "bogus/method", "id": 99},
        )

    assert resp.status_code == 400
    body = resp.json()
    assert "error" in body
    assert "bogus/method" in body["error"]
