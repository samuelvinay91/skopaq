# Skopaq OSS Production Upgrade — Design Document

**Date**: 2026-03-17
**Status**: Approved
**Author**: BVK + Claude

## Overview

Upgrade the Skopaq OSS product from a simplified demo to production-grade infrastructure. Four changes bundled together because they all touch the AI call path:

1. **Multi-model via LiteLLM** — Support any AI provider (Anthropic, OpenAI, Google, Ollama, etc.)
2. **LangGraph supervisor** — Replace plain Python pipeline with production-grade LangGraph orchestration
3. **Cognee semantic memory** — Replace substring pattern matching with vector-based semantic search
4. **Langfuse tracing** — Self-hosted observability for every AI call and graph execution

Plus critical production gaps: budget enforcement, capability detection, MCP auth, startup validation, network access, streaming, and a reporter agent.

## Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Multi-model library | LiteLLM | 100+ providers, unified API, built-in cost tracking |
| Keep `anthropic` SDK? | No — LiteLLM-only | LiteLLM installs `anthropic` internally when needed |
| Model config | 3 env vars (model, fast, premium) | Simple, flat, sensible defaults |
| Fallback chains | No | Adds complexity, LiteLLM handles transient retries |
| Orchestration | LangGraph StateGraph + supervisor | Same production pattern as monorepo |
| Checkpointing | AsyncPostgresSaver (PostgreSQL) | Durable execution, crash recovery |
| Healing memory | Cognee semantic search | Vector similarity > substring matching |
| Tracing | Self-hosted Langfuse | No cloud dependency, full data sovereignty |
| Langfuse hosting | In main docker-compose | One `docker compose up` starts everything |
| Local model support | Yes — with capability detection | Warn on gaps, graceful degradation |
| MCP auth | Optional API key | Safe for teams sharing an instance |

## Docker Compose Stack (6 Containers)

```yaml
services:
  skopaq:      # Python core — agents, LangGraph supervisor, MCP server, CLI
  postgres:    # pgvector — checkpoints, healing patterns, embeddings
  redis:       # Cache for pattern store
  cognee:      # Semantic memory (ECL pipeline)
  falkordb:    # Graph DB backend for Cognee
  langfuse:    # Self-hosted tracing dashboard (shares postgres)
```

## Multi-Model Architecture

### LiteLLM Integration

Replace `AIClient` (Anthropic-only) with LiteLLM `completion()`:

```python
import litellm

# Same call works with ANY provider
response = litellm.completion(
    model="claude-sonnet-4-5",           # Anthropic
    # model="gpt-4o",                     # OpenAI
    # model="ollama/llama3.3",            # Local
    messages=[...],
)
```

### Three-Tier Model Routing

```bash
SKOPAQ_MODEL=claude-sonnet-4-5          # standard (default for all tiers)
SKOPAQ_FAST_MODEL=claude-haiku-4-5      # fast — simple tasks
SKOPAQ_PREMIUM_MODEL=claude-opus-4-5    # premium — complex reasoning + vision
```

If only `SKOPAQ_MODEL` is set, fast and premium default to the same model.

### Agent Tier Mapping

| Agent | Tier | Why |
|-------|------|-----|
| AutoDiscoveryAgent | `premium` | Vision + page understanding |
| TestPlannerAgent | `standard` | Test logic generation |
| NLPTestCreator | `standard` | NLP → test spec |
| UITesterAgent | `fast` | Simple step execution |
| APITesterAgent | `fast` | Response validation |
| SelfHealerAgent | `premium` | Complex failure diagnosis |
| ReporterAgent | `fast` | Report formatting |

### Capability Detection

At startup, validate model capabilities:

```python
# Check at startup
if not litellm.supports_vision(settings.premium_model):
    logger.warning(
        "Premium model does not support vision. "
        "Discovery will use text-only analysis (reduced accuracy)."
    )
```

Capabilities checked:
- `supports_vision` — required for screenshot-based discovery
- `supports_function_calling` — required for structured JSON output
- Model existence — fail fast if model name is invalid

### Hybrid Local + Cloud Config

Best-of-both-worlds for cost optimization:

```bash
# Mostly free — only pay for vision + healing
SKOPAQ_FAST_MODEL=ollama/llama3.3           # free — UI/API test steps
SKOPAQ_MODEL=claude-haiku-4-5               # $0.25/M — planning, generation
SKOPAQ_PREMIUM_MODEL=claude-sonnet-4-5      # $3/M — discovery, healing
```

### Graceful Degradation

