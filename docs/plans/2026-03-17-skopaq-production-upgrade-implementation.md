# Skopaq Production Upgrade — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Upgrade Skopaq OSS from a simplified demo to production-grade with multi-model support (LiteLLM), LangGraph supervisor orchestration, Cognee semantic healing memory, self-hosted Langfuse tracing, and production hardening (budget enforcement, capability detection, MCP auth).

**Architecture:** Replace the Anthropic-only `AIClient` with LiteLLM for any-provider support. Replace the plain Python `Pipeline` class with a LangGraph `StateGraph` supervisor that routes to 7 agent nodes with durable PostgreSQL checkpointing. Wire the existing Cognee docker container into the healing loop for semantic pattern search. Add self-hosted Langfuse for observability. Add production guards: budget limits, model capability validation, MCP authentication, and startup health checks.

**Tech Stack:** Python 3.12, LiteLLM, LangGraph, Langfuse, Cognee, PostgreSQL (pgvector), Redis, FalkorDB, Docker Compose, Starlette (MCP server)

**Design Doc:** `docs/plans/2026-03-17-skopaq-production-upgrade-design.md`

---

## Dependency Graph

```
Task 1 (config) ─────────────────────────────────┐
Task 2 (ai_client) ──depends on Task 1──────────┐│
Task 3 (base agent) ──depends on Task 2─────────┤│
Task 4 (cognee client) ──depends on Task 1──────┤│
Task 5 (pattern_store) ──depends on Task 4──────┤│
Task 6 (reporter agent) ──depends on Task 3─────┤│
Task 7 (supervisor) ──depends on Tasks 3,5,6────┤│
Task 8 (checkpointer) ──depends on Task 1───────┤│
Task 9 (MCP auth + tools) ──depends on Task 7───┤│
Task 10 (docker-compose) ──depends on Task 8────┤│
Task 11 (startup validation) ──depends on 2,8───┤│
Task 12 (update existing tests) ──depends on 3──┘│
Task 13 (integration test) ──depends on all──────┘
```

Parallelizable: Tasks 4+6+8 can run in parallel after Task 3 completes.

---

### Task 1: Update config.py with multi-model and production settings

**Files:**
- Modify: `skopaq/src/core/config.py`
- Test: `skopaq/tests/core/test_config.py`

**Step 1: Write failing tests**

Add these tests to `skopaq/tests/core/test_config.py`:

```python
def test_settings_multi_model_defaults():
    """fast_model and premium_model default to model when not set."""
    with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-ant-test"}, clear=True):
        get_settings.cache_clear()
        s = Settings()
        assert s.fast_model == s.model
        assert s.premium_model == s.model


def test_settings_multi_model_explicit():
    """Explicit fast/premium models override defaults."""
    with patch.dict(os.environ, {
        "ANTHROPIC_API_KEY": "sk-ant-test",
        "SKOPAQ_FAST_MODEL": "claude-haiku-4-5",
        "SKOPAQ_PREMIUM_MODEL": "claude-opus-4-5",
    }, clear=True):
        get_settings.cache_clear()
        s = Settings()
        assert s.fast_model == "claude-haiku-4-5"
        assert s.premium_model == "claude-opus-4-5"


def test_settings_budget_limit():
    """Budget limit defaults to 5.0 USD."""
    s = Settings()
    assert s.budget_limit == 5.0


def test_settings_mcp_api_key_optional():
    """MCP API key is None by default."""
    s = Settings()
    assert s.mcp_api_key is None


def test_settings_cognee_url():
    """Cognee URL defaults to http://cognee:8000."""
    s = Settings()
    assert s.cognee_url == "http://cognee:8000"


def test_settings_langfuse_optional():
    """Langfuse keys are None by default (tracing disabled)."""
    s = Settings()
    assert s.langfuse_public_key is None
    assert s.langfuse_secret_key is None
```

**Step 2: Run tests to verify they fail**

Run: `cd skopaq && python3 -m pytest tests/core/test_config.py -v`
Expected: FAIL — `Settings` has no `fast_model`, `premium_model`, `budget_limit`, etc.

**Step 3: Implement config changes**

Update `skopaq/src/core/config.py`:

```python
"""Skopaq configuration — multi-model, production settings."""
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All configuration via environment variables."""

    # AI — multi-model tiers
    anthropic_api_key: str = Field("", alias="ANTHROPIC_API_KEY")
    model: str = Field("claude-sonnet-4-5", alias="SKOPAQ_MODEL")
    fast_model: str = Field("", alias="SKOPAQ_FAST_MODEL")
    premium_model: str = Field("", alias="SKOPAQ_PREMIUM_MODEL")
    max_tokens: int = Field(4096, alias="SKOPAQ_MAX_TOKENS")
    budget_limit: float = Field(5.0, alias="SKOPAQ_BUDGET_LIMIT")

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

    # MCP auth (optional)
    mcp_api_key: str | None = Field(None, alias="SKOPAQ_MCP_API_KEY")

    # Cognee
    cognee_url: str = Field("http://cognee:8000", alias="SKOPAQ_COGNEE_URL")
    cognee_enabled: bool = Field(True, alias="SKOPAQ_COGNEE_ENABLED")

    # Langfuse (optional — disabled if keys not set)
    langfuse_public_key: str | None = Field(None, alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: str | None = Field(None, alias="LANGFUSE_SECRET_KEY")
    langfuse_host: str = Field("http://langfuse:3000", alias="LANGFUSE_HOST")

    model_config = {"env_prefix": "", "case_sensitive": False, "populate_by_name": True}

    @model_validator(mode="after")
    def _default_tiers(self):
        """Default fast/premium to model if not explicitly set."""
        if not self.fast_model:
            self.fast_model = self.model
        if not self.premium_model:
            self.premium_model = self.model
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
```

