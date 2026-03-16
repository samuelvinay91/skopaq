# Skopaq OSS — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Extract the autonomous E2E test automation pipeline from the Skopaq monorepo into a standalone open-source product at `skopaq/` directory, deployable via Docker Compose.

**Architecture:** Linear pipeline (Discover → Generate → Export → Execute → Heal → Report) with 6 core agents, direct Anthropic SDK, PostgreSQL storage, Redis cache, Cognee semantic memory, and MCP server as primary interface.

**Tech Stack:** Python 3.12, Anthropic SDK, Playwright, PostgreSQL (pgvector), Redis, Cognee + FalkorDB, FastAPI (MCP SSE), Click (CLI), Docker Compose.

---

## Phase 1: Scaffold & Core Infrastructure

### Task 1: Create repo structure and pyproject.toml

**Files:**
- Create: `skopaq/pyproject.toml`
- Create: `skopaq/src/__init__.py`
- Create: `skopaq/src/core/__init__.py`
- Create: `skopaq/src/agents/__init__.py`
- Create: `skopaq/src/export/__init__.py`
- Create: `skopaq/src/storage/__init__.py`
- Create: `skopaq/src/healing/__init__.py`
- Create: `skopaq/src/mcp/__init__.py`
- Create: `skopaq/tests/__init__.py`
- Create: `skopaq/tests/conftest.py`

**Step 1: Create directory skeleton**

```bash
mkdir -p skopaq/src/{core,agents,export,storage,healing,mcp}
mkdir -p skopaq/tests/{agents,export,core,storage,healing,mcp}
touch skopaq/src/__init__.py skopaq/src/core/__init__.py skopaq/src/agents/__init__.py
touch skopaq/src/export/__init__.py skopaq/src/storage/__init__.py
touch skopaq/src/healing/__init__.py skopaq/src/mcp/__init__.py
touch skopaq/tests/__init__.py
```

**Step 2: Write pyproject.toml**

```toml
[project]
name = "skopaq"
version = "0.1.0"
description = "Autonomous E2E test automation — discover, generate, execute, heal"
license = "AGPL-3.0-only"
requires-python = ">=3.12"
dependencies = [
    "anthropic>=0.75.0",
    "playwright>=1.48.0",
    "asyncpg>=0.29.0",
    "psycopg[binary]>=3.2.0",
    "redis>=5.0.0",
    "click>=8.1.0",
    "pydantic>=2.9.0",
    "pydantic-settings>=2.5.0",
    "structlog>=24.0.0",
    "httpx>=0.27.0",
    "jinja2>=3.1.0",
    "uvicorn>=0.30.0",
    "starlette>=0.40.0",
    "sse-starlette>=2.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.3.0",
    "pytest-asyncio>=0.24.0",
    "pytest-cov>=5.0.0",
    "pytest-mock>=3.14.0",
    "ruff>=0.7.0",
]

[project.scripts]
skopaq = "src.cli:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
asyncio_mode = "auto"
addopts = "-v --tb=short"

[tool.ruff]
line-length = 100
target-version = "py312"
```

**Step 3: Write tests/conftest.py with base fixtures**

```python
"""Shared test fixtures for Skopaq."""
import pytest
from unittest.mock import AsyncMock, MagicMock


@pytest.fixture
def mock_anthropic_client():
    """Mock Anthropic API client."""
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text='{"result": "test"}')]
    mock_response.usage = MagicMock(input_tokens=100, output_tokens=50)
    mock_client.messages.create.return_value = mock_response
    return mock_client


@pytest.fixture
def mock_async_anthropic_client():
    """Async mock Anthropic API client."""
    mock_client = AsyncMock()
    mock_response = MagicMock()
    mock_response.content = [MagicMock(text='{"result": "test"}')]
    mock_response.usage = MagicMock(input_tokens=100, output_tokens=50)
    mock_client.messages.create = AsyncMock(return_value=mock_response)
    return mock_client


@pytest.fixture
def sample_test_spec():
    """Standard UI test specification."""
    return {
        "id": "test-001",
        "name": "Login Flow Test",
        "description": "Verify user login flow",
        "steps": [
            {"action": "goto", "target": "/login", "value": None, "timeout": 5000},
            {"action": "fill", "target": "#email", "value": "test@example.com", "timeout": 5000},
            {"action": "fill", "target": "#password", "value": "password123", "timeout": 5000},
            {"action": "click", "target": "#submit-btn", "value": None, "timeout": 5000},
        ],
        "assertions": [
            {"type": "url_contains", "target": None, "expected": "/dashboard"},
            {"type": "element_visible", "target": ".welcome-message", "expected": None},
        ],
    }


@pytest.fixture
def sample_api_test_spec():
    """Standard API test specification."""
    return {
        "id": "api-test-001",
        "name": "User API Test",
        "type": "api",
        "steps": [
            {"action": "get", "target": "/api/users", "headers": {"Content-Type": "application/json"}},
        ],
        "assertions": [
            {"type": "status_code", "expected": "200"},
            {"type": "response_contains", "expected": "users"},
        ],
    }


@pytest.fixture
def mock_playwright_page():
    """Mock Playwright page."""
    page = AsyncMock()
    page.goto = AsyncMock()
    page.click = AsyncMock()
    page.fill = AsyncMock()
    page.wait_for_selector = AsyncMock()
    page.screenshot = AsyncMock(return_value=b"fake_screenshot")
    page.url = "http://localhost:3000/dashboard"
    page.title = AsyncMock(return_value="Dashboard")
    page.evaluate = AsyncMock()
    page.content = AsyncMock(return_value="<html></html>")
    return page
```

**Step 4: Verify pytest runs**

Run: `cd skopaq && pip install -e ".[dev]" && python -m pytest tests/ -v`
Expected: 0 tests collected, no errors

**Step 5: Commit**

```bash
git add skopaq/
git commit -m "feat(skopaq): scaffold repo structure and pyproject.toml"
```

---

### Task 2: Configuration and AI client

**Files:**
- Create: `skopaq/src/core/config.py`
- Create: `skopaq/src/core/ai_client.py`
- Test: `skopaq/tests/core/test_config.py`
- Test: `skopaq/tests/core/test_ai_client.py`

**Step 1: Write failing tests for config**

```python
# tests/core/test_config.py
from src.core.config import Settings


def test_settings_defaults():
    s = Settings(anthropic_api_key="sk-ant-test")
    assert s.model == "claude-sonnet-4-5"
    assert s.max_tokens == 4096
    assert s.database_url.startswith("postgresql://")


def test_settings_from_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("SKOPAQ_MODEL", "claude-haiku-4-5")
    s = Settings()
    assert s.anthropic_api_key == "sk-ant-test-key"
    assert s.model == "claude-haiku-4-5"
```

**Step 2: Run tests — verify they fail**

Run: `cd skopaq && python -m pytest tests/core/test_config.py -v`
Expected: FAIL — ImportError

**Step 3: Implement config**

```python
# src/core/config.py
"""Skopaq configuration — Anthropic-only, minimal settings."""
from functools import lru_cache
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """All configuration via environment variables."""

    # AI
    anthropic_api_key: str = Field(..., alias="ANTHROPIC_API_KEY")
    model: str = Field("claude-sonnet-4-5", alias="SKOPAQ_MODEL")
    max_tokens: int = Field(4096, alias="SKOPAQ_MAX_TOKENS")

    # Database
    database_url: str = Field(
        "postgresql://skopaq:skopaq@localhost:5432/skopaq",
        alias="DATABASE_URL",
    )

    # Redis
    redis_url: str = Field("redis://localhost:6379/0", alias="REDIS_URL")

    # Browser
    headless: bool = Field(True, alias="SKOPAQ_HEADLESS")
    browser_timeout_ms: int = Field(30000, alias="SKOPAQ_BROWSER_TIMEOUT")

    # Pipeline
    max_heal_attempts: int = Field(3, alias="SKOPAQ_MAX_HEAL_ATTEMPTS")
    max_pages_to_crawl: int = Field(20, alias="SKOPAQ_MAX_PAGES")

    model_config = {"env_prefix": "", "case_sensitive": False}


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

**Step 4: Write failing tests for AI client**

```python
# tests/core/test_ai_client.py
import pytest
from unittest.mock import patch, MagicMock
from src.core.ai_client import AIClient


