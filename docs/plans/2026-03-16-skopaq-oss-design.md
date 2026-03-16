# Skopaq Open-Source — Design Document

**Date**: 2026-03-16
**Status**: Approved
**Author**: BVK + Claude

## Overview

Extract the autonomous E2E test automation pipeline from the Skopaq monorepo into a standalone open-source product. Users point it at a web app and get production-ready tests that self-heal when they break.

## Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Package name | `skopaq` | Same brand, natural upgrade path to SaaS |
| Distribution | CLI + Python library | CLI for quick use, library for CI/CD |
| User interface | MCP server (primary) + CLI (fallback) | IDE-native experience via Claude Code/Cursor |
| Deployment | Docker Compose only | Production-grade from day one |
| Pipeline scope | Full (discover → generate → export → execute → heal) | Self-healing is the differentiator |
| Infrastructure | Anthropic API + Postgres + Redis + Cognee + FalkorDB | Semantic healing memory requires Cognee |
| License | AGPL-3.0 | Protects against cloud providers wrapping as SaaS |
| Repo | `skopaq/skopaq` (new public repo) | Clean separation from private monorepo |
| Extraction approach | Extract & Refactor from monorepo | Battle-tested code, mechanical extraction |

## Pipeline

```
URL → Discover → Generate → Export → Execute → Heal (retry up to 3x) → Report
```

### Stage 1: Discover
- **Agent**: AutoDiscoveryAgent
- **Input**: App URL
- **Output**: List of discovered routes, forms, flows, interactive elements
- **Tech**: Playwright headless browser, Claude vision for page understanding

### Stage 2: Generate
- **Agent**: TestPlannerAgent + NLPTestCreator
- **Input**: Discovered flows
- **Output**: TestSpec objects (internal representation)
- **Tech**: Claude API for test logic generation

### Stage 3: Export
- **Engine**: ExportEngine + framework-specific templates
- **Input**: TestSpec objects
- **Output**: Ready-to-run test files (Playwright, Pytest, Jest, Selenium, etc.)
- **Tech**: Jinja2 templates, 6 languages, 11 frameworks

### Stage 4: Execute
- **Agent**: UITesterAgent + APITesterAgent
- **Input**: Generated test files
- **Output**: Pass/fail results, screenshots, error traces
- **Tech**: Playwright execution inside Docker

### Stage 5: Heal
- **Agent**: SelfHealerAgent
- **Input**: Failed test + error context
- **Output**: Fixed test with updated selectors/assertions/waits
- **Tech**: Claude API + Cognee semantic search for past patterns
- **Retry**: Up to 3 attempts per failed test

## Docker Compose Stack

```yaml
services:
  skopaq:      # Python core — agents, MCP server, CLI
  postgres:    # State, test history, pgvector embeddings
  redis:       # Cache for healing patterns
  cognee:      # Semantic memory (failure pattern learning)
  falkordb:    # Graph DB backend for Cognee
```

5 containers. Playwright bundled inside `skopaq` container.

## MCP Tools

| Tool | Description |
|---|---|
| `skopaq_discover` | Crawl app, return discovered flows |
| `skopaq_generate` | Generate test specs from flows |
| `skopaq_export` | Convert specs to framework code |
| `skopaq_run` | Execute tests, return results |
| `skopaq_heal` | Analyze failures, apply fixes |
| `skopaq_status` | Show current test suite health |
| `skopaq_history` | Past runs, healing patterns |

## CLI Commands

```bash
docker exec skopaq skopaq discover http://localhost:3000
docker exec skopaq skopaq generate --framework playwright-ts
docker exec skopaq skopaq run
docker exec skopaq skopaq heal
docker exec skopaq skopaq export --format pytest --pattern page-object
```

## Modules Extracted from Monorepo

### Agents (6 from original 30+)
| Agent | Source | Purpose |
|---|---|---|
| BaseAgent | `src/agents/base.py` | Abstract base, AI client |
| AutoDiscoveryAgent | `src/agents/auto_discovery.py` | Web crawling |
| TestPlannerAgent | `src/agents/test_planner.py` | Flow → test plan |
| NLPTestCreator | `src/agents/nlp_test_creator.py` | NLP → TestSpec |
| SelfHealerAgent | `src/agents/self_healer.py` | Fix broken tests |
| UITesterAgent | `src/agents/ui_tester.py` | Execute UI tests |
| APITesterAgent | `src/agents/api_tester.py` | Execute API tests |

### Export (full module)
- ExportEngine, 7 template classes, 6 languages, 11 frameworks

### Infrastructure adapters (new, replacing SaaS deps)
| Monorepo | Open-source replacement |
|---|---|
| OpenRouter (300+ models) | Direct Anthropic SDK |
| Supabase client | Direct psycopg |
| Kafka events | Removed |
| LangGraph supervisor | Simple pipeline orchestrator |
| Clerk auth | None (local tool) |
| A2A protocol | Removed (single process) |

## Repo Structure

```
skopaq/
├── src/
│   ├── agents/           # 6 core agents
│   ├── export/           # Test export engine + templates
│   ├── core/             # State, config, AI client
│   ├── mcp/              # MCP server + tool definitions
│   ├── storage/          # PostgreSQL + Redis adapters
│   ├── healing/          # Cognee client + pattern storage
│   └── cli.py            # CLI entry point
├── tests/                # Unit + integration tests
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── .env.example
├── LICENSE               # AGPL-3.0
└── README.md
```

## User Experience

### Setup (< 2 minutes)
```bash
git clone https://github.com/skopaq/skopaq
cd skopaq
cp .env.example .env     # add ANTHROPIC_API_KEY
docker compose up -d
```

### MCP Integration (primary)
Add to Claude Code / Cursor config:
```json
{
  "mcpServers": {
    "skopaq": { "url": "http://localhost:3100/mcp" }
  }
}
```

Then from IDE: "Crawl my app at localhost:3000 and generate Playwright tests"

### Output
- Test files in `./output/tests/`
- Reports in `./output/reports/` (JSON + markdown)
- Healing history persisted in PostgreSQL

## Success Criteria for v1

1. User can `docker compose up` and have a working system in < 2 minutes
2. Discover flows on a real web app (e.g., TodoMVC, a Next.js starter)
3. Generate valid, runnable Playwright TypeScript tests
4. Execute tests and capture pass/fail with screenshots
5. Self-heal at least selector-change failures automatically
6. All interaction works through MCP from Claude Code
7. Test against N real-world apps to prove reliability

## Future Enhancements (post-v1)

- Web dashboard for viewing results
- GitHub Actions integration
- More AI providers (OpenAI, Google)
- Team collaboration features
- Visual regression testing
- Performance testing agent
- Observability (Prometheus + Grafana)