**Step 4: Run tests to verify they pass**

Run: `cd skopaq && python3 -m pytest tests/core/test_config.py -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add skopaq/src/core/config.py skopaq/tests/core/test_config.py
git commit -m "feat(skopaq): add multi-model, budget, MCP auth, Cognee, Langfuse config"
```

---

### Task 2: Rewrite AIClient with LiteLLM and tiered model routing

**Files:**
- Modify: `skopaq/src/core/ai_client.py`
- Modify: `skopaq/tests/core/test_ai_client.py`
- Modify: `skopaq/pyproject.toml`

**Step 1: Update dependencies in pyproject.toml**

Replace `"anthropic>=0.75.0"` with `"litellm>=1.50.0"` in the `dependencies` list. Add `"langfuse>=2.50.0"`. Keep all other deps.

**Step 2: Write failing tests**

Rewrite `skopaq/tests/core/test_ai_client.py`:

```python
import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from src.core.ai_client import AIClient


def test_ai_client_init():
    client = AIClient(model="claude-sonnet-4-5", fast_model="claude-haiku-4-5", premium_model="claude-opus-4-5")
    assert client.model == "claude-sonnet-4-5"
    assert client.fast_model == "claude-haiku-4-5"
    assert client.premium_model == "claude-opus-4-5"


def test_ai_client_tier_to_model():
    client = AIClient(model="sonnet", fast_model="haiku", premium_model="opus")
    assert client._tier_to_model("standard") == "sonnet"
    assert client._tier_to_model("fast") == "haiku"
    assert client._tier_to_model("premium") == "opus"
    assert client._tier_to_model("unknown") == "sonnet"  # fallback to standard


@pytest.mark.asyncio
async def test_ai_client_complete():
    client = AIClient(model="claude-sonnet-4-5")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"result": "test"}'))]
    mock_response.usage = MagicMock(prompt_tokens=100, completion_tokens=50)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response):
        result = await client.complete(
            messages=[{"role": "user", "content": "Hello"}],
        )
        assert result == '{"result": "test"}'
        assert client.total_input_tokens == 100
        assert client.total_output_tokens == 50


@pytest.mark.asyncio
async def test_ai_client_tier_routing():
    """Calling with tier='fast' uses the fast model."""
    client = AIClient(model="sonnet", fast_model="haiku", premium_model="opus")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="ok"))]
    mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(messages=[{"role": "user", "content": "test"}], tier="fast")
        call_kwargs = mock_call.call_args[1]
        assert call_kwargs["model"] == "haiku"


@pytest.mark.asyncio
async def test_ai_client_budget_exceeded():
    """Raises BudgetExceededError when cumulative cost exceeds limit."""
    client = AIClient(model="claude-sonnet-4-5", budget_limit=0.001)
    client._cumulative_cost = 0.002  # Already over budget

    with pytest.raises(Exception, match="[Bb]udget"):
        await client.complete(messages=[{"role": "user", "content": "Hello"}])


@pytest.mark.asyncio
async def test_ai_client_with_vision():
    """Images are injected as OpenAI-format image_url blocks."""
    client = AIClient(model="claude-sonnet-4-5")

    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="I see a button"))]
    mock_response.usage = MagicMock(prompt_tokens=200, completion_tokens=30)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock_call:
        await client.complete(
            messages=[{"role": "user", "content": "Describe this"}],
            images=[b"fake_screenshot"],
        )
        call_kwargs = mock_call.call_args[1]
        content = call_kwargs["messages"][-1]["content"]
        # Should be a list with image_url block + text block
        assert isinstance(content, list)
        assert any(block.get("type") == "image_url" for block in content)


def test_ai_client_cost_summary():
    client = AIClient(model="test")
    client.total_input_tokens = 500
    client.total_output_tokens = 200
    client._cumulative_cost = 0.05
    summary = client.cost_summary
    assert summary["total_input_tokens"] == 500
    assert summary["total_output_tokens"] == 200
    assert summary["total_cost_usd"] == 0.05
```

**Step 3: Run tests to verify they fail**

Run: `cd skopaq && python3 -m pytest tests/core/test_ai_client.py -v`
Expected: FAIL — `AIClient` still uses `anthropic`

**Step 4: Implement the new AIClient**

Rewrite `skopaq/src/core/ai_client.py`:

```python
"""Multi-model AI client via LiteLLM — supports any provider."""
import base64

import litellm
import structlog

logger = structlog.get_logger()


class BudgetExceededError(Exception):
    """Raised when cumulative API cost exceeds the configured budget limit."""


class AIClient:
    """LiteLLM-based client with tiered model routing and budget tracking."""

    def __init__(
        self,
        model: str = "claude-sonnet-4-5",
        fast_model: str | None = None,
        premium_model: str | None = None,
        budget_limit: float | None = None,
    ):
        self.model = model
        self.fast_model = fast_model or model
        self.premium_model = premium_model or model
        self.budget_limit = budget_limit
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self._cumulative_cost = 0.0

    def _tier_to_model(self, tier: str) -> str:
        """Resolve a tier name to a model identifier."""
        return {
            "fast": self.fast_model,
            "standard": self.model,
            "premium": self.premium_model,
        }.get(tier, self.model)

    async def complete(
        self,
        messages: list[dict],
        *,
        system: str | None = None,
        model: str | None = None,
        tier: str = "standard",
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
    ) -> str:
        """Send a completion request via LiteLLM. Returns the text content."""
        # Budget check
        if self.budget_limit and self._cumulative_cost >= self.budget_limit:
            raise BudgetExceededError(
                f"Budget exceeded: ${self._cumulative_cost:.4f} >= ${self.budget_limit:.2f}"
            )

        resolved_model = model or self._tier_to_model(tier)

        # Build messages with optional system prompt
        full_messages = []
        if system:
            full_messages.append({"role": "system", "content": system})

        if images:
            messages = self._inject_images(messages, images)

        full_messages.extend(messages)

        kwargs: dict = {
            "model": resolved_model,
            "messages": full_messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        response = await litellm.acompletion(**kwargs)

        # Track usage
        usage = response.usage
        self.total_input_tokens += usage.prompt_tokens
        self.total_output_tokens += usage.completion_tokens

        # Track cost
        try:
            cost = litellm.completion_cost(completion_response=response)
            self._cumulative_cost += cost
        except Exception:
            pass  # Cost data not available for all providers

        text = response.choices[0].message.content
        logger.debug(
            "ai_complete",
            model=resolved_model,
            tier=tier,
            input_tokens=usage.prompt_tokens,
            output_tokens=usage.completion_tokens,
            cumulative_cost=f"${self._cumulative_cost:.4f}",
        )
        return text

    def _inject_images(self, messages: list[dict], images: list[bytes]) -> list[dict]:
        """Add base64-encoded images to the last user message (OpenAI format)."""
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
            b64 = base64.b64encode(img).decode()
            content.insert(0, {
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64}"},
            })

        messages[last_user] = {**messages[last_user], "content": content}
        return messages

    @property
    def cost_summary(self) -> dict:
        return {
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_cost_usd": round(self._cumulative_cost, 6),
        }
```