def test_ai_client_init():
    client = AIClient(api_key="sk-ant-test")
    assert client.model == "claude-sonnet-4-5"


@pytest.mark.asyncio
async def test_ai_client_complete(mock_anthropic_client):
    with patch("src.core.ai_client.anthropic.Anthropic", return_value=mock_anthropic_client):
        client = AIClient(api_key="sk-ant-test")
        result = await client.complete(
            messages=[{"role": "user", "content": "Hello"}],
        )
        assert result is not None
        mock_anthropic_client.messages.create.assert_called_once()


@pytest.mark.asyncio
async def test_ai_client_complete_with_vision(mock_anthropic_client):
    with patch("src.core.ai_client.anthropic.Anthropic", return_value=mock_anthropic_client):
        client = AIClient(api_key="sk-ant-test")
        result = await client.complete(
            messages=[{"role": "user", "content": "Describe this page"}],
            images=[b"fake_screenshot_bytes"],
        )
        call_args = mock_anthropic_client.messages.create.call_args
        content = call_args[1]["messages"][0]["content"]
        assert any(block["type"] == "image" for block in content)
```

**Step 5: Implement AI client**

```python
# src/core/ai_client.py
"""Direct Anthropic SDK wrapper — single provider, no routing."""
import base64
import anthropic
import structlog

logger = structlog.get_logger()


class AIClient:
    """Simple Anthropic API client with vision support."""

    def __init__(self, api_key: str, model: str = "claude-sonnet-4-5"):
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    async def complete(
        self,
        messages: list[dict],
        *,
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
    ) -> str:
        """Send a completion request to Anthropic."""
        model = model or self.model
        kwargs: dict = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if system:
            kwargs["system"] = system

        # Inject images into the last user message
        if images:
            messages = self._inject_images(messages, images)

        kwargs["messages"] = messages

        response = self.client.messages.create(**kwargs)

        self.total_input_tokens += response.usage.input_tokens
        self.total_output_tokens += response.usage.output_tokens

        text = response.content[0].text
        logger.debug(
            "ai_complete",
            model=model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )
        return text

    def _inject_images(self, messages: list[dict], images: list[bytes]) -> list[dict]:
        """Add base64-encoded images to the last user message."""
        messages = [m.copy() for m in messages]
        last_user = None
        for i in range(len(messages) - 1, -1, -1):
            if messages[i]["role"] == "user":
                last_user = i
                break

        if last_user is None:
            return messages

        content = messages[last_user].get("content", "")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]

        for img in images:
            content.insert(0, {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/png",
                    "data": base64.b64encode(img).decode(),
                },
            })

        messages[last_user] = {**messages[last_user], "content": content}
        return messages

    @property
    def cost_summary(self) -> dict:
        return {
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
        }
```

**Step 6: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/core/ -v`
Expected: All PASS

**Step 7: Commit**

```bash
git add skopaq/src/core/ skopaq/tests/core/
git commit -m "feat(skopaq): add config and AI client (Anthropic-only)"
```

---

### Task 3: Database storage layer

**Files:**
- Create: `skopaq/src/storage/database.py`
- Create: `skopaq/src/storage/models.py`
- Test: `skopaq/tests/storage/test_database.py`
- Test: `skopaq/tests/storage/test_models.py`

**Step 1: Write data models**

```python
# src/storage/models.py
"""Core data models used across the pipeline."""
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import uuid4


class TestStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    HEALED = "healed"
    SKIPPED = "skipped"


@dataclass
class TestStep:
    action: str
    target: str
    value: str | None = None
    timeout: int = 5000

    def to_dict(self) -> dict:
        return {"action": self.action, "target": self.target, "value": self.value, "timeout": self.timeout}

    @classmethod
    def from_dict(cls, data: dict) -> "TestStep":
        return cls(action=data["action"], target=data["target"], value=data.get("value"), timeout=data.get("timeout", 5000))


@dataclass
class TestAssertion:
    type: str
    target: str | None = None
    expected: str | None = None

    def to_dict(self) -> dict:
        return {"type": self.type, "target": self.target, "expected": self.expected}

    @classmethod
    def from_dict(cls, data: dict) -> "TestAssertion":
        return cls(type=data["type"], target=data.get("target"), expected=data.get("expected"))


@dataclass
class TestSpec:
    id: str = field(default_factory=lambda: str(uuid4()))
    name: str = ""
    description: str = ""
    steps: list[TestStep] = field(default_factory=list)
    assertions: list[TestAssertion] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
            "assertions": [a.to_dict() for a in self.assertions],
            "tags": self.tags,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TestSpec":
        return cls(
            id=data.get("id", str(uuid4())),
            name=data.get("name", ""),
            description=data.get("description", ""),
            steps=[TestStep.from_dict(s) for s in data.get("steps", [])],
            assertions=[TestAssertion.from_dict(a) for a in data.get("assertions", [])],
            tags=data.get("tags", []),
        )


@dataclass
class TestResult:
    test_id: str
    status: TestStatus
    duration_seconds: float = 0.0
    error_message: str | None = None
    screenshot: bytes | None = None
    steps_passed: int = 0
    steps_failed: int = 0
    healed: bool = False
    created_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict:
        return {
            "test_id": self.test_id,
            "status": self.status.value,
            "duration_seconds": self.duration_seconds,
            "error_message": self.error_message,
            "steps_passed": self.steps_passed,
            "steps_failed": self.steps_failed,
            "healed": self.healed,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class DiscoveredPage:
    url: str
    title: str = ""
    elements: list[dict] = field(default_factory=list)
    forms: list[dict] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "url": self.url,
            "title": self.title,
            "elements": self.elements,
            "forms": self.forms,
            "links": self.links,
        }


@dataclass
class DiscoveryResult:
    pages: list[DiscoveredPage] = field(default_factory=list)
    flows: list[dict] = field(default_factory=list)
    test_suggestions: list[dict] = field(default_factory=list)
    app_url: str = ""
    total_pages_crawled: int = 0

    def to_dict(self) -> dict:
        return {
            "app_url": self.app_url,
            "total_pages_crawled": self.total_pages_crawled,
            "pages": [p.to_dict() for p in self.pages],
            "flows": self.flows,
            "test_suggestions": self.test_suggestions,
        }


@dataclass
class HealingRecord:
    test_id: str
    failure_type: str
    error_message: str
    fix_applied: str
    success: bool
    attempt: int = 1
    created_at: datetime = field(default_factory=datetime.utcnow)

    def to_dict(self) -> dict:
        return {
            "test_id": self.test_id,
            "failure_type": self.failure_type,
            "error_message": self.error_message,
            "fix_applied": self.fix_applied,
            "success": self.success,
            "attempt": self.attempt,
            "created_at": self.created_at.isoformat(),
        }


@dataclass
class PipelineRun:
    id: str = field(default_factory=lambda: str(uuid4()))
    app_url: str = ""
    status: str = "pending"
    discovery: DiscoveryResult | None = None
    test_specs: list[TestSpec] = field(default_factory=list)
    results: list[TestResult] = field(default_factory=list)
    healing_records: list[HealingRecord] = field(default_factory=list)
    started_at: datetime = field(default_factory=datetime.utcnow)
    completed_at: datetime | None = None

    @property
    def passed(self) -> int:
        return sum(1 for r in self.results if r.status == TestStatus.PASSED)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == TestStatus.FAILED)

    @property
    def healed(self) -> int:
        return sum(1 for r in self.results if r.healed)
```

**Step 2: Write model tests**

```python
# tests/storage/test_models.py
from src.storage.models import TestStep, TestSpec, TestResult, TestStatus, DiscoveredPage


def test_test_step_roundtrip():
    step = TestStep(action="click", target="#btn", value=None)
    d = step.to_dict()
    step2 = TestStep.from_dict(d)
    assert step2.action == "click"
    assert step2.target == "#btn"


def test_test_spec_from_dict(sample_test_spec):
    spec = TestSpec.from_dict(sample_test_spec)
    assert spec.name == "Login Flow Test"
    assert len(spec.steps) == 4
    assert len(spec.assertions) == 2
    assert spec.steps[0].action == "goto"


def test_test_result_to_dict():
    result = TestResult(test_id="t1", status=TestStatus.PASSED, duration_seconds=1.5, steps_passed=4)
    d = result.to_dict()
    assert d["status"] == "passed"
    assert d["steps_passed"] == 4


def test_pipeline_run_counts():
    from src.storage.models import PipelineRun
    run = PipelineRun(app_url="http://localhost:3000")
    run.results = [
        TestResult(test_id="t1", status=TestStatus.PASSED),
        TestResult(test_id="t2", status=TestStatus.FAILED),
        TestResult(test_id="t3", status=TestStatus.PASSED, healed=True),
    ]
    assert run.passed == 2
    assert run.failed == 1
    assert run.healed == 1
```