When a model lacks required capability:
- **No vision → DOM-only discovery**: Parse HTML structure instead of screenshots. Less accurate but functional.
- **Weak JSON → retry with extraction**: If JSON parse fails, retry with explicit extraction prompt.
- **No function calling → text-mode**: Fall back to text responses with JSON extraction.

## LangGraph Supervisor

### State Schema

```python
class SupervisorState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    next_agent: str | None
    task_complete: bool
    results: dict
    current_phase: str  # discovery, planning, execution, healing, reporting
    iteration: int
    app_url: str | None
    test_plan: list[dict] | None
    test_results: list[dict] | None
    failures: list[dict] | None
    passed_count: int
    failed_count: int
    total_cost: float
    error: str | None
```

### Graph Structure

```
[START]
   |
   v
+-----------+
| supervisor|<---------+
+-----------+          |
   |                   |
   v                   |
(route_to_agent)       |
   |                   |
+--+--+--+--+--+--+   |
|  |  |  |  |  |  |   |
v  v  v  v  v  v  v   |
AD TP UT AT SH RP NLP |
|  |  |  |  |  |  |   |
+--+--+--+--+--+--+   |
   |                   |
   +-------------------+
   |
   v (when done)
 [END]
```

Agents: AutoDiscovery, TestPlanner, UITester, APITester, SelfHealer, Reporter, NLPTestCreator

### Checkpointing

- `AsyncPostgresSaver` with PostgreSQL (same DB as patterns/embeddings)
- `MemorySaver` fallback for development (no DATABASE_URL)
- Checkpoint cleanup job (30-day retention, runs daily)
- Crash recovery — resumes from last checkpoint

## Cognee Semantic Memory

### What It Replaces

Current `PatternStore` uses substring matching:
- `"button not found"` does NOT match `"submit btn missing"`

Cognee uses vector embeddings:
- `"button not found"` MATCHES `"submit btn missing"` (semantic similarity)

### Simplified Client (~150 lines)

```python
class CogneeHealingClient:
    async def store_pattern(error_type, error_message, fix_applied) -> str
    async def find_similar(error_message, limit=5, threshold=0.7) -> list[dict]
    async def record_outcome(pattern_id, success: bool) -> None
```

### Healing Loop (Closed)

```
Test fails → SelfHealer queries Cognee for similar past failures
  → Found? Apply fix → Re-run test
    → Passed? record_outcome(success=True) → confidence increases
    → Failed? record_outcome(success=False) → confidence decreases
  → Not found? LLM diagnoses → Apply fix → Store new pattern in Cognee
```

Patterns below 30% success rate are excluded from future searches.

### PatternStore Upgrade

```python
class PatternStore:
    def __init__(self, database=None, cognee_client=None):
        self._cognee = cognee_client   # semantic search (primary)
        self._cache = []               # substring fallback

    async def find_patterns(self, failure_type, error_msg):
        if self._cognee:
            return await self._cognee.find_similar(error_msg)  # semantic
        return self._substring_match(failure_type, error_msg)  # fallback
```

## Langfuse Tracing (Self-Hosted)

### Two Tracing Layers

1. **LiteLLM callbacks** — Automatic per-AI-call tracing (model, tokens, cost, latency)
   ```python
   litellm.success_callback = ["langfuse"]
   litellm.failure_callback = ["langfuse"]
   ```

2. **LangGraph callbacks** — Full graph execution tracing (node transitions, state, per-agent spans)
   ```python
   from langfuse.callback import CallbackHandler
   handler = CallbackHandler()
   result = await graph.ainvoke(state, config={"callbacks": [handler]})
   ```

### What You See in Langfuse Dashboard

- Every AI call: model, tokens, cost, latency, prompt/response
- Pipeline runs as traces with per-agent spans
- Cost breakdown by agent and model tier
- Error rates and failure patterns
- Token usage trends over time

### Config

```bash
# Auto-configured for self-hosted (localhost:3200)
LANGFUSE_PUBLIC_KEY=pk-lf-local
LANGFUSE_SECRET_KEY=sk-lf-local
LANGFUSE_HOST=http://langfuse:3000
```

Langfuse container shares the same PostgreSQL as Skopaq.

## Production Gaps Fixed

### Budget Enforcement

```bash
SKOPAQ_BUDGET_LIMIT=5.00  # USD per pipeline run (default $5)
```

`_call_ai()` tracks cumulative cost via `litellm.completion_cost()`. Raises `BudgetExceededError` when limit hit. Prevents runaway spending.

### Startup Validation