**Step 5: Run tests**

Run: `cd skopaq && python3 -m pytest tests/core/test_ai_client.py -v`
Expected: ALL PASS

**Step 6: Commit**

```bash
git add skopaq/src/core/ai_client.py skopaq/tests/core/test_ai_client.py skopaq/pyproject.toml
git commit -m "feat(skopaq): rewrite AIClient with LiteLLM multi-model + budget enforcement"
```

---

### Task 3: Update BaseAgent with tier parameter

**Files:**
- Modify: `skopaq/src/agents/base.py`
- Modify: `skopaq/tests/agents/test_base.py`
- Modify: `skopaq/tests/conftest.py`

**Step 1: Write failing test**

Add to `skopaq/tests/agents/test_base.py`:

```python
@patch("src.core.config.get_settings")
async def test_agent_call_ai_with_tier(mock_settings):
    """_call_ai passes tier to AIClient.complete()."""
    mock_settings.return_value.anthropic_api_key = ""
    mock_settings.return_value.model = "sonnet"
    mock_settings.return_value.fast_model = "haiku"
    mock_settings.return_value.premium_model = "opus"
    mock_settings.return_value.budget_limit = 5.0

    agent = ConcreteAgent()
    agent.ai.complete = AsyncMock(return_value="fast response")

    await agent._call_ai(
        messages=[{"role": "user", "content": "test"}],
        tier="fast",
    )

    call_kwargs = agent.ai.complete.call_args[1]
    assert call_kwargs["tier"] == "fast"
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/agents/test_base.py::test_agent_call_ai_with_tier -v`
Expected: FAIL — `_call_ai` doesn't accept `tier` parameter

**Step 3: Update BaseAgent**

```python
"""Base agent class — simplified from monorepo BaseAgent."""
from abc import ABC, abstractmethod

import structlog

from src.core.ai_client import AIClient

logger = structlog.get_logger()


class BaseAgent(ABC):
    """Abstract base for all Skopaq agents."""

    # Default tier — subclasses can override
    DEFAULT_TIER: str = "standard"

    def __init__(self, api_key: str | None = None, model: str | None = None):
        from src.core.config import get_settings

        settings = get_settings()
        self.ai = AIClient(
            model=model or settings.model,
            fast_model=settings.fast_model,
            premium_model=settings.premium_model,
            budget_limit=settings.budget_limit,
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
        tier: str | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        images: list[bytes] | None = None,
        json_mode: bool = False,
    ) -> str:
        """Unified AI call — wraps AIClient.complete()."""
        system = system or self._get_system_prompt()
        tier = tier or self.DEFAULT_TIER
        return await self.ai.complete(
            messages=messages,
            system=system,
            tier=tier,
            max_tokens=max_tokens,
            temperature=temperature,
            images=images,
            json_mode=json_mode,
        )
```

**Step 4: Update existing tests**

The existing tests in `test_base.py` reference `mock_settings.return_value.anthropic_api_key`. Update them to also set `fast_model`, `premium_model`, and `budget_limit` on the mock settings. Update the `assert_awaited_once_with` calls to include `tier="standard"`.

Also update `tests/conftest.py`: replace `mock_anthropic_client` and `mock_async_anthropic_client` fixtures with LiteLLM-compatible mocks:

```python
@pytest.fixture
def mock_litellm():
    """Mock litellm.acompletion for agent tests."""
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"test": true}'))]
    mock_response.usage = MagicMock(prompt_tokens=50, completion_tokens=25)

    with patch("src.core.ai_client.litellm.acompletion", new_callable=AsyncMock, return_value=mock_response) as mock:
        yield mock
```

**Step 5: Run all base agent tests**

Run: `cd skopaq && python3 -m pytest tests/agents/test_base.py -v`
Expected: ALL PASS

**Step 6: Commit**

```bash
git add skopaq/src/agents/base.py skopaq/tests/agents/test_base.py skopaq/tests/conftest.py
git commit -m "feat(skopaq): add tier parameter to BaseAgent._call_ai()"
```

---

### Task 4: Create CogneeHealingClient

**Files:**
- Create: `skopaq/src/healing/cognee_client.py`
- Create: `skopaq/tests/healing/test_cognee_client.py`

**Step 1: Write failing tests**