**Step 3: Write database adapter (async PostgreSQL)**

```python
# src/storage/database.py
"""PostgreSQL storage via asyncpg — replaces Supabase client."""
import json
import asyncpg
import structlog

logger = structlog.get_logger()


class Database:
    """Async PostgreSQL connection pool."""

    def __init__(self, database_url: str):
        self._url = database_url
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(self._url, min_size=2, max_size=10)
        logger.info("database_connected", url=self._url.split("@")[-1])

    async def disconnect(self) -> None:
        if self._pool:
            await self._pool.close()

    async def execute(self, query: str, *args) -> str:
        async with self._pool.acquire() as conn:
            return await conn.execute(query, *args)

    async def fetch(self, query: str, *args) -> list[asyncpg.Record]:
        async with self._pool.acquire() as conn:
            return await conn.fetch(query, *args)

    async def fetchrow(self, query: str, *args) -> asyncpg.Record | None:
        async with self._pool.acquire() as conn:
            return await conn.fetchrow(query, *args)

    async def fetchval(self, query: str, *args):
        async with self._pool.acquire() as conn:
            return await conn.fetchval(query, *args)

    async def save_run(self, run) -> None:
        """Persist a PipelineRun."""
        await self.execute(
            """INSERT INTO pipeline_runs (id, app_url, status, discovery, test_specs, results, healing_records, started_at, completed_at)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
               ON CONFLICT (id) DO UPDATE SET
                 status = EXCLUDED.status,
                 discovery = EXCLUDED.discovery,
                 test_specs = EXCLUDED.test_specs,
                 results = EXCLUDED.results,
                 healing_records = EXCLUDED.healing_records,
                 completed_at = EXCLUDED.completed_at""",
            run.id,
            run.app_url,
            run.status,
            json.dumps(run.discovery.to_dict() if run.discovery else None),
            json.dumps([s.to_dict() for s in run.test_specs]),
            json.dumps([r.to_dict() for r in run.results]),
            json.dumps([h.to_dict() for h in run.healing_records]),
            run.started_at,
            run.completed_at,
        )

    async def save_healing_pattern(self, pattern: dict) -> None:
        """Store a healing pattern for future lookups."""
        await self.execute(
            """INSERT INTO healing_patterns (failure_type, error_pattern, fix_type, fix_details, success_count)
               VALUES ($1, $2, $3, $4, 1)
               ON CONFLICT (failure_type, error_pattern) DO UPDATE SET
                 success_count = healing_patterns.success_count + 1""",
            pattern["failure_type"],
            pattern["error_pattern"],
            pattern["fix_type"],
            json.dumps(pattern.get("fix_details", {})),
        )

    async def find_healing_patterns(self, failure_type: str, error_msg: str, limit: int = 5) -> list[dict]:
        """Find past healing patterns by similarity."""
        rows = await self.fetch(
            """SELECT failure_type, error_pattern, fix_type, fix_details, success_count
               FROM healing_patterns
               WHERE failure_type = $1
               ORDER BY success_count DESC
               LIMIT $2""",
            failure_type,
            limit,
        )
        return [dict(r) for r in rows]

    async def init_schema(self) -> None:
        """Create tables if they don't exist."""
        await self.execute("""
            CREATE TABLE IF NOT EXISTS pipeline_runs (
                id TEXT PRIMARY KEY,
                app_url TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                discovery JSONB,
                test_specs JSONB DEFAULT '[]',
                results JSONB DEFAULT '[]',
                healing_records JSONB DEFAULT '[]',
                started_at TIMESTAMPTZ DEFAULT NOW(),
                completed_at TIMESTAMPTZ
            );

            CREATE TABLE IF NOT EXISTS healing_patterns (
                id SERIAL PRIMARY KEY,
                failure_type TEXT NOT NULL,
                error_pattern TEXT NOT NULL,
                fix_type TEXT NOT NULL,
                fix_details JSONB DEFAULT '{}',
                success_count INT DEFAULT 1,
                created_at TIMESTAMPTZ DEFAULT NOW(),
                UNIQUE (failure_type, error_pattern)
            );

            CREATE INDEX IF NOT EXISTS idx_runs_status ON pipeline_runs (status);
            CREATE INDEX IF NOT EXISTS idx_healing_type ON healing_patterns (failure_type);
        """)
```

**Step 4: Write database tests (unit — mocked)**

```python
# tests/storage/test_database.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.storage.database import Database


def test_database_init():
    db = Database("postgresql://localhost/test")
    assert db._pool is None


@pytest.mark.asyncio
async def test_database_connect():
    with patch("src.storage.database.asyncpg.create_pool", new_callable=AsyncMock) as mock_pool:
        db = Database("postgresql://localhost/test")
        await db.connect()
        mock_pool.assert_called_once()
        assert db._pool is not None
```

**Step 5: Run all tests**

Run: `cd skopaq && python -m pytest tests/ -v`
Expected: All PASS

**Step 6: Commit**

```bash
git add skopaq/src/storage/ skopaq/tests/storage/
git commit -m "feat(skopaq): add data models and PostgreSQL storage layer"
```

---

## Phase 2: Extract Agents

### Task 4: BaseAgent with simplified _call_ai

**Files:**
- Create: `skopaq/src/agents/base.py`
- Test: `skopaq/tests/agents/test_base.py`

**Step 1: Write failing tests**

```python
# tests/agents/test_base.py
import pytest
from unittest.mock import patch, AsyncMock
from src.agents.base import BaseAgent


class ConcreteAgent(BaseAgent):
    def _get_system_prompt(self) -> str:
        return "You are a test agent."

    async def execute(self, state: dict) -> dict:
        response = await self._call_ai(
            messages=[{"role": "user", "content": "test"}],
        )
        state["result"] = response
        return state


def test_agent_has_system_prompt():
    agent = ConcreteAgent.__new__(ConcreteAgent)
    assert "test agent" in agent._get_system_prompt()


@pytest.mark.asyncio
async def test_agent_call_ai(mock_anthropic_client):
    with patch("src.agents.base.AIClient") as MockAI:
        mock_instance = AsyncMock()
        mock_instance.complete = AsyncMock(return_value='{"answer": "42"}')
        MockAI.return_value = mock_instance

        agent = ConcreteAgent(api_key="sk-ant-test")
        state = await agent.execute({})
        assert state["result"] == '{"answer": "42"}'
```

**Step 2: Implement BaseAgent**

```python
# src/agents/base.py
"""Base agent class — simplified from monorepo BaseAgent."""
from abc import ABC, abstractmethod
import structlog
from src.core.ai_client import AIClient

logger = structlog.get_logger()


class BaseAgent(ABC):
    """Abstract base for all Skopaq agents."""

    def __init__(self, api_key: str | None = None, model: str | None = None):
        from src.core.config import get_settings
        settings = get_settings()
        self.ai = AIClient(
            api_key=api_key or settings.anthropic_api_key,
            model=model or settings.model,
        )
        self.logger = logger.bind(agent=self.__class__.__name__)

    @abstractmethod
    def _get_system_prompt(self) -> str:
        """Return the system prompt for this agent."""

    @abstractmethod
    async def execute(self, state: dict) -> dict:
        """Execute agent logic, return updated state."""

    async def _call_ai(
        self,
        messages: list[dict],
        *,
        system: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
    ) -> str:
        """Unified AI call — wraps AIClient."""
        system = system or self._get_system_prompt()
        return await self.ai.complete(
            messages=messages,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            images=images,
            json_mode=json_mode,
        )
```

