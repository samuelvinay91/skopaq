# Skopaq

Autonomous E2E test automation. Point it at a web app, get production-ready tests that self-heal when they break.

```
URL → Discover → Generate → Export → Execute → Heal → Report
```

## What It Does

- **Discover** — Crawls your app with Playwright + Claude Vision to find routes, forms, and flows
- **Generate** — Creates test specs from discovered flows using AI
- **Export** — Converts specs to framework code (Playwright, Pytest, Jest, Cypress, Selenium, and more)
- **Execute** — Runs UI and API tests, captures screenshots and traces
- **Heal** — Analyzes failures and fixes broken selectors/assertions automatically (up to 3 retries)
- **Report** — JSON + Markdown reports with pass/fail, timing, and healing history

## Quick Start (< 2 minutes)

```bash
git clone https://github.com/skopaq/skopaq
cd skopaq
cp .env.example .env   # add at least one AI provider key
docker compose up -d
```

Any LiteLLM-compatible provider works — Anthropic, OpenAI, Google Gemini, local Ollama, etc.

## MCP Integration (Primary Interface)

Add to your Claude Code or Cursor config:

```json
{
  "mcpServers": {
    "skopaq": { "url": "http://localhost:3100/mcp" }
  }
}
```

Then from your IDE:

> "Crawl my app at localhost:3000 and generate Playwright tests"

### MCP Tools

| Tool | Description |
|------|-------------|
| `skopaq_discover` | Crawl app, return discovered flows |
| `skopaq_generate` | Generate test specs from flows |
| `skopaq_export` | Convert specs to framework code |
| `skopaq_run` | Execute tests, return results |
| `skopaq_heal` | Analyze failures, apply fixes |
| `skopaq_status` | Show current test suite health |

## CLI

```bash
# Discover flows
docker exec skopaq skopaq discover http://localhost:3000

# Run full pipeline (discover + generate + execute + heal)
docker exec skopaq skopaq run http://localhost:3000

# Export to a specific framework
docker exec skopaq skopaq export --framework playwright-ts

# Start the MCP server
docker exec skopaq skopaq serve
```

## Docker Compose Stack

| Service | Image | Purpose |
|---------|-------|---------|
| `skopaq` | Python 3.12 + Playwright | Core agents, MCP server, CLI |
| `postgres` | pgvector/pgvector:pg16 | State, test history, pattern storage |
| `redis` | redis:7-alpine | Cache for healing patterns |
| `cognee` | cognee/cognee:latest | Semantic memory (failure pattern learning) |
| `falkordb` | falkordb/falkordb:latest | Graph DB backend for Cognee |
| `langfuse` | langfuse/langfuse:latest | LLM observability and tracing |

## Configuration

Set in `.env` (see `.env.example`):

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | * | — | Anthropic key (or any LiteLLM-supported provider key) |
| `SKOPAQ_MODEL` | No | `claude-sonnet-4-5` | Default model (any LiteLLM model ID) |
| `SKOPAQ_FAST_MODEL` | No | = `SKOPAQ_MODEL` | Fast/cheap tier (discovery, classification) |
| `SKOPAQ_PREMIUM_MODEL` | No | = `SKOPAQ_MODEL` | Premium tier (complex healing, analysis) |
| `SKOPAQ_API_BASE` | No | — | Optional OpenAI-compatible base URL passed through to LiteLLM |
| `SKOPAQ_BUDGET_LIMIT` | No | `5.00` | Max spend per run (USD) |
| `SKOPAQ_MCP_API_KEY` | No | — | Bearer token for MCP auth (disabled if unset) |
| `DATABASE_URL` | No | postgres://skopaq:skopaq@postgres:5432/skopaq | PostgreSQL connection |
| `REDIS_URL` | No | redis://redis:6379/0 | Redis connection |
| `SKOPAQ_HEADLESS` | No | `true` | Run browser headless |
| `SKOPAQ_MAX_PAGES` | No | `20` | Max pages to discover |
| `SKOPAQ_MAX_HEAL_ATTEMPTS` | No | `3` | Max healing retries per test |
| `LANGFUSE_PUBLIC_KEY` | No | — | Langfuse public key for LLM tracing |
| `LANGFUSE_SECRET_KEY` | No | — | Langfuse secret key |
| `LANGFUSE_HOST` | No | `http://langfuse:3000` | Langfuse server URL |