On `docker compose up`, the skopaq container:
1. Checks PostgreSQL connectivity
2. Validates API key with a 1-token LiteLLM call
3. Checks model capabilities (vision, JSON mode)
4. Warns about any issues before accepting MCP connections

Fail fast with clear error messages.

### MCP Authentication

```bash
SKOPAQ_MCP_API_KEY=your-secret-key  # optional — disabled if not set
```

When set, all MCP requests must include `Authorization: Bearer <key>`.

### Target App Network Access

```yaml
# docker-compose.yml
skopaq:
  extra_hosts:
    - "host.docker.internal:host-gateway"
```

Users can test apps on their host machine:
```
"Discover my app at http://host.docker.internal:3000"
```

### Reporter Agent

Lightweight agent that generates:
- JSON report (machine-readable)
- Markdown report (human-readable)
- Summary with pass/fail/healed counts, timing, cost breakdown

### MCP Streaming

Long-running operations (discovery, full pipeline) send progress notifications:
```json
{"jsonrpc": "2.0", "method": "notifications/progress", "params": {"token": "...", "progress": 3, "total": 20, "message": "Discovered 3/20 pages"}}
```

## File Changes

### New Files

| File | Purpose |
|------|---------|
| `src/orchestrator/supervisor.py` | LangGraph StateGraph + supervisor node |
| `src/orchestrator/checkpointer.py` | AsyncPostgresSaver + MemorySaver fallback |
| `src/healing/cognee_client.py` | Simplified Cognee integration |
| `src/agents/reporter.py` | Report generation agent |
| `docker-compose.yml` | Updated — 6 containers with Langfuse |

### Modified Files

| File | Change |
|------|--------|
| `src/core/ai_client.py` | LiteLLM + tiers (rewrite) |
| `src/core/config.py` | Add fast_model, premium_model, budget, MCP auth settings |
| `src/agents/base.py` | Add `tier` param to `_call_ai()`, budget tracking |
| `src/healing/pattern_store.py` | Add Cognee client integration |
| `src/mcp/server.py` | Auth middleware, streaming support |
| `src/mcp/tools.py` | Route through LangGraph instead of Pipeline |
| `pyproject.toml` | Replace `anthropic` with `litellm`, add `langgraph`, `langfuse` |
| `.env.example` | Add all new settings |
| `Dockerfile` | Add Langfuse env vars |

### Deleted Files

| File | Reason |
|------|--------|
| `src/core/pipeline.py` | Replaced by LangGraph supervisor |

## User Experience

### Setup (< 2 minutes)

```bash
git clone https://github.com/skopaq/skopaq
cd skopaq
cp .env.example .env    # add API key for any provider
docker compose up -d    # 6 containers, full system

# Add to Claude Code / Cursor
# .claude/mcp.json or .cursor/mcp.json:
# { "mcpServers": { "skopaq": { "url": "http://localhost:3100/mcp" } } }
```

### IDE Integration

From Claude Code or Cursor:
- "Discover and test my app at host.docker.internal:3000"
- "Heal the failing login test"
- "Export tests as Playwright TypeScript"
- "Show test suite health and cost breakdown"

### Langfuse Dashboard

Open `http://localhost:3200` — see all AI calls, pipeline runs, costs, errors.

### Example .env

```bash
# Required — at least one provider key
ANTHROPIC_API_KEY=sk-ant-...
# OPENAI_API_KEY=sk-...
# GEMINI_API_KEY=...

# Model tiers (defaults to SKOPAQ_MODEL for all)
SKOPAQ_MODEL=claude-sonnet-4-5
SKOPAQ_FAST_MODEL=claude-haiku-4-5
SKOPAQ_PREMIUM_MODEL=claude-sonnet-4-5

# Or use local models
# SKOPAQ_FAST_MODEL=ollama/llama3.3
# SKOPAQ_MODEL=ollama/llama3.3
# SKOPAQ_PREMIUM_MODEL=claude-sonnet-4-5  # vision still needs cloud

# Budget
SKOPAQ_BUDGET_LIMIT=5.00

# MCP auth (optional)
# SKOPAQ_MCP_API_KEY=your-secret

# Database (auto-configured from docker-compose)
DATABASE_URL=postgresql://skopaq:skopaq@postgres:5432/skopaq
REDIS_URL=redis://redis:6379/0

# Langfuse (auto-configured for self-hosted)
LANGFUSE_PUBLIC_KEY=pk-lf-local
LANGFUSE_SECRET_KEY=sk-lf-local
LANGFUSE_HOST=http://langfuse:3000
```