**Step 3: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/agents/test_base.py -v`

**Step 4: Commit**

```bash
git add skopaq/src/agents/base.py skopaq/tests/agents/test_base.py
git commit -m "feat(skopaq): add BaseAgent with simplified _call_ai"
```

---

### Task 5: Extract AutoDiscoveryAgent

**Files:**
- Create: `skopaq/src/agents/auto_discovery.py`
- Test: `skopaq/tests/agents/test_auto_discovery.py`
- Reference: `src/agents/auto_discovery.py` (monorepo — 797 lines)

**Step 1: Write failing tests**

```python
# tests/agents/test_auto_discovery.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.agents.auto_discovery import AutoDiscoveryAgent
from src.storage.models import DiscoveryResult


@pytest.mark.asyncio
async def test_discover_returns_result():
    with patch("src.agents.auto_discovery.async_playwright") as mock_pw:
        # Mock browser
        mock_page = AsyncMock()
        mock_page.url = "http://localhost:3000"
        mock_page.title = AsyncMock(return_value="Test App")
        mock_page.content = AsyncMock(return_value="<html><body><a href='/about'>About</a></body></html>")
        mock_page.screenshot = AsyncMock(return_value=b"screenshot")
        mock_page.evaluate = AsyncMock(return_value=[])
        mock_page.goto = AsyncMock()
        mock_page.wait_for_load_state = AsyncMock()

        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)

        pw_instance = AsyncMock()
        pw_instance.chromium.launch = AsyncMock(return_value=mock_browser)
        mock_pw.return_value.__aenter__ = AsyncMock(return_value=pw_instance)

        with patch.object(AutoDiscoveryAgent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"elements": [], "forms": [], "flows": []}'

            agent = AutoDiscoveryAgent(api_key="sk-ant-test")
            result = await agent.discover("http://localhost:3000")

            assert isinstance(result, DiscoveryResult)
            assert result.app_url == "http://localhost:3000"
```

**Step 2: Implement — extract and simplify from monorepo**

Extract `src/agents/auto_discovery.py` from monorepo, replacing:
- `ModelRouter` calls → `self._call_ai()`
- `BrowserManager` → direct `playwright.async_api`
- Remove `AgentCapability` declarations
- Remove `get_enhanced_prompt()` dependency
- Use `DiscoveryResult` and `DiscoveredPage` from `src.storage.models`

The agent should:
1. Launch headless Playwright browser
2. Navigate to the target URL
3. Extract interactive elements via JS evaluation
4. Use Claude Vision to understand page structure
5. Follow links to discover more pages (up to `max_pages`)
6. Identify user flows (login, signup, CRUD, etc.)
7. Return `DiscoveryResult` with pages, flows, and test suggestions

**Step 3: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/agents/test_auto_discovery.py -v`

**Step 4: Commit**

```bash
git add skopaq/src/agents/auto_discovery.py skopaq/tests/agents/
git commit -m "feat(skopaq): extract AutoDiscoveryAgent with Playwright"
```

---

### Task 6: Extract TestPlannerAgent and NLPTestCreator

**Files:**
- Create: `skopaq/src/agents/test_planner.py`
- Create: `skopaq/src/agents/nlp_test_creator.py`
- Test: `skopaq/tests/agents/test_planner.py`
- Test: `skopaq/tests/agents/test_nlp_test_creator.py`
- Reference: `src/agents/test_planner.py` (584 lines), `src/agents/nlp_test_creator.py` (572 lines)

**Step 1: Write failing tests for TestPlanner**

```python
# tests/agents/test_planner.py
import pytest
from unittest.mock import AsyncMock, patch
from src.agents.test_planner import TestPlannerAgent
from src.storage.models import TestSpec


@pytest.mark.asyncio
async def test_planner_generates_specs():
    with patch.object(TestPlannerAgent, "_call_ai", new_callable=AsyncMock) as mock_ai:
        mock_ai.return_value = '''[{
            "name": "Login Test",
            "description": "Test login flow",
            "steps": [
                {"action": "goto", "target": "/login"},
                {"action": "fill", "target": "#email", "value": "test@test.com"},
                {"action": "click", "target": "#submit"}
            ],
            "assertions": [
                {"type": "url_contains", "expected": "/dashboard"}
            ]
        }]'''

        agent = TestPlannerAgent(api_key="sk-ant-test")
        discovery = {
            "pages": [{"url": "/login", "title": "Login", "elements": [], "forms": [{"action": "/login", "fields": ["email", "password"]}]}],
            "flows": [{"name": "login", "steps": ["fill email", "fill password", "click submit"]}],
        }
        specs = await agent.plan(discovery)
        assert len(specs) >= 1
        assert isinstance(specs[0], TestSpec)
        assert specs[0].name == "Login Test"
```

**Step 2: Write failing tests for NLPTestCreator**

```python
# tests/agents/test_nlp_test_creator.py
import pytest
from unittest.mock import AsyncMock, patch
from src.agents.nlp_test_creator import NLPTestCreator
from src.storage.models import TestSpec


@pytest.mark.asyncio
async def test_create_from_description():
    with patch.object(NLPTestCreator, "_call_ai", new_callable=AsyncMock) as mock_ai:
        mock_ai.return_value = '''{
            "name": "Add to cart test",
            "steps": [
                {"action": "goto", "target": "/products"},
                {"action": "click", "target": ".add-to-cart"}
            ],
            "assertions": [
                {"type": "element_visible", "target": ".cart-badge"}
            ]
        }'''

        creator = NLPTestCreator(api_key="sk-ant-test")
        spec = await creator.create("Test that a user can add a product to their cart")
        assert isinstance(spec, TestSpec)
        assert "cart" in spec.name.lower()
```

**Step 3: Implement — extract from monorepo**

Extract both agents, replacing:
- `ModelRouter` → `self._call_ai()`
- `get_model_id()` → removed (single model)
- `get_enhanced_prompt()` → inline system prompts
- Use `TestSpec`, `TestStep`, `TestAssertion` from `src.storage.models`