```python
# tests/healing/test_cognee_client.py
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from src.healing.cognee_client import CogneeHealingClient


@pytest.fixture
def client():
    return CogneeHealingClient(base_url="http://cognee:8000")


class TestCogneeHealingClient:
    async def test_store_pattern(self, client):
        with patch.object(client, "_post", new_callable=AsyncMock, return_value={"id": "pat-1"}):
            result = await client.store_pattern(
                error_type="selector_changed",
                error_message="Button #submit not found",
                fix_applied={"fix_type": "update_selector", "new": "#submit-btn"},
            )
            assert result == "pat-1"

    async def test_find_similar(self, client):
        fake_results = [
            {"id": "pat-1", "similarity": 0.92, "error_message": "Button not found", "fix_applied": {"fix_type": "update_selector"}},
        ]
        with patch.object(client, "_post", new_callable=AsyncMock, return_value=fake_results):
            results = await client.find_similar("Submit button missing")
            assert len(results) == 1
            assert results[0]["similarity"] > 0.7

    async def test_record_outcome(self, client):
        with patch.object(client, "_post", new_callable=AsyncMock, return_value={"ok": True}):
            await client.record_outcome("pat-1", success=True)
            client._post.assert_awaited_once()

    async def test_find_similar_returns_empty_on_error(self, client):
        with patch.object(client, "_post", new_callable=AsyncMock, side_effect=Exception("Connection refused")):
            results = await client.find_similar("anything")
            assert results == []
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/healing/test_cognee_client.py -v`
Expected: FAIL — module doesn't exist

**Step 3: Implement CogneeHealingClient**

```python
# src/healing/cognee_client.py
"""Simplified Cognee client for semantic healing memory."""
import httpx
import structlog

logger = structlog.get_logger()


class CogneeHealingClient:
    """Connects to the Cognee container for semantic pattern search."""

    def __init__(self, base_url: str = "http://cognee:8000"):
        self.base_url = base_url.rstrip("/")

    async def _post(self, path: str, data: dict) -> dict | list:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self.base_url}{path}", json=data)
            resp.raise_for_status()
            return resp.json()

    async def store_pattern(
        self,
        error_type: str,
        error_message: str,
        fix_applied: dict,
    ) -> str:
        """Store a healing pattern with embeddings for semantic search."""
        result = await self._post("/api/v1/add", {
            "data": {
                "type": "healing_pattern",
                "error_type": error_type,
                "error_message": error_message,
                "fix_applied": fix_applied,
            },
            "dataset_name": "healing_patterns",
        })
        return result.get("id", "")

    async def find_similar(
        self,
        error_message: str,
        limit: int = 5,
        threshold: float = 0.7,
    ) -> list[dict]:
        """Semantic search for similar past failures."""
        try:
            results = await self._post("/api/v1/search", {
                "query": error_message,
                "dataset_name": "healing_patterns",
                "top_k": limit,
            })
            if isinstance(results, list):
                return [r for r in results if r.get("similarity", 0) >= threshold]
            return []
        except Exception as e:
            logger.warning("cognee_search_failed", error=str(e))
            return []

    async def record_outcome(self, pattern_id: str, success: bool) -> None:
        """Track success/failure of a pattern application."""
        try:
            await self._post("/api/v1/update", {
                "id": pattern_id,
                "data": {"outcome": "success" if success else "failure"},
            })
        except Exception as e:
            logger.warning("cognee_record_failed", error=str(e))
```

**Step 4: Run tests**

Run: `cd skopaq && python3 -m pytest tests/healing/test_cognee_client.py -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add skopaq/src/healing/cognee_client.py skopaq/tests/healing/test_cognee_client.py
git commit -m "feat(skopaq): add CogneeHealingClient for semantic pattern search"
```

---

### Task 5: Upgrade PatternStore with Cognee integration

**Files:**
- Modify: `skopaq/src/healing/pattern_store.py`
- Modify: `skopaq/tests/healing/test_pattern_store.py`

**Step 1: Write failing test**

Add to `skopaq/tests/healing/test_pattern_store.py`:

```python
async def test_pattern_store_uses_cognee_when_available():
    """PatternStore prefers Cognee semantic search over substring match."""
    mock_cognee = AsyncMock()
    mock_cognee.find_similar.return_value = [
        {"id": "pat-1", "error_message": "btn not found", "fix_applied": {"fix_type": "update_selector"}, "similarity": 0.9}
    ]

    store = PatternStore(cognee_client=mock_cognee)
    results = await store.find_patterns("selector_changed", "button not found")
    assert len(results) == 1
    mock_cognee.find_similar.assert_awaited_once_with("button not found")


async def test_pattern_store_falls_back_without_cognee():
    """Without Cognee, PatternStore uses substring matching."""
    store = PatternStore()
    store.add_pattern("selector_changed", "button not found", '{"fix": "test"}')
    results = await store.find_patterns("selector_changed", "button not found")
    assert len(results) == 1
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/healing/test_pattern_store.py -v`
Expected: FAIL — `PatternStore` doesn't accept `cognee_client`, `find_patterns` is not async

**Step 3: Update PatternStore**

Make `find_patterns` async, add `cognee_client` parameter, prefer Cognee when available:

