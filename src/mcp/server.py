"""MCP server -- HTTP transport for Claude Code / Cursor integration."""
import json

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from src.mcp.tools import SkopaqTools

# ---------------------------------------------------------------------------
# Tool definitions (JSON Schema)
# ---------------------------------------------------------------------------

TOOL_DEFINITIONS = [
    {
        "name": "skopaq_discover",
        "description": "Crawl a web application and return discovered pages, flows, and test suggestions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL of the web application to crawl.",
                },
            },
            "required": ["url"],
        },
    },
    {
        "name": "skopaq_generate",
        "description": "Generate test specifications from previously discovered flows.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "discovery": {
                    "type": "object",
                    "description": "Discovery result from skopaq_discover (pages, flows, test_suggestions, app_url).",
                },
            },
            "required": ["discovery"],
        },
    },
    {
        "name": "skopaq_export",
        "description": "Export test specifications to executable framework code.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "specs": {
                    "type": "array",
                    "description": "List of test specification dicts to export.",
                    "items": {"type": "object"},
                },
                "framework": {
                    "type": "string",
                    "description": "Target test framework (e.g. playwright, selenium, playwright-ts, cypress, rod). Defaults to playwright.",
                },
                "language": {
                    "type": "string",
                    "description": "Target language (python, typescript, java, csharp, ruby, go). Defaults to python.",
                },
            },
            "required": ["specs"],
        },
    },
    {
        "name": "skopaq_run",
        "description": "Run the full pipeline: discover, generate, execute, and heal tests for a web application.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The URL of the web application to test.",
                },
                "framework": {
                    "type": "string",
                    "description": "Optional test framework override.",
                },
            },
            "required": ["url"],
        },
    },
    {
        "name": "skopaq_status",
        "description": "Return current test suite health from the last run.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "skopaq_heal",
        "description": "Re-heal failed tests from the last run.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "test_id": {
                    "type": "string",
                    "description": "Optional ID of a specific test to re-heal. Omit to heal all failed tests.",
                },
            },
        },
    },
]

# ---------------------------------------------------------------------------
# Tool dispatch
# ---------------------------------------------------------------------------

_tools_instance: SkopaqTools | None = None


def _get_tools() -> SkopaqTools:
    global _tools_instance
    if _tools_instance is None:
        _tools_instance = SkopaqTools()
    return _tools_instance


async def _dispatch(name: str, arguments: dict) -> dict | list:
    """Route a tool call to the matching SkopaqTools method."""
    tools = _get_tools()

    if name == "skopaq_discover":
        return await tools.discover(url=arguments["url"])
    elif name == "skopaq_generate":
        return await tools.generate(discovery=arguments["discovery"])
    elif name == "skopaq_export":
        return await tools.export(
            specs=arguments["specs"],
            framework=arguments.get("framework", "playwright"),
            language=arguments.get("language", "python"),
        )
    elif name == "skopaq_run":
        return await tools.run(
            url=arguments["url"],
            framework=arguments.get("framework"),
        )
    elif name == "skopaq_status":
        return await tools.status()
    elif name == "skopaq_heal":
        return await tools.heal(test_id=arguments.get("test_id"))
    else:
        raise ValueError(f"Unknown tool: {name}")


# ---------------------------------------------------------------------------
# Auth helper
# ---------------------------------------------------------------------------


def _get_mcp_api_key() -> str | None:
    """Get the configured MCP API key (None = no auth required)."""
    from src.core.config import get_settings

    return get_settings().mcp_api_key


# ---------------------------------------------------------------------------
# HTTP endpoints
# ---------------------------------------------------------------------------


async def health(request: Request) -> JSONResponse:
    """Health check endpoint."""
    return JSONResponse({"status": "ok", "service": "skopaq"})


async def mcp_handler(request: Request) -> JSONResponse:
    """Handle MCP JSON-RPC-style requests.

    Supported methods:
    - ``tools/list`` -- return available tool definitions
    - ``tools/call`` -- execute a tool and return the result
    """
    # Auth check
    api_key = _get_mcp_api_key()
    if api_key:
        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer ") or auth_header[7:] != api_key:
            return JSONResponse({"error": "Unauthorized"}, status_code=401)

    body = await request.json()
    method = body.get("method", "")
    params = body.get("params", {})

    if method == "tools/list":
        return JSONResponse({"tools": TOOL_DEFINITIONS})

    if method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments", {})
        try:
            result = await _dispatch(name, arguments)
            return JSONResponse({
                "content": [
                    {"type": "text", "text": json.dumps(result, default=str)},
                ],
            })
        except Exception as exc:
            return JSONResponse(
                {"content": [{"type": "text", "text": json.dumps({"error": str(exc)})}]},
                status_code=400,
            )

    return JSONResponse({"error": f"Unknown method: {method}"}, status_code=400)


# ---------------------------------------------------------------------------
# Starlette app
# ---------------------------------------------------------------------------

app = Starlette(
    routes=[
        Route("/health", health, methods=["GET"]),
        Route("/mcp", mcp_handler, methods=["POST"]),
    ],
)


def serve(host: str = "0.0.0.0", port: int = 8100) -> None:
    """Start the MCP server using uvicorn."""
    uvicorn.run(app, host=host, port=port)