\* At least one AI provider key required. Supports `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, or any LiteLLM-compatible key.

### Multi-Model Support

Skopaq uses [LiteLLM](https://docs.litellm.ai/) for model routing. You can mix providers across tiers:

```bash
# Use Claude for complex tasks, Ollama for fast ones
SKOPAQ_FAST_MODEL=ollama/llama3.3
SKOPAQ_MODEL=claude-sonnet-4-5
SKOPAQ_PREMIUM_MODEL=claude-sonnet-4-5
```

Governed OpenAI-compatible routing through Tuning Engines:

```bash
OPENAI_API_KEY=sk-te-...
SKOPAQ_API_BASE=https://api.tuningengines.com/v1
SKOPAQ_MODEL=openai/gpt-5.4-mini
SKOPAQ_FAST_MODEL=openai/gpt-5.4-mini
SKOPAQ_PREMIUM_MODEL=openai/gpt-5.4
```

Skopaq still owns the LangGraph testing workflow, MCP tools, Playwright
execution, healing loop, and memory services. Tuning Engines adds centralized
model access, tenant policy, traces, approvals, and usage reporting at the model
endpoint.

Local models via Ollama work for discovery and classification. Cloud models recommended for healing and code generation.

## Supported Export Frameworks

| Language | Frameworks |
|----------|-----------|
| TypeScript | Playwright, Cypress, Jest |
| Python | Pytest, Selenium |
| Java | JUnit + Selenium |
| C# | NUnit + Selenium |
| Ruby | RSpec + Capybara |
| Go | Go test + Rod |

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│               LangGraph Supervisor                       │
│         routes to agents based on pipeline phase         │
└──────────────────────┬──────────────────────────────────┘
                       │
       ┌───────────────┼───────────────┐
       ▼               ▼               ▼
┌─────────────┐ ┌─────────────┐ ┌─────────────┐
│ Auto        │ │ Test        │ │ Self-Healer │
│ Discovery   │ │ Planner     │ │ Agent       │
├─────────────┤ ├─────────────┤ ├─────────────┤
│ Playwright  │ │ NLP Test    │ │ Cognee      │
│ + Vision    │ │ Creator     │ │ Patterns    │
└─────────────┘ └─────────────┘ └─────────────┘
       │               │               │
       ▼               ▼               ▼
┌─────────────┐ ┌─────────────┐ ┌─────────────┐
│ UI Tester   │ │ API Tester  │ │ Export      │
│ Agent       │ │ Agent       │ │ Engine      │
└─────────────┘ └─────────────┘ └─────────────┘
       │               │               │
       └───────────────┴───────────────┘
                       ▼
               ┌─────────────┐
               │  Reporter   │
               │  Agent      │
               └─────────────┘
```

The supervisor is a compiled LangGraph `StateGraph` that routes between 7 agent nodes. Each agent runs, updates shared state, and returns control to the supervisor for the next routing decision. State is checkpointed after every node for durability.

## Development

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Lint
ruff check src/ tests/

# Run MCP server locally
python -m src.cli serve
```

## License

AGPL-3.0 — see [LICENSE](LICENSE).

## Contributing

1. Fork the repo
2. Create a feature branch (`git checkout -b feat/my-feature`)
3. Write tests first, then implement
4. Run `pytest` and `ruff check`
5. Open a PR

All contributions are welcome. Please ensure tests pass and code follows the existing style.