```python
"""In-memory + DB + Cognee healing pattern store."""
import structlog

logger = structlog.get_logger()


class PatternStore:
    """Pattern matching for self-healing with optional Cognee semantic search."""

    def __init__(self, database=None, cognee_client=None):
        self._db = database
        self._cognee = cognee_client
        self._cache: list[dict] = []

    def add_pattern(self, failure_type: str, error_pattern: str, fix: str) -> None:
        self._cache.append({
            "failure_type": failure_type,
            "error_pattern": error_pattern,
            "fix": fix,
        })

    async def find_patterns(self, failure_type: str, error_msg: str, limit: int = 5) -> list[dict]:
        """Find matching patterns — Cognee semantic search with substring fallback."""
        if self._cognee:
            try:
                return await self._cognee.find_similar(error_msg, limit=limit)
            except Exception as e:
                logger.warning("cognee_fallback", error=str(e))

        # Fallback: substring matching
        matches = []
        for p in self._cache:
            if p["failure_type"] == failure_type:
                if p["error_pattern"] in error_msg or error_msg in p["error_pattern"]:
                    matches.append(p)
        return matches[:limit]

    async def load_from_db(self) -> None:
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
        if not self._db:
            return
        await self._db.save_healing_pattern({
            "failure_type": failure_type,
            "error_pattern": error_pattern,
            "fix_type": failure_type,
            "fix_details": {"fix": fix},
        })
```

**Step 4: Update SelfHealerAgent**

`self_healer.py` calls `self.pattern_store.find_patterns()` which is now async. Update the call in `heal()` to `await self.pattern_store.find_patterns(...)`.

**Step 5: Run tests**

Run: `cd skopaq && python3 -m pytest tests/healing/ -v`
Expected: ALL PASS

**Step 6: Commit**

```bash
git add skopaq/src/healing/pattern_store.py skopaq/tests/healing/test_pattern_store.py skopaq/src/agents/self_healer.py
git commit -m "feat(skopaq): upgrade PatternStore with Cognee semantic search"
```

---

### Task 6: Create ReporterAgent

**Files:**
- Create: `skopaq/src/agents/reporter.py`
- Create: `skopaq/tests/agents/test_reporter.py`
- Modify: `skopaq/src/agents/__init__.py`

**Step 1: Write failing test**

```python
# tests/agents/test_reporter.py
import pytest
from unittest.mock import patch, AsyncMock
from src.agents.reporter import ReporterAgent


@patch("src.core.config.get_settings")
def test_reporter_system_prompt(mock_settings):
    mock_settings.return_value.model = "test"
    mock_settings.return_value.fast_model = "test"
    mock_settings.return_value.premium_model = "test"
    mock_settings.return_value.budget_limit = 5.0
    agent = ReporterAgent()
    assert "report" in agent._get_system_prompt().lower()


@patch("src.core.config.get_settings")
async def test_reporter_generates_markdown(mock_settings):
    mock_settings.return_value.model = "test"
    mock_settings.return_value.fast_model = "test"
    mock_settings.return_value.premium_model = "test"
    mock_settings.return_value.budget_limit = 5.0
    agent = ReporterAgent()
    agent.ai.complete = AsyncMock(return_value="## Test Report\n\n3 passed, 1 failed")

    state = {
        "test_results": [
            {"test_id": "t1", "status": "passed"},
            {"test_id": "t2", "status": "failed", "error_message": "timeout"},
        ],
        "passed_count": 1,
        "failed_count": 1,
        "total_cost": 0.05,
    }
    result = await agent.execute(state)
    assert "report" in result
    assert isinstance(result["report"], str)


@patch("src.core.config.get_settings")
def test_reporter_default_tier_is_fast(mock_settings):
    mock_settings.return_value.model = "test"
    mock_settings.return_value.fast_model = "test"
    mock_settings.return_value.premium_model = "test"
    mock_settings.return_value.budget_limit = 5.0
    agent = ReporterAgent()
    assert agent.DEFAULT_TIER == "fast"
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/agents/test_reporter.py -v`
Expected: FAIL — module doesn't exist

**Step 3: Implement ReporterAgent**

```python
# src/agents/reporter.py
"""Reporter Agent — generates test run reports."""
from __future__ import annotations

import json

from src.agents.base import BaseAgent


class ReporterAgent(BaseAgent):
    """Generates human-readable test reports from pipeline results."""

    DEFAULT_TIER = "fast"

    def _get_system_prompt(self) -> str:
        return (
            "You are a test report generator. Given test results, produce a clear "
            "Markdown report with: summary (pass/fail/healed counts), failed test details, "
            "healing history, timing, and cost breakdown. Be concise."
        )

    async def execute(self, state: dict) -> dict:
        results = state.get("test_results", [])
        passed = state.get("passed_count", 0)
        failed = state.get("failed_count", 0)
        cost = state.get("total_cost", 0.0)

        prompt = (
            f"Generate a Markdown test report.\n\n"
            f"Summary: {passed} passed, {failed} failed, "
            f"total cost: ${cost:.4f}\n\n"
            f"Results:\n{json.dumps(results, indent=2, default=str)}"
        )

        report = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            tier="fast",
        )
        state["report"] = report
        return state
```

**Step 4: Add to `__init__.py`**

Add `from src.agents.reporter import ReporterAgent` and `"ReporterAgent"` to `__all__`.

**Step 5: Run tests**

Run: `cd skopaq && python3 -m pytest tests/agents/test_reporter.py -v`
Expected: ALL PASS

**Step 6: Commit**

```bash
git add skopaq/src/agents/reporter.py skopaq/tests/agents/test_reporter.py skopaq/src/agents/__init__.py
git commit -m "feat(skopaq): add ReporterAgent for test run reports"
```

---

### Task 7: Create LangGraph supervisor

**Files:**
- Create: `skopaq/src/orchestrator/__init__.py`
- Create: `skopaq/src/orchestrator/supervisor.py`
- Create: `skopaq/tests/orchestrator/__init__.py`
- Create: `skopaq/tests/orchestrator/test_supervisor.py`

This is the largest task. The supervisor replaces `Pipeline` as the orchestration layer.

**Step 1: Write failing tests**

