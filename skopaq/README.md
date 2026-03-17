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
cp .env.example .env   # add your ANTHROPIC_API_KEY
docker compose up -d
```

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

## Configuration

Set in `.env` (see `.env.example`):

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `ANTHROPIC_API_KEY` | Yes | — | Your Anthropic API key |
| `SKOPAQ_MODEL` | No | `claude-sonnet-4-5` | Claude model to use |
| `DATABASE_URL` | No | postgres://skopaq:skopaq@postgres:5432/skopaq | PostgreSQL connection |
| `REDIS_URL` | No | redis://redis:6379/0 | Redis connection |
| `SKOPAQ_HEADLESS` | No | `true` | Run browser headless |
| `SKOPAQ_MAX_PAGES` | No | `20` | Max pages to discover |
| `SKOPAQ_MAX_HEAL_ATTEMPTS` | No | `3` | Max healing retries per test |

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
│                    Pipeline Orchestrator                  │
│              discover → plan → execute → heal            │
└──────────────────────┬──────────────────────────────────┘
                       │
       ┌───────────────┼───────────────┐
       ▼               ▼               ▼
┌─────────────┐ ┌─────────────┐ ┌─────────────┐
│ Auto        │ │ Test        │ │ Self-Healer │
│ Discovery   │ │ Planner     │ │ Agent       │
├─────────────┤ ├─────────────┤ ├─────────────┤
│ Playwright  │ │ NLP Test    │ │ Pattern     │
│ + Vision    │ │ Creator     │ │ Store       │
└─────────────┘ └─────────────┘ └─────────────┘
       │               │               │
       ▼               ▼               ▼
┌─────────────┐ ┌─────────────┐ ┌─────────────┐
│ UI Tester   │ │ API Tester  │ │ Export      │
│ Agent       │ │ Agent       │ │ Engine      │
└─────────────┘ └─────────────┘ └─────────────┘
```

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