**Step 4: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/agents/test_planner.py tests/agents/test_nlp_test_creator.py -v`

**Step 5: Commit**

```bash
git add skopaq/src/agents/test_planner.py skopaq/src/agents/nlp_test_creator.py skopaq/tests/agents/
git commit -m "feat(skopaq): extract TestPlannerAgent and NLPTestCreator"
```

---

### Task 7: Extract Export Engine (self-contained)

**Files:**
- Copy: `src/export/` → `skopaq/src/export/` (entire directory — 1,851 lines, zero internal deps)
- Test: `skopaq/tests/export/test_engine.py`

**Step 1: Copy export module verbatim**

The export module has **zero dependencies on other src/ modules** — it is fully self-contained. Copy the entire directory:

```bash
cp -r src/export/* skopaq/src/export/
```

Then update any `from src.export.` imports to `from src.export.` (should be identical).

**Step 2: Write integration test**

```python
# tests/export/test_engine.py
import pytest
from src.export import ExportEngine, ExportConfig


def test_export_playwright_python():
    engine = ExportEngine()
    spec = {
        "id": "test-1",
        "name": "Login Test",
        "steps": [
            {"action": "goto", "target": "/login"},
            {"action": "fill", "target": "#email", "value": "test@test.com"},
            {"action": "click", "target": "#submit"},
        ],
        "assertions": [
            {"type": "url_contains", "expected": "/dashboard"},
        ],
    }
    config = ExportConfig(language="python", framework="playwright_python")
    result = engine.export(spec, config)
    assert result.success
    assert "playwright" in result.code.lower() or "async" in result.code
    assert result.file_extension in [".py"]


def test_export_typescript_playwright():
    engine = ExportEngine()
    spec = {"id": "t1", "name": "Test", "steps": [{"action": "goto", "target": "/"}], "assertions": []}
    config = ExportConfig(language="typescript", framework="playwright_typescript")
    result = engine.export(spec, config)
    assert result.success
    assert result.file_extension in [".ts"]


def test_export_batch():
    engine = ExportEngine()
    specs = [
        {"id": f"t{i}", "name": f"Test {i}", "steps": [{"action": "goto", "target": "/"}], "assertions": []}
        for i in range(3)
    ]
    config = ExportConfig(language="python", framework="playwright_python")
    results = engine.export_batch(specs, config)
    assert len(results) == 3
    assert all(r.success for r in results)


def test_supported_combinations():
    engine = ExportEngine()
    combos = engine.get_supported_combinations()
    assert "python" in combos
    assert "typescript" in combos
    assert len(combos) >= 6  # 6 languages
```

**Step 3: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/export/ -v`

**Step 4: Commit**

```bash
git add skopaq/src/export/ skopaq/tests/export/
git commit -m "feat(skopaq): extract export engine (7 templates, 6 languages)"
```

---

### Task 8: Extract UITesterAgent

**Files:**
- Create: `skopaq/src/agents/ui_tester.py`
- Test: `skopaq/tests/agents/test_ui_tester.py`
- Reference: `src/agents/ui_tester_v2.py` (566 lines)

**Step 1: Write failing tests**

```python
# tests/agents/test_ui_tester.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.agents.ui_tester import UITesterAgent
from src.storage.models import TestSpec, TestStep, TestAssertion, TestResult, TestStatus


@pytest.mark.asyncio
async def test_execute_passing_test():
    agent = UITesterAgent(api_key="sk-ant-test")

    spec = TestSpec(
        name="Simple nav test",
        steps=[TestStep(action="goto", target="http://localhost:3000")],
        assertions=[TestAssertion(type="url_contains", expected="localhost")],
    )

    with patch.object(agent, "_get_browser_page", new_callable=AsyncMock) as mock_page_fn:
        mock_page = AsyncMock()
        mock_page.url = "http://localhost:3000"
        mock_page.goto = AsyncMock()
        mock_page.screenshot = AsyncMock(return_value=b"screenshot")
        mock_page.close = AsyncMock()
        mock_page_fn.return_value = mock_page

        result = await agent.run_test(spec)
        assert isinstance(result, TestResult)
        assert result.status == TestStatus.PASSED
```

**Step 2: Implement — extract from ui_tester_v2**

Extract the agent, replacing:
- `BrowserPoolClient` → direct Playwright `async_playwright`
- Remove `AgentCapability` / A2A declarations
- Remove `get_enhanced_prompt()` dependency
- Use models from `src.storage.models`
- Keep vision fallback for screenshot verification

**Step 3: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/agents/test_ui_tester.py -v`

**Step 4: Commit**

```bash
git add skopaq/src/agents/ui_tester.py skopaq/tests/agents/test_ui_tester.py
git commit -m "feat(skopaq): extract UITesterAgent with Playwright"
```

---

### Task 9: Extract APITesterAgent

**Files:**
- Create: `skopaq/src/agents/api_tester.py`
- Test: `skopaq/tests/agents/test_api_tester.py`
- Reference: `src/agents/api_tester.py` (433 lines)

**Step 1: Write failing tests**

```python
# tests/agents/test_api_tester.py
import pytest
from unittest.mock import AsyncMock, patch
from src.agents.api_tester import APITesterAgent
from src.storage.models import TestSpec, TestStep, TestAssertion, TestResult, TestStatus


@pytest.mark.asyncio
async def test_api_get_request():
    agent = APITesterAgent(api_key="sk-ant-test")

    spec = TestSpec(
        name="GET users",
        steps=[TestStep(action="get", target="http://localhost:3000/api/users")],
        assertions=[
            TestAssertion(type="status_code", expected="200"),
            TestAssertion(type="response_contains", expected="users"),
        ],
    )

    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {"users": [{"id": 1, "name": "Alice"}]}
    mock_response.text = '{"users": [{"id": 1, "name": "Alice"}]}'
    mock_response.headers = {"content-type": "application/json"}
    mock_response.elapsed = type("", (), {"total_seconds": lambda self: 0.1})()

    with patch("src.agents.api_tester.httpx.AsyncClient") as MockClient:
        client_instance = AsyncMock()
        client_instance.request = AsyncMock(return_value=mock_response)
        client_instance.__aenter__ = AsyncMock(return_value=client_instance)
        client_instance.__aexit__ = AsyncMock()
        MockClient.return_value = client_instance

        result = await agent.run_test(spec)
        assert result.status == TestStatus.PASSED
```

**Step 2: Implement — extract from monorepo**

This agent is lightweight (433 lines, only depends on httpx). Extract with minimal changes:
- Replace `BaseAgent` import → use local `src.agents.base`
- Replace `TestSpec` import → use `src.storage.models`
- Remove `AgentCapability` / `get_enhanced_prompt()`

**Step 3: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/agents/test_api_tester.py -v`

**Step 4: Commit**

```bash
git add skopaq/src/agents/api_tester.py skopaq/tests/agents/test_api_tester.py
git commit -m "feat(skopaq): extract APITesterAgent with httpx"
```

---

### Task 10: Extract SelfHealerAgent (simplified)

**Files:**
- Create: `skopaq/src/agents/self_healer.py`
- Create: `skopaq/src/healing/pattern_store.py`
- Test: `skopaq/tests/agents/test_self_healer.py`
- Reference: `src/agents/self_healer.py` (monorepo)

**Step 1: Write pattern store tests**

```python
# tests/healing/test_pattern_store.py
import pytest
from src.healing.pattern_store import PatternStore


def test_pattern_store_in_memory():
    store = PatternStore()
    store.add_pattern(
        failure_type="selector_changed",
        error_pattern="#old-btn not found",
        fix="Updated selector to .new-btn",
    )
    patterns = store.find_patterns("selector_changed", "#old-btn not found")
    assert len(patterns) == 1
    assert "new-btn" in patterns[0]["fix"]
```

**Step 2: Implement pattern store**

```python
# src/healing/pattern_store.py
"""In-memory + DB healing pattern store — replaces Cognee for OSS."""
import structlog

logger = structlog.get_logger()


class PatternStore:
    """Simple pattern matching for self-healing (no Cognee dependency)."""

    def __init__(self, database=None):
        self._db = database
        self._cache: list[dict] = []

    def add_pattern(self, failure_type: str, error_pattern: str, fix: str) -> None:
        self._cache.append({
            "failure_type": failure_type,
            "error_pattern": error_pattern,
            "fix": fix,
        })

    def find_patterns(self, failure_type: str, error_msg: str, limit: int = 5) -> list[dict]:
        """Find matching patterns — exact type match, substring error match."""
        matches = []
        for p in self._cache:
            if p["failure_type"] == failure_type:
                # Simple substring similarity
                if p["error_pattern"] in error_msg or error_msg in p["error_pattern"]:
                    matches.append(p)
        return matches[:limit]

    async def load_from_db(self) -> None:
        """Load cached patterns from PostgreSQL."""
        if not self._db:
            return
        rows = await self._db.fetch(
            "SELECT failure_type, error_pattern, fix_type, fix_details FROM healing_patterns ORDER BY success_count DESC LIMIT 100"
        )
        for r in rows:
            self._cache.append({
                "failure_type": r["failure_type"],
                "error_pattern": r["error_pattern"],
                "fix": r.get("fix_details", ""),
            })

    async def persist(self, failure_type: str, error_pattern: str, fix: str) -> None:
        """Save pattern to DB for future sessions."""
        if not self._db:
            return
        await self._db.save_healing_pattern({
            "failure_type": failure_type,
            "error_pattern": error_pattern,
            "fix_type": failure_type,
            "fix_details": {"fix": fix},
        })
```

**Step 3: Write SelfHealer tests**

```python
# tests/agents/test_self_healer.py
import pytest
from unittest.mock import AsyncMock, patch
from src.agents.self_healer import SelfHealerAgent
from src.storage.models import TestSpec, TestStep, TestResult, TestStatus


@pytest.mark.asyncio
async def test_healer_diagnoses_selector_failure():
    with patch.object(SelfHealerAgent, "_call_ai", new_callable=AsyncMock) as mock_ai:
        mock_ai.return_value = '''{
            "failure_type": "selector_changed",
            "diagnosis": "Button selector #old-btn no longer exists",
            "fix": {
                "step_index": 2,
                "old_selector": "#old-btn",
                "new_selector": "button.submit",
                "confidence": 0.9
            }
        }'''

        agent = SelfHealerAgent(api_key="sk-ant-test")
        spec = TestSpec(
            name="Login",
            steps=[
                TestStep(action="goto", target="/login"),
                TestStep(action="fill", target="#email", value="test@test.com"),
                TestStep(action="click", target="#old-btn"),
            ],
        )
        failed_result = TestResult(
            test_id=spec.id,
            status=TestStatus.FAILED,
            error_message="Selector #old-btn not found",
        )

        healed_spec = await agent.heal(spec, failed_result)
        assert healed_spec is not None
        assert healed_spec.steps[2].target == "button.submit"
```

**Step 4: Implement SelfHealerAgent**

Extract from monorepo, replacing:
- Cognee → `PatternStore` (in-memory + PostgreSQL)
- `HybridRetriever` → removed
- `GitHubCodeAnalyzer` → removed (future enhancement)
- `SourceAnalyzer` → removed
- Keep: failure diagnosis via Claude, selector fix generation, retry logic

**Step 5: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/agents/test_self_healer.py tests/healing/ -v`

**Step 6: Commit**

```bash
git add skopaq/src/agents/self_healer.py skopaq/src/healing/ skopaq/tests/agents/test_self_healer.py skopaq/tests/healing/
git commit -m "feat(skopaq): extract SelfHealerAgent with PatternStore"
```

---

## Phase 3: Pipeline, MCP, CLI

### Task 11: Pipeline orchestrator

**Files:**
- Create: `skopaq/src/core/pipeline.py`
- Test: `skopaq/tests/core/test_pipeline.py`

**Step 1: Write failing tests**

```python
# tests/core/test_pipeline.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.core.pipeline import Pipeline
from src.storage.models import PipelineRun, DiscoveryResult, TestSpec, TestStep, TestResult, TestStatus


@pytest.mark.asyncio
async def test_pipeline_full_run():
    """Pipeline: discover → generate → execute → heal → report."""
    mock_discovery = DiscoveryResult(
        app_url="http://localhost:3000",
        pages=[],
        flows=[{"name": "login"}],
        total_pages_crawled=3,
    )
    mock_specs = [TestSpec(name="Login Test", steps=[TestStep(action="goto", target="/login")])]
    mock_result = TestResult(test_id=mock_specs[0].id, status=TestStatus.PASSED)

    with patch("src.core.pipeline.AutoDiscoveryAgent") as MockDiscovery, \
         patch("src.core.pipeline.TestPlannerAgent") as MockPlanner, \
         patch("src.core.pipeline.UITesterAgent") as MockUITester:

        MockDiscovery.return_value.discover = AsyncMock(return_value=mock_discovery)
        MockPlanner.return_value.plan = AsyncMock(return_value=mock_specs)
        MockUITester.return_value.run_test = AsyncMock(return_value=mock_result)

        pipeline = Pipeline(api_key="sk-ant-test")
        run = await pipeline.run("http://localhost:3000")

        assert isinstance(run, PipelineRun)
        assert run.status == "completed"
        assert run.passed >= 1
```

**Step 2: Implement pipeline**

```python
# src/core/pipeline.py
"""Linear pipeline orchestrator — Discover → Generate → Export → Execute → Heal → Report."""
import structlog
from datetime import datetime
from src.agents.auto_discovery import AutoDiscoveryAgent
from src.agents.test_planner import TestPlannerAgent
from src.agents.ui_tester import UITesterAgent
from src.agents.api_tester import APITesterAgent
from src.agents.self_healer import SelfHealerAgent
from src.storage.models import PipelineRun, TestResult, TestStatus

logger = structlog.get_logger()


class Pipeline:
    """Fixed-order pipeline: discover → plan → execute → heal."""

    def __init__(self, api_key: str | None = None, max_heal_attempts: int = 3):
        self.api_key = api_key
        self.max_heal_attempts = max_heal_attempts

    async def run(self, app_url: str, *, framework: str | None = None) -> PipelineRun:
        """Run the full pipeline against an app URL."""
        run = PipelineRun(app_url=app_url, status="running")
        logger.info("pipeline_start", app_url=app_url, run_id=run.id)

        try:
            # Stage 1: Discover
            logger.info("stage_discover", run_id=run.id)
            discovery_agent = AutoDiscoveryAgent(api_key=self.api_key)
            run.discovery = await discovery_agent.discover(app_url)

            # Stage 2: Generate test specs
            logger.info("stage_generate", run_id=run.id, flows=len(run.discovery.flows))
            planner = TestPlannerAgent(api_key=self.api_key)
            run.test_specs = await planner.plan(run.discovery.to_dict())

            # Stage 3: Execute tests
            logger.info("stage_execute", run_id=run.id, tests=len(run.test_specs))
            ui_tester = UITesterAgent(api_key=self.api_key)
            api_tester = APITesterAgent(api_key=self.api_key)

            for spec in run.test_specs:
                is_api = any(s.action in ("get", "post", "put", "delete", "patch") for s in spec.steps)
                tester = api_tester if is_api else ui_tester
                result = await tester.run_test(spec)
                run.results.append(result)

            # Stage 4: Heal failed tests (up to N attempts)
            failed = [r for r in run.results if r.status == TestStatus.FAILED]
            if failed:
                logger.info("stage_heal", run_id=run.id, failed=len(failed))
                healer = SelfHealerAgent(api_key=self.api_key)
                for result in failed:
                    spec = next((s for s in run.test_specs if s.id == result.test_id), None)
                    if not spec:
                        continue

                    for attempt in range(1, self.max_heal_attempts + 1):
                        healed_spec = await healer.heal(spec, result)
                        if healed_spec is None:
                            break

                        # Re-run the healed test
                        is_api = any(s.action in ("get", "post", "put", "delete", "patch") for s in healed_spec.steps)
                        tester = api_tester if is_api else ui_tester
                        new_result = await tester.run_test(healed_spec)

                        if new_result.status == TestStatus.PASSED:
                            new_result.healed = True
                            # Replace the failed result
                            idx = run.results.index(result)
                            run.results[idx] = new_result
                            # Update the spec
                            spec_idx = run.test_specs.index(spec)
                            run.test_specs[spec_idx] = healed_spec
                            break

            run.status = "completed"
            run.completed_at = datetime.utcnow()

        except Exception as e:
            logger.error("pipeline_failed", run_id=run.id, error=str(e))
            run.status = "failed"
            run.completed_at = datetime.utcnow()

        logger.info(
            "pipeline_complete",
            run_id=run.id,
            passed=run.passed,
            failed=run.failed,
            healed=run.healed,
        )
        return run
```

**Step 3: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/core/test_pipeline.py -v`

**Step 4: Commit**

```bash
git add skopaq/src/core/pipeline.py skopaq/tests/core/test_pipeline.py
git commit -m "feat(skopaq): add linear pipeline orchestrator"
```

---

### Task 12: MCP Server

**Files:**
- Create: `skopaq/src/mcp/server.py`
- Create: `skopaq/src/mcp/tools.py`
- Test: `skopaq/tests/mcp/test_tools.py`

**Step 1: Write failing tests for MCP tools**

```python
# tests/mcp/test_tools.py
import pytest
from unittest.mock import AsyncMock, patch
from src.mcp.tools import SkopaqTools


@pytest.mark.asyncio
async def test_discover_tool():
    with patch("src.mcp.tools.Pipeline") as MockPipeline:
        mock_pipeline = AsyncMock()
        mock_pipeline.run = AsyncMock(return_value=AsyncMock(
            to_dict=lambda: {"status": "completed"},
            status="completed",
        ))
        MockPipeline.return_value = mock_pipeline

        tools = SkopaqTools()
        result = await tools.discover(url="http://localhost:3000")
        assert result is not None
```

**Step 2: Implement MCP tools**

```python
# src/mcp/tools.py
"""MCP tool definitions for Skopaq."""
from src.core.pipeline import Pipeline
from src.export import ExportEngine, ExportConfig


class SkopaqTools:
    """Tool implementations called by MCP server."""

    def __init__(self, api_key: str | None = None):
        self.pipeline = Pipeline(api_key=api_key)
        self.export_engine = ExportEngine()
        self._last_run = None

    async def discover(self, url: str) -> dict:
        """Crawl app and return discovered flows."""
        from src.agents.auto_discovery import AutoDiscoveryAgent
        agent = AutoDiscoveryAgent(api_key=self.pipeline.api_key)
        result = await agent.discover(url)
        return result.to_dict()

    async def generate(self, discovery: dict) -> list[dict]:
        """Generate test specs from discovered flows."""
        from src.agents.test_planner import TestPlannerAgent
        planner = TestPlannerAgent(api_key=self.pipeline.api_key)
        specs = await planner.plan(discovery)
        return [s.to_dict() for s in specs]

    async def export(self, specs: list[dict], framework: str = "playwright_python", language: str = "python") -> list[dict]:
        """Export test specs to framework code."""
        config = ExportConfig(language=language, framework=framework)
        results = self.export_engine.export_batch(specs, config)
        return [{"success": r.success, "code": r.code, "file_extension": r.file_extension} for r in results]

    async def run(self, url: str, framework: str | None = None) -> dict:
        """Full pipeline: discover → generate → execute → heal."""
        run = await self.pipeline.run(url, framework=framework)
        self._last_run = run
        return {
            "run_id": run.id,
            "status": run.status,
            "passed": run.passed,
            "failed": run.failed,
            "healed": run.healed,
            "total": len(run.results),
        }

    async def status(self) -> dict:
        """Current test suite health."""
        if not self._last_run:
            return {"status": "no_runs"}
        return {
            "run_id": self._last_run.id,
            "status": self._last_run.status,
            "passed": self._last_run.passed,
            "failed": self._last_run.failed,
            "healed": self._last_run.healed,
        }

    async def heal(self, test_id: str | None = None) -> dict:
        """Re-heal failed tests from last run."""
        if not self._last_run:
            return {"error": "No previous run to heal"}
        # Re-run heal stage on failures
        from src.agents.self_healer import SelfHealerAgent
        healer = SelfHealerAgent(api_key=self.pipeline.api_key)
        healed_count = 0
        # Implementation: iterate failed results and heal
        return {"healed": healed_count}
```

**Step 3: Implement MCP SSE server**

```python
# src/mcp/server.py
"""MCP server — SSE transport for Claude Code / Cursor integration."""
import json
import uvicorn
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.requests import Request
from starlette.responses import JSONResponse
from sse_starlette.sse import EventSourceResponse
from src.mcp.tools import SkopaqTools

TOOL_DEFINITIONS = [
    {
        "name": "skopaq_discover",
        "description": "Crawl a web app and discover pages, forms, flows, and interactive elements",
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "The app URL to crawl"}},
            "required": ["url"],
        },
    },
    {
        "name": "skopaq_generate",
        "description": "Generate test specifications from discovered flows",
        "inputSchema": {
            "type": "object",
            "properties": {"discovery": {"type": "object", "description": "Discovery result from skopaq_discover"}},
            "required": ["discovery"],
        },
    },
    {
        "name": "skopaq_export",
        "description": "Export test specs to framework-specific code (Playwright, Pytest, Jest, Selenium, etc.)",
        "inputSchema": {
            "type": "object",
            "properties": {
                "specs": {"type": "array", "description": "Test specifications to export"},
                "framework": {"type": "string", "default": "playwright_python"},
                "language": {"type": "string", "default": "python"},
            },
            "required": ["specs"],
        },
    },
    {
        "name": "skopaq_run",
        "description": "Run the full pipeline: discover → generate → execute → heal",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "The app URL to test"},
                "framework": {"type": "string", "description": "Export framework (optional)"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "skopaq_status",
        "description": "Show current test suite health and last run results",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "skopaq_heal",
        "description": "Analyze failures from last run and attempt to fix broken tests",
        "inputSchema": {
            "type": "object",
            "properties": {"test_id": {"type": "string", "description": "Specific test to heal (optional)"}},
        },
    },
]

tools = SkopaqTools()


async def handle_mcp(request: Request):
    """SSE endpoint for MCP protocol."""
    body = await request.json()
    method = body.get("method")

    if method == "tools/list":
        return JSONResponse({"tools": TOOL_DEFINITIONS})

    if method == "tools/call":
        tool_name = body["params"]["name"]
        args = body["params"].get("arguments", {})

        handler_map = {
            "skopaq_discover": tools.discover,
            "skopaq_generate": tools.generate,
            "skopaq_export": tools.export,
            "skopaq_run": tools.run,
            "skopaq_status": tools.status,
            "skopaq_heal": tools.heal,
        }

        handler = handler_map.get(tool_name)
        if not handler:
            return JSONResponse({"error": f"Unknown tool: {tool_name}"}, status_code=400)

        result = await handler(**args)
        return JSONResponse({"content": [{"type": "text", "text": json.dumps(result, indent=2)}]})

    return JSONResponse({"error": f"Unknown method: {method}"}, status_code=400)


async def health(request: Request):
    return JSONResponse({"status": "ok", "service": "skopaq"})


app = Starlette(routes=[
    Route("/mcp", handle_mcp, methods=["POST"]),
    Route("/health", health),
])


def serve(host: str = "0.0.0.0", port: int = 3100):
    uvicorn.run(app, host=host, port=port)
```

**Step 4: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/mcp/ -v`

**Step 5: Commit**

```bash
git add skopaq/src/mcp/ skopaq/tests/mcp/
git commit -m "feat(skopaq): add MCP server with 6 tools (SSE transport)"
```

---

### Task 13: CLI

**Files:**
- Create: `skopaq/src/cli.py`
- Test: `skopaq/tests/test_cli.py`

**Step 1: Write failing test**

```python
# tests/test_cli.py
from click.testing import CliRunner
from src.cli import main


def test_cli_help():
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])
    assert result.exit_code == 0
    assert "discover" in result.output
    assert "run" in result.output


def test_cli_version():
    runner = CliRunner()
    result = runner.invoke(main, ["--version"])
    assert result.exit_code == 0
    assert "0.1.0" in result.output
```

**Step 2: Implement CLI**

```python
# src/cli.py
"""Skopaq CLI — command-line interface for test automation."""
import asyncio
import json
import click
import structlog

logger = structlog.get_logger()


@click.group()
@click.version_option(version="0.1.0", prog_name="skopaq")
def main():
    """Skopaq — autonomous E2E test automation."""
    pass


@main.command()
@click.argument("url")
@click.option("--max-pages", default=20, help="Maximum pages to crawl")
@click.option("--output", "-o", default=None, help="Output file (JSON)")
def discover(url: str, max_pages: int, output: str | None):
    """Crawl a web app and discover testable flows."""
    async def _run():
        from src.agents.auto_discovery import AutoDiscoveryAgent
        agent = AutoDiscoveryAgent()
        result = await agent.discover(url, max_pages=max_pages)
        data = result.to_dict()
        if output:
            with open(output, "w") as f:
                json.dump(data, f, indent=2)
            click.echo(f"Discovery saved to {output}")
        else:
            click.echo(json.dumps(data, indent=2))
        click.echo(f"\nDiscovered {result.total_pages_crawled} pages, {len(result.flows)} flows")

    asyncio.run(_run())


@main.command()
@click.argument("url")
@click.option("--framework", "-f", default="playwright_python", help="Export framework")
@click.option("--output-dir", "-o", default="./output/tests", help="Output directory")
def run(url: str, framework: str, output_dir: str):
    """Run full pipeline: discover → generate → execute → heal."""
    async def _run():
        from src.core.pipeline import Pipeline
        pipeline = Pipeline()
        result = await pipeline.run(url, framework=framework)
        click.echo(f"\nPipeline complete: {result.passed} passed, {result.failed} failed, {result.healed} healed")

    asyncio.run(_run())


@main.command()
@click.argument("url")
@click.option("--framework", "-f", default="playwright_python", help="Target framework")
@click.option("--language", "-l", default="python", help="Target language")
@click.option("--output-dir", "-o", default="./output/tests", help="Output directory")
@click.option("--pattern", default="default", help="Design pattern (default, page-object)")
def export(url: str, framework: str, language: str, output_dir: str, pattern: str):
    """Generate and export test files to a framework."""
    async def _run():
        from src.agents.auto_discovery import AutoDiscoveryAgent
        from src.agents.test_planner import TestPlannerAgent
        from src.export import ExportEngine, ExportConfig
        import os

        agent = AutoDiscoveryAgent()
        discovery = await agent.discover(url)

        planner = TestPlannerAgent()
        specs = await planner.plan(discovery.to_dict())

        engine = ExportEngine()
        config = ExportConfig(language=language, framework=framework)
        os.makedirs(output_dir, exist_ok=True)

        for spec in specs:
            result = engine.export(spec.to_dict(), config)
            if result.success:
                filename = f"test_{spec.name.lower().replace(' ', '_')}{result.file_extension}"
                filepath = os.path.join(output_dir, filename)
                with open(filepath, "w") as f:
                    f.write(result.code)
                click.echo(f"Exported: {filepath}")

        click.echo(f"\nExported {len(specs)} tests to {output_dir}")

    asyncio.run(_run())


@main.command()
@click.option("--host", default="0.0.0.0", help="Host to bind")
@click.option("--port", default=3100, help="Port to bind")
def serve(host: str, port: int):
    """Start the MCP server."""
    from src.mcp.server import serve as start_server
    click.echo(f"Starting Skopaq MCP server on {host}:{port}")
    start_server(host=host, port=port)


if __name__ == "__main__":
    main()
```

**Step 3: Run tests — verify pass**

Run: `cd skopaq && python -m pytest tests/test_cli.py -v`

**Step 4: Commit**

```bash
git add skopaq/src/cli.py skopaq/tests/test_cli.py
git commit -m "feat(skopaq): add CLI (discover, run, export, serve)"
```

---

## Phase 4: Docker & Integration Testing

### Task 14: Dockerfile and docker-compose.yml

**Files:**
- Create: `skopaq/Dockerfile`
- Create: `skopaq/docker-compose.yml`
- Create: `skopaq/.env.example`

**Step 1: Write Dockerfile**

```dockerfile
# skopaq/Dockerfile
FROM python:3.12-slim

# Install Playwright system deps
RUN apt-get update && apt-get install -y \
    libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 \
    libcups2 libdrm2 libdbus-1-3 libxkbcommon0 \
    libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
    libgbm1 libpango-1.0-0 libcairo2 libasound2 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml .
RUN pip install -e "." && playwright install chromium

COPY . .

EXPOSE 3100

CMD ["python", "-m", "src.cli", "serve"]
```

**Step 2: Write docker-compose.yml**

```yaml
# skopaq/docker-compose.yml
services:
  skopaq:
    build: .
    ports:
      - "3100:3100"
    env_file: .env
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    restart: unless-stopped

  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: skopaq
      POSTGRES_PASSWORD: skopaq
      POSTGRES_DB: skopaq
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U skopaq"]
      interval: 5s
      timeout: 5s
      retries: 5

  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 5s
      retries: 5

  cognee:
    image: cognee/cognee:latest
    environment:
      - LLM_API_KEY=${ANTHROPIC_API_KEY}
      - GRAPH_DATABASE_PROVIDER=falkor
      - GRAPH_DATABASE_URL=falkordb
      - GRAPH_DATABASE_PORT=6379
      - VECTOR_DB_PROVIDER=pgvector
      - VECTOR_DB_URL=postgresql://skopaq:skopaq@postgres:5432/skopaq
    depends_on:
      postgres:
        condition: service_healthy
      falkordb:
        condition: service_started

  falkordb:
    image: falkordb/falkordb:latest
    ports:
      - "6380:6379"
    volumes:
      - falkordata:/data

volumes:
  pgdata:
  falkordata:
```

**Step 3: Write .env.example**

```bash
# skopaq/.env.example
# Required
ANTHROPIC_API_KEY=sk-ant-your-key-here

# Optional — defaults work for Docker Compose
DATABASE_URL=postgresql://skopaq:skopaq@postgres:5432/skopaq
REDIS_URL=redis://redis:6379/0
SKOPAQ_MODEL=claude-sonnet-4-5
SKOPAQ_MAX_PAGES=20
SKOPAQ_HEADLESS=true
```

**Step 4: Commit**

```bash
git add skopaq/Dockerfile skopaq/docker-compose.yml skopaq/.env.example
git commit -m "feat(skopaq): add Docker Compose stack (5 containers)"
```

---

### Task 15: LICENSE and README

**Files:**
- Create: `skopaq/LICENSE` (AGPL-3.0)
- Create: `skopaq/README.md`

**Step 1: Add AGPL-3.0 license**

Download from: https://www.gnu.org/licenses/agpl-3.0.txt

**Step 2: Write README with setup instructions**

Cover: what it does, 2-minute setup, MCP integration config, CLI usage, Docker Compose, contributing.

**Step 3: Commit**

```bash
git add skopaq/LICENSE skopaq/README.md
git commit -m "docs(skopaq): add AGPL-3.0 license and README"
```

---

### Task 16: Integration test against a real app

**Files:**
- Create: `skopaq/tests/integration/test_todomvc.py`

**Step 1: Write integration test targeting TodoMVC**

```python
# tests/integration/test_todomvc.py
"""Integration test — run full pipeline against TodoMVC."""
import pytest
from src.core.pipeline import Pipeline
from src.storage.models import TestStatus

TODOMVC_URL = "https://todomvc.com/examples/react/dist/"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_pipeline_todomvc():
    """End-to-end: discover → generate → execute against TodoMVC React."""
    pipeline = Pipeline()
    run = await pipeline.run(TODOMVC_URL)

    assert run.status == "completed"
    assert run.discovery is not None
    assert run.discovery.total_pages_crawled >= 1
    assert len(run.test_specs) >= 1
    assert len(run.results) >= 1

    # At least some tests should pass (TodoMVC is simple)
    passed = sum(1 for r in run.results if r.status == TestStatus.PASSED)
    assert passed > 0, f"Expected some passing tests, got {run.passed} passed, {run.failed} failed"
```

**Step 2: Run integration test**

Run: `cd skopaq && python -m pytest tests/integration/ -v -m integration`
Expected: PASS (requires ANTHROPIC_API_KEY set)

**Step 3: Commit**

```bash
git add skopaq/tests/integration/
git commit -m "test(skopaq): add TodoMVC integration test"
```

---

## Phase 5: Polish & Ship

### Task 17: Agent __init__.py exports

**Files:**
- Modify: `skopaq/src/agents/__init__.py`

Export all agents from the package:

```python
# src/agents/__init__.py
from src.agents.base import BaseAgent
from src.agents.auto_discovery import AutoDiscoveryAgent
from src.agents.test_planner import TestPlannerAgent
from src.agents.nlp_test_creator import NLPTestCreator
from src.agents.ui_tester import UITesterAgent
from src.agents.api_tester import APITesterAgent
from src.agents.self_healer import SelfHealerAgent

__all__ = [
    "BaseAgent",
    "AutoDiscoveryAgent",
    "TestPlannerAgent",
    "NLPTestCreator",
    "UITesterAgent",
    "APITesterAgent",
    "SelfHealerAgent",
]
```

**Commit:**

```bash
git add skopaq/src/agents/__init__.py
git commit -m "feat(skopaq): export all agents from package"
```

---

### Task 18: Smoke test the full stack

**Step 1: Build Docker image**

```bash
cd skopaq && docker compose build
```

**Step 2: Start stack**

```bash
docker compose up -d
```

**Step 3: Health check**

```bash
curl http://localhost:3100/health
# Expected: {"status": "ok", "service": "skopaq"}
```

**Step 4: Test MCP endpoint**

```bash
curl -X POST http://localhost:3100/mcp \
  -H "Content-Type: application/json" \
  -d '{"method": "tools/list", "params": {}}'
# Expected: 6 tool definitions
```

**Step 5: Test discovery via MCP**

```bash
curl -X POST http://localhost:3100/mcp \
  -H "Content-Type: application/json" \
  -d '{"method": "tools/call", "params": {"name": "skopaq_discover", "arguments": {"url": "https://todomvc.com/examples/react/dist/"}}}'
```

**Step 6: Commit any fixes**

```bash
git commit -m "fix(skopaq): smoke test fixes"
```

---

## Task Dependency Graph

```
Task 1 (scaffold)
  ↓
Task 2 (config + AI client)
  ↓
Task 3 (database + models)
  ↓
Task 4 (BaseAgent)
  ↓
  ├── Task 5 (AutoDiscovery)
  ├── Task 6 (TestPlanner + NLPCreator)
  ├── Task 7 (Export Engine) ← independent, can parallel
  ├── Task 8 (UITester)
  ├── Task 9 (APITester)
  └── Task 10 (SelfHealer)
       ↓
Task 11 (Pipeline)
  ↓
  ├── Task 12 (MCP Server)
  └── Task 13 (CLI)
       ↓
Task 14 (Docker)
  ↓
Task 15 (LICENSE + README)
  ↓
Task 16 (Integration test)
  ↓
Task 17 (Package exports)
  ↓
Task 18 (Smoke test)
```

**Parallelizable tasks:** 5, 6, 7, 8, 9 can all run in parallel after Task 4.
**Critical path:** 1 → 2 → 3 → 4 → 5 → 11 → 12 → 14 → 18