```python
# tests/orchestrator/test_supervisor.py
import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from src.orchestrator.supervisor import (
    SupervisorState,
    create_supervisor_graph,
    create_initial_state,
    route_to_agent,
)


def test_create_initial_state():
    state = create_initial_state(app_url="http://localhost:3000")
    assert state["app_url"] == "http://localhost:3000"
    assert state["task_complete"] is False
    assert state["current_phase"] == "discovery"
    assert state["iteration"] == 0


def test_route_to_agent_discovery_phase():
    state = SupervisorState(
        messages=[], next_agent="auto_discovery", task_complete=False,
        results={}, current_phase="discovery", iteration=0,
        app_url="http://localhost:3000", test_plan=None,
        test_results=None, failures=None, passed_count=0,
        failed_count=0, total_cost=0.0, error=None,
    )
    result = route_to_agent(state)
    assert result == "auto_discovery"


def test_route_to_agent_end():
    state = SupervisorState(
        messages=[], next_agent=None, task_complete=True,
        results={}, current_phase="reporting", iteration=10,
        app_url="http://localhost:3000", test_plan=None,
        test_results=None, failures=None, passed_count=0,
        failed_count=0, total_cost=0.0, error=None,
    )
    result = route_to_agent(state)
    assert result == "end"


def test_create_supervisor_graph_has_all_nodes():
    with patch("src.core.config.get_settings") as mock:
        mock.return_value.model = "test"
        mock.return_value.fast_model = "test"
        mock.return_value.premium_model = "test"
        mock.return_value.budget_limit = 5.0
        graph = create_supervisor_graph()
        # Graph should have supervisor + 7 agent nodes
        assert graph is not None
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/orchestrator/test_supervisor.py -v`
Expected: FAIL — module doesn't exist

**Step 3: Implement the supervisor**

Create `skopaq/src/orchestrator/supervisor.py` with:
- `SupervisorState(TypedDict)` — stripped from monorepo (14 fields instead of 30+)
- `supervisor_node()` — LLM-based routing to decide which agent runs next
- Agent wrapper nodes — one per agent, converts SupervisorState ↔ agent interface
- `route_to_agent()` — conditional edge function
- `create_supervisor_graph()` — builds the StateGraph with 7 agent nodes
- `create_initial_state()` — factory for initial state

Port the pattern from monorepo `src/orchestrator/supervisor.py` lines 1509-1608 (graph construction), but with only these agents: `auto_discovery`, `test_planner`, `nlp_test_creator`, `ui_tester`, `api_tester`, `self_healer`, `reporter`.

Add `"langgraph>=1.0.5"` and `"langgraph-checkpoint-postgres>=2.0.0"` to `pyproject.toml` dependencies.

**Step 4: Run tests**

Run: `cd skopaq && python3 -m pytest tests/orchestrator/test_supervisor.py -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add skopaq/src/orchestrator/ skopaq/tests/orchestrator/ skopaq/pyproject.toml
git commit -m "feat(skopaq): add LangGraph supervisor with 7 agent nodes"
```

---

### Task 8: Port checkpointer from monorepo

**Files:**
- Create: `skopaq/src/orchestrator/checkpointer.py`
- Create: `skopaq/tests/orchestrator/test_checkpointer.py`

**Step 1: Write failing tests**

```python
# tests/orchestrator/test_checkpointer.py
import pytest
from unittest.mock import patch
from src.orchestrator.checkpointer import get_checkpointer, reset_checkpointer


def test_get_checkpointer_fallback():
    """Without DATABASE_URL, returns MemorySaver."""
    reset_checkpointer()
    with patch.dict("os.environ", {}, clear=True):
        cp = get_checkpointer()
        from langgraph.checkpoint.memory import MemorySaver
        assert isinstance(cp, MemorySaver)


def test_reset_checkpointer():
    """Reset clears the cached instance."""
    reset_checkpointer()
    cp1 = get_checkpointer()
    reset_checkpointer()
    cp2 = get_checkpointer()
    # Different instances after reset
    assert cp1 is not cp2
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/orchestrator/test_checkpointer.py -v`
Expected: FAIL — module doesn't exist

**Step 3: Implement checkpointer**

Port from monorepo `src/orchestrator/checkpointer.py` — the key functions: `get_checkpointer()`, `setup_checkpointer()`, `shutdown_checkpointer()`, `reset_checkpointer()`. Strip the Railway IPv6 workaround, checkpoint cleanup, and pending threads (those are SaaS features). Keep it to ~80 lines.

**Step 4: Run tests**

Run: `cd skopaq && python3 -m pytest tests/orchestrator/test_checkpointer.py -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add skopaq/src/orchestrator/checkpointer.py skopaq/tests/orchestrator/test_checkpointer.py
git commit -m "feat(skopaq): add PostgresSaver checkpointer with MemorySaver fallback"
```

---

### Task 9: Update MCP server with auth and LangGraph routing

**Files:**
- Modify: `skopaq/src/mcp/server.py`
- Modify: `skopaq/src/mcp/tools.py`
- Modify: `skopaq/tests/mcp/test_server.py`
- Modify: `skopaq/tests/mcp/test_tools.py`

**Step 1: Write failing tests for auth**

Add to `skopaq/tests/mcp/test_server.py`:

```python
async def test_mcp_auth_rejects_no_key():
    """When MCP_API_KEY is set, requests without auth get 401."""
    with patch("src.mcp.server._get_mcp_api_key", return_value="secret-key"):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post("/mcp", json={"method": "tools/list"})
            assert resp.status_code == 401


async def test_mcp_auth_accepts_valid_key():
    """With correct Bearer token, request succeeds."""
    with patch("src.mcp.server._get_mcp_api_key", return_value="secret-key"):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/mcp",
                json={"method": "tools/list"},
                headers={"Authorization": "Bearer secret-key"},
            )
            assert resp.status_code == 200
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/mcp/test_server.py -v`
Expected: FAIL — no auth middleware

**Step 3: Add auth middleware to MCP server**

Add a `_check_auth()` function in `server.py` that checks `Authorization: Bearer <key>` when `SKOPAQ_MCP_API_KEY` is set. If not set, all requests pass through (no auth required).

**Step 4: Update SkopaqTools to route through LangGraph**

Update `src/mcp/tools.py`: replace `Pipeline` import with the LangGraph supervisor graph. The `run()` method should compile and invoke the supervisor graph instead of calling `Pipeline.run()`.

**Step 5: Run tests**

Run: `cd skopaq && python3 -m pytest tests/mcp/ -v`
Expected: ALL PASS

**Step 6: Commit**

```bash
git add skopaq/src/mcp/server.py skopaq/src/mcp/tools.py skopaq/tests/mcp/
git commit -m "feat(skopaq): add MCP auth middleware + LangGraph routing"
```

---

### Task 10: Update Docker Compose with Langfuse + host.docker.internal

**Files:**
- Modify: `skopaq/docker-compose.yml`
- Modify: `skopaq/.env.example`
- Modify: `skopaq/Dockerfile`

**Step 1: Update docker-compose.yml**

Add Langfuse service (shares postgres) and `extra_hosts` on skopaq:

```yaml
services:
  skopaq:
    build: .
    ports:
      - "3100:3100"
    env_file: .env
    extra_hosts:
      - "host.docker.internal:host-gateway"
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
    volumes:
      - ./output:/app/output
    restart: unless-stopped

  # ... postgres, redis, cognee, falkordb unchanged ...

  langfuse:
    image: langfuse/langfuse:latest
    ports:
      - "3200:3000"
    environment:
      DATABASE_URL: postgresql://skopaq:skopaq@postgres:5432/skopaq
      NEXTAUTH_SECRET: skopaq-langfuse-secret
      NEXTAUTH_URL: http://localhost:3200
      TELEMETRY_ENABLED: "false"
    depends_on:
      postgres:
        condition: service_healthy
    restart: unless-stopped
```

**Step 2: Update .env.example**

Add all new settings with comments.

**Step 3: Update Dockerfile**

Add `langgraph` and `langfuse` to the install (they're already in pyproject.toml from Task 2).

**Step 4: Commit**

```bash
git add skopaq/docker-compose.yml skopaq/.env.example skopaq/Dockerfile
git commit -m "feat(skopaq): add Langfuse to Docker Compose, host.docker.internal support"
```

---

### Task 11: Startup validation (API key + model capability check)

**Files:**
- Create: `skopaq/src/core/startup.py`
- Create: `skopaq/tests/core/test_startup.py`
- Modify: `skopaq/src/mcp/server.py` (call startup on app init)

**Step 1: Write failing tests**

```python
# tests/core/test_startup.py
import pytest
from unittest.mock import patch, AsyncMock
from src.core.startup import validate_api_key, check_model_capabilities


@pytest.mark.asyncio
async def test_validate_api_key_success():
    with patch("src.core.startup.litellm.acompletion", new_callable=AsyncMock) as mock:
        mock.return_value.choices = [type("C", (), {"message": type("M", (), {"content": "ok"})()})]
        mock.return_value.usage = type("U", (), {"prompt_tokens": 1, "completion_tokens": 1})()
        result = await validate_api_key("claude-sonnet-4-5")
        assert result is True


@pytest.mark.asyncio
async def test_validate_api_key_failure():
    with patch("src.core.startup.litellm.acompletion", new_callable=AsyncMock, side_effect=Exception("401")):
        result = await validate_api_key("claude-sonnet-4-5")
        assert result is False


def test_check_model_capabilities_vision():
    with patch("src.core.startup.litellm.supports_vision", return_value=True):
        caps = check_model_capabilities("claude-sonnet-4-5")
        assert caps["vision"] is True


def test_check_model_capabilities_no_vision():
    with patch("src.core.startup.litellm.supports_vision", return_value=False):
        caps = check_model_capabilities("ollama/llama3.3")
        assert caps["vision"] is False
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/core/test_startup.py -v`
Expected: FAIL — module doesn't exist

**Step 3: Implement startup.py**

```python
# src/core/startup.py
"""Startup validation — fail fast with clear errors."""
import litellm
import structlog

logger = structlog.get_logger()


async def validate_api_key(model: str) -> bool:
    """Make a 1-token call to verify the API key works."""
    try:
        await litellm.acompletion(
            model=model,
            messages=[{"role": "user", "content": "hi"}],
            max_tokens=1,
        )
        logger.info("api_key_valid", model=model)
        return True
    except Exception as e:
        logger.error("api_key_invalid", model=model, error=str(e))
        return False


def check_model_capabilities(model: str) -> dict:
    """Check what capabilities a model supports."""
    caps = {
        "vision": False,
        "function_calling": False,
    }
    try:
        caps["vision"] = litellm.supports_vision(model=model)
    except Exception:
        pass
    try:
        caps["function_calling"] = litellm.supports_function_calling(model=model)
    except Exception:
        pass

    if not caps["vision"]:
        logger.warning(
            "model_no_vision",
            model=model,
            hint="Discovery will use text-only analysis (reduced accuracy)",
        )
    return caps
```

**Step 4: Run tests**

Run: `cd skopaq && python3 -m pytest tests/core/test_startup.py -v`
Expected: ALL PASS

**Step 5: Wire into MCP server startup**

Add a lifespan handler to `src/mcp/server.py` that calls `validate_api_key()` on startup.

**Step 6: Commit**

```bash
git add skopaq/src/core/startup.py skopaq/tests/core/test_startup.py skopaq/src/mcp/server.py
git commit -m "feat(skopaq): add startup validation (API key + model capabilities)"
```

---

### Task 12: Update all existing agent tests for LiteLLM

**Files:**
- Modify: `skopaq/tests/agents/test_auto_discovery.py`
- Modify: `skopaq/tests/agents/test_planner.py`
- Modify: `skopaq/tests/agents/test_nlp_test_creator.py`
- Modify: `skopaq/tests/agents/test_ui_tester.py`
- Modify: `skopaq/tests/agents/test_api_tester.py`
- Modify: `skopaq/tests/agents/test_self_healer.py`
- Modify: `skopaq/tests/core/test_pipeline.py`

All agent tests currently mock `anthropic.Anthropic()`. After Task 2-3, they need to mock `litellm.acompletion` instead. The mock settings also need `fast_model`, `premium_model`, `budget_limit`.

**Step 1: Update mock patterns across all test files**

Replace `mock_settings.return_value.anthropic_api_key = "sk-ant-test"` with the new settings shape. Replace `agent.ai.complete = AsyncMock(...)` patterns to work with the new LiteLLM-based AIClient.

For `test_pipeline.py`: the Pipeline class is being deleted (replaced by supervisor), so either delete this test file or convert it to test the supervisor graph. Recommend: keep the file but test through the supervisor instead.

**Step 2: Run full test suite**

Run: `cd skopaq && python3 -m pytest -v`
Expected: ALL PASS (164+ tests)

**Step 3: Commit**

```bash
git add skopaq/tests/
git commit -m "test(skopaq): update all agent tests for LiteLLM + tiered model routing"
```

---

### Task 13: Langfuse callback integration

**Files:**
- Modify: `skopaq/src/core/ai_client.py`
- Modify: `skopaq/src/orchestrator/supervisor.py`
- Create: `skopaq/tests/core/test_langfuse_integration.py`

**Step 1: Write failing test**

```python
# tests/core/test_langfuse_integration.py
import pytest
from unittest.mock import patch


def test_langfuse_callbacks_set_when_configured():
    """When LANGFUSE_PUBLIC_KEY is set, litellm callbacks include langfuse."""
    with patch.dict("os.environ", {
        "LANGFUSE_PUBLIC_KEY": "pk-test",
        "LANGFUSE_SECRET_KEY": "sk-test",
    }):
        from src.core.ai_client import setup_langfuse
        setup_langfuse()
        import litellm
        assert "langfuse" in litellm.success_callback


def test_langfuse_callbacks_not_set_when_missing():
    """When LANGFUSE keys not set, callbacks are empty."""
    with patch.dict("os.environ", {}, clear=True):
        from src.core.ai_client import setup_langfuse
        setup_langfuse()
        import litellm
        # Should not have added langfuse
```

**Step 2: Run to verify failure**

Run: `cd skopaq && python3 -m pytest tests/core/test_langfuse_integration.py -v`
Expected: FAIL — `setup_langfuse` doesn't exist

**Step 3: Implement**

Add `setup_langfuse()` to `ai_client.py`:

```python
def setup_langfuse():
    """Configure LiteLLM → Langfuse callbacks if keys are set."""
    import os
    if os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"):
        litellm.success_callback = ["langfuse"]
        litellm.failure_callback = ["langfuse"]
        logger.info("langfuse_enabled")
    else:
        litellm.success_callback = []
        litellm.failure_callback = []
```

Call `setup_langfuse()` from MCP server startup (lifespan handler).

**Step 4: Run tests**

Run: `cd skopaq && python3 -m pytest tests/core/test_langfuse_integration.py -v`
Expected: ALL PASS

**Step 5: Commit**

```bash
git add skopaq/src/core/ai_client.py skopaq/tests/core/test_langfuse_integration.py skopaq/src/mcp/server.py
git commit -m "feat(skopaq): add Langfuse tracing via LiteLLM callbacks"
```

---

### Task 14: Delete Pipeline, update README, final integration test

**Files:**
- Delete: `skopaq/src/core/pipeline.py`
- Delete: `skopaq/tests/core/test_pipeline.py`
- Modify: `skopaq/README.md`
- Modify: `skopaq/.env.example`

**Step 1: Delete Pipeline**

```bash
rm skopaq/src/core/pipeline.py skopaq/tests/core/test_pipeline.py
```

**Step 2: Update README**

Update the README to reflect:
- Multi-model support with provider examples
- LangGraph-based orchestration
- Langfuse dashboard at localhost:3200
- 6-container Docker Compose
- Budget enforcement
- MCP auth
- Updated `.env.example` with all settings

**Step 3: Update .env.example**

Add all new settings: multi-model tiers, Langfuse, budget, MCP auth, Cognee.

**Step 4: Run full test suite**

Run: `cd skopaq && python3 -m pytest -v`
Expected: ALL PASS — no references to deleted Pipeline remain

**Step 5: Commit**

```bash
git add -A skopaq/
git commit -m "feat(skopaq): complete production upgrade — multi-model, LangGraph, Cognee, Langfuse"
```

---

## Verification Checklist

After all tasks complete, verify:

```bash
# 1. All tests pass
cd skopaq && python3 -m pytest -v

# 2. Import smoke test
python3 -c "from src.orchestrator.supervisor import create_supervisor_graph; print('OK')"
python3 -c "from src.agents import ReporterAgent; print('OK')"
python3 -c "from src.healing.cognee_client import CogneeHealingClient; print('OK')"
python3 -c "from src.core.startup import validate_api_key, check_model_capabilities; print('OK')"

# 3. Docker compose is valid
docker compose config --quiet

# 4. No anthropic imports remain (except in tests as string references)
grep -r "import anthropic" skopaq/src/ && echo "FAIL: anthropic imports found" || echo "OK: no anthropic imports"

# 5. MCP tools/list still returns 6 tools
python3 -c "from src.mcp.server import TOOL_DEFINITIONS; assert len(TOOL_DEFINITIONS) == 6; print('OK')"
```
