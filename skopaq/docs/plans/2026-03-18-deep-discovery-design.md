# Deep Discovery System — Design Document

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:writing-plans to create the implementation plan from this design.

**Goal:** Build a hierarchical, graph-first web app exploration system that autonomously discovers all user workflows, builds a persistent state-flow graph, and generates comprehensive test specs — with cross-run learning.

**Architecture:** Three-pass discovery (breadth scan → deep exploration → workflow synthesis) centered on a persistent ExplorationGraph. Progressive interaction model adapts to user context (interactive QA vs autonomous CI/CD). Vision-optional with DOM-based fallbacks.

**Tech Stack:** Python, Playwright, Crawlee, LiteLLM (existing AI client), PostgreSQL (existing DB)

---

## Context & Motivation

No existing tool (Browser-Use, Skyvern, Stagehand, Crawl4AI, or any commercial testing platform) solves autonomous app exploration. Every tool is task-execution focused — "do X" — not exploration-focused — "discover everything this app can do." The commercial testing industry (Testim, Mabl, Applitools, QA Wolf) relies on human-guided test creation because autonomous discovery remains unsolved.

Skopaq's current AutoDiscovery does a shallow breadth crawl (20 pages max) with Claude Vision classification. The enhanced system goes deeper: interactive element exploration, state-flow graph building, workflow synthesis, and cross-run learning.

### Primary Use Case

QA team tool — user points Skopaq at their own staging app. They have credentials, know critical flows, and want maximum automated test coverage. Budget: $12-22 per run for a 200-page app.

---

## 1. ExplorationGraph Data Model

The persistent graph is the single source of truth for app understanding.

### PageNode

```python
@dataclass
class PageNode:
    id: str                          # hash of URL + DOM structure
    url: str
    page_type: str                   # "auth", "dashboard", "product_list", "form", "detail", etc.
    title: str
    dom_hash: str                    # structural hash (ignores dynamic content)
    screenshot_b64: str | None
    elements: list[Element]          # all interactive elements
    exploration_coverage: float      # explored_elements / total_elements (0.0-1.0)
    priority: float                  # LLM-assigned importance (0.0-1.0)
    depth: int                       # hops from root
    requires_auth: bool
    status: str                      # "discovered", "explored", "error", "removed"
    discovered_at: str
    last_visited_at: str
```

### Element

```python
@dataclass
class Element:
    selector: str
    element_type: str                # "button", "link", "input", "form", "select"
    label: str                       # human-readable (button text, placeholder, aria-label)
    explored: bool                   # has this element been interacted with?
    state_changing: bool             # does interaction change app state?
```

### Transition (edge)

```python
@dataclass
class Transition:
    id: str
    source_node_id: str
    target_node_id: str
    action: Action
    preconditions: list[str]         # e.g., "logged_in", "cart_not_empty"
    postconditions: list[str]        # e.g., "item_added_to_cart"
    is_destructive: bool             # "place order", "delete account"
    reliability_score: float         # 0.0-1.0, updated by Pass 6
    execution_count: int             # how many times traversed
    last_status: str                 # "passed", "failed", "flaky", "untested"
    discovered_at: str
```

### Action

```python
@dataclass
class Action:
    type: str                        # "click", "fill", "submit", "navigate", "scroll"
    element_selector: str
    input_value: str | None
    element_label: str
```

### Workflow (synthesized from graph paths)

```python
@dataclass
class Workflow:
    name: str                        # "Checkout flow", "User registration"
    description: str
    steps: list[Transition]          # ordered sequence of edges
    priority: float
    assertions: list[dict]           # mined from postconditions
    test_specs: list[TestSpec]       # generated tests
```

### LearnedPattern (self-learning edge cases)

```python
@dataclass
class LearnedPattern:
    trigger: str                     # what was observed (selector, content, error)
    classification: str              # LLM classification ("captcha_barrier", "dismissable_overlay")
    action: str                      # "skip", "dismiss", "retry", "flag"
    confidence: float                # grows with encounters (3+ = locked)
    source_run_id: str               # which run first learned this
```

### ExplorationGraph

```python
class ExplorationGraph:
    app_url: str
    app_id: str                      # stable ID from domain
    nodes: list[PageNode]
    edges: list[Transition]
    workflows: list[Workflow]
    learned_patterns: list[LearnedPattern]

    # Core operations
    add_node(page_node) -> str
    add_edge(transition) -> str
    find_node(url, dom_hash) -> PageNode | None
    get_unexplored_elements(node_id) -> list[Element]
    get_coverage() -> float

    # Graph analysis (Pass 3)
    find_paths(start, end) -> list[list[Transition]]
    find_critical_paths() -> list[Workflow]
    find_crud_cycles() -> list[Workflow]
    find_form_chains() -> list[Workflow]

    # Persistence
    save(db) -> None
    load(db, app_id) -> ExplorationGraph
    diff(other) -> GraphDiff

    # Serialization
    to_dict() -> dict
    to_mermaid() -> str
```

### State Equivalence

When are two page states "the same node"?

- **Same URL + same structural DOM hash** → same node (update `last_visited_at`)
- **Same URL + different DOM hash** → new node variant (UI changed)
- **New URL** → new node
- **Missing URL (404)** → mark existing node as `status="removed"`, keep history

Dynamic content (timestamps, usernames, session IDs) is stripped before DOM hashing.

### DB Schema

```sql
CREATE TABLE exploration_graphs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    app_url TEXT NOT NULL,
    app_id TEXT NOT NULL,
    run_id UUID REFERENCES pipeline_runs(id),
    nodes JSONB NOT NULL DEFAULT '[]',
    edges JSONB NOT NULL DEFAULT '[]',
    workflows JSONB NOT NULL DEFAULT '[]',
    learned_patterns JSONB NOT NULL DEFAULT '[]',
    coverage FLOAT DEFAULT 0.0,
    page_count INT DEFAULT 0,
    edge_count INT DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX idx_exploration_graphs_app_id ON exploration_graphs(app_id);
CREATE INDEX idx_exploration_graphs_run_id ON exploration_graphs(run_id);
```

---

## 2. Six-Pass Pipeline

### Pass 1: Breadth Scan (~30s, ~$1-2)

Uses existing `AutoDiscoveryAgent` + `SkopaqCrawler`, enhanced to build the initial graph.

```
Input:  URL, max_pages (default 200), budget
Output: ExplorationGraph (shallow — nodes with elements, edges from links)

Steps:
1. Crawlee adaptive crawl (existing) — HTTP for static, Playwright for JS
2. Per-page: extract elements, classify page type
   - With vision: screenshot → LLM classification (~95% accuracy)
   - Without vision: DOM text + URL + title → LLM classification (~80% accuracy)
3. Build graph: each page → PageNode, each link → Transition(type="navigate")
4. Auth detection (existing 6-signal heuristic)
5. LLM priority scoring per node:
   - Forms, checkout, auth → high (0.8-1.0)
   - CRUD pages, settings → medium (0.5-0.7)
   - Static content, about/terms → low (0.1-0.4)
6. If --resume: load previous graph, merge (keep existing nodes, add new)
```

**Progressive interaction point #1:**
```
"Found 47 pages across 8 sections:
  - Auth (2 pages) ← auth detected, credentials needed
  - Products (12 pages)
  - Cart/Checkout (5 pages) ← high priority
  - Settings (8 pages)
  - Admin (6 pages)
  - Static (14 pages) ← low priority

Credentials? [--user/--pass or skip]
Focus areas? [default: all with priority > 0.5]"
```

### Pass 2: Deep Exploration (~2-5min, ~$5-10)

New `DeepExplorerAgent` interacts with every element on high-priority pages.

```
Input:  ExplorationGraph + browser session (with auth cookies if provided)
Output: Enriched graph (new nodes, new edges, element coverage, API intercepts)

Per high-priority node:
1. Navigate to page
2. For each unexplored interactive element:
   a. LLM: "Worth exploring?" → skip decorative elements
   b. Snapshot DOM state (hash + optional screenshot)
   c. Interact:
      - Buttons/links → click
      - Text inputs → fill with realistic LLM-generated data
      - Forms → fill all fields + submit
      - Selects/checkboxes → toggle
   d. Observe result:
      - New page → new node + edge
      - Same page, content changed → state transition edge
      - Modal/overlay → inline state change
      - Error/validation → record as assertion opportunity
      - Unexpected → LLM classifies → LearnedPattern
   e. Capture network requests (XHR/fetch) → API discovery metadata
   f. Mark element explored
   g. Navigate back, continue
3. Update exploration_coverage
4. Budget check: stop if exhausted, save partial progress
```

**Key behaviors:**
- **Auth execution**: AuthExecutor performs login once, maintains session cookies
- **Realistic form data**: LLM generates contextual data from field labels (email → test@example.com)
- **Destructive action detection**: LLM classifies before executing; skip by default
- **Cycle detection**: If interaction produces known DOM hash, skip further exploration
- **Network interception**: Records API endpoints as metadata on edges
- **Learned patterns**: Check graph's LearnedPattern list before LLM classification

**Progressive interaction point #2:**
```
"Payment form found at /checkout. Should I:
  a) Skip (don't submit payment forms)
  b) Fill with test card (4242...)
  c) Fill but don't submit"
```

### Pass 3: Workflow Synthesis (~30s, ~$2-3)

New `WorkflowSynthesizer` analyzes the graph to extract user workflows.

```
Input:  Enriched ExplorationGraph + previous graph (if --resume)
Output: Ranked Workflows with assertions and TestSpecs

Steps:
1. Graph analysis — find meaningful paths:
   a. Critical paths: start → goal sequences (login → core feature → outcome)
   b. Form chains: sequential form submissions (registration, checkout, onboarding)
   c. CRUD cycles: create → read → update → delete per entity
   d. Error paths: form submissions with bad data
   e. Edge cases: deep pages reachable only through specific sequences

2. LLM workflow ranking:
   - Business criticality (checkout > about page)
   - Complexity (multi-step > single click)
   - Fragility (forms with validation > static navigation)
   - Coverage gap (not tested in previous runs)

3. Assertion mining per workflow step:
   - "After login, dashboard should be visible"
   - "After add to cart, cart count increments"
   - "After empty email submit, error message appears"
   Based on observed postconditions from Pass 2

4. TestSpec generation:
   - Each workflow → 1 happy-path test + N edge-case tests
   - Steps from graph edges (action + target)
   - Assertions from mined postconditions
   - Tags from workflow category

5. Cross-run diff (if previous graph exists):
   - New pages → "needs testing"
   - Removed pages → "tests may break"
   - Changed elements → "verify tests"
   - New workflows → "suggest new tests"
```

**Progressive interaction point #3:**
```
"Synthesized 12 workflows:
  1. ★★★ User login + dashboard (5 steps, 3 assertions)
  2. ★★★ Search → cart → checkout (8 steps, 6 assertions)
  3. ★★☆ Registration with validation (6 steps, 4 assertions)
  ...

  Generate tests for all? Or select specific workflows?

  Changes since last run:
  - 3 new pages found
  - 2 pages changed (checkout has new field)
  - 4 new tests suggested"
```

### Pass 4: Test Execution (~1-3min, ~$3-5)

Existing `UITesterAgent`, unchanged. Receives TestSpecs from Pass 3.

### Pass 5: Healing + Reporting (~30s, ~$1-2)

Existing `SelfHealerAgent` + `ReporterAgent`, unchanged. Report gains "App Map" section with graph visualization.

### Pass 6: Feedback & Learning (~5s, ~$0)

New `FeedbackProcessor` (no LLM calls).

```
Input:  Test results + healed specs + ExplorationGraph
Output: Updated graph with execution intelligence

Steps:
1. Result annotation — mark graph edges with pass/fail
   - Transition passed → increment execution_count, update last_status
   - Transition failed → mark last_status="failed"

2. Healing feedback — when self-healer fixes a selector
   - Update edge's action.element_selector with healed value
   - Graph self-corrects across runs

3. Reliability scoring — per edge
   - passed 5/5 → 1.0 (stable)
   - passed 3/5 → 0.6 (flaky)
   - never executed → 0.0 (untested)
   - Not visited in 5+ runs → decay toward 0 (forces re-verification)

4. Coverage map update
   - Tested + passed → green
   - Explored but untested → yellow
   - Discovered but unexplored → red

5. Save graph + learned patterns to DB
```

---

## 3. New Components

### 3a. ExplorationGraph (`src/discovery/graph.py`)

Core data structure. All operations are in-memory during a run, persisted to DB at end (Pass 6) and loaded at start (Pass 1 with --resume).

### 3b. DeepExplorerAgent (`src/agents/deep_explorer.py`)

Extends `BaseAgent`. Receives a live Playwright page with session cookies. Uses `_call_ai()` for all LLM calls (respects model routing, budgets, cost tracking). Interacts with elements, records transitions, handles unexpected situations via LLM classification.

### 3c. WorkflowSynthesizer (`src/agents/workflow_synthesizer.py`)

Extends `BaseAgent`. Pure graph analysis + LLM reasoning. No browser interaction. Generates workflows, mines assertions, produces TestSpecs.

### 3d. AuthExecutor (`src/discovery/auth_executor.py`)

Handles login during exploration. Detects auth pages, fills credentials, captures session cookies. Supports username/password login forms. MFA and OAuth are detected and flagged for QA team (skip).

### 3e. FeedbackProcessor (`src/discovery/feedback.py`)

No LLM calls. Annotates graph with test results, computes reliability scores, handles selector updates from healing.

### 3f. ProgressiveInteraction (`src/discovery/progressive.py`)

Handles user interaction during exploration.

```python
class ProgressiveInteraction:
    mode: "interactive" | "autonomous"

    async def prompt(self, question, options, default) -> str:
        if self.mode == "autonomous":
            return default          # CI/CD: use defaults
        else:
            # Interactive: CLI prompt or SSE dashboard event
```

| Interaction Point | When | Question | Autonomous Default |
|-------------------|------|----------|-------------------|
| After Pass 1 | Auth detected | "Credentials?" | Use env vars SKOPAQ_USER/SKOPAQ_PASS |
| After Pass 1 | Pages found | "Focus areas?" | All with priority > 0.5 |
| During Pass 2 | Destructive action | "Execute or skip?" | Skip |
| After Pass 3 | Workflows ready | "Which to test?" | All above priority threshold |

---

## 4. Pipeline Integration

### Supervisor Phases

```python
PHASES = [
    "breadth_scan",        # Pass 1 (replaces old "discovery")
    "deep_exploration",    # Pass 2 (new)
    "workflow_synthesis",  # Pass 3 (replaces old "analysis" + "planning")
    "execution",           # Pass 4 (unchanged)
    "healing",             # Pass 5 (unchanged)
    "reporting",           # Pass 5 continued
    "feedback",            # Pass 6 (new)
]
```

### New Supervisor Nodes

```python
async def breadth_scan_node(state) -> SupervisorState
async def deep_exploration_node(state) -> SupervisorState
async def workflow_synthesis_node(state) -> SupervisorState
async def feedback_node(state) -> SupervisorState
```

### SupervisorState Additions

```python
exploration_graph: dict | None         # serialized ExplorationGraph
previous_graph_id: str | None          # ID of last run's graph
exploration_config: dict | None        # budget, focus areas, credentials ref
interaction_mode: str                  # "interactive" | "autonomous"
discovered_apis: list[dict] | None     # intercepted API endpoints
```

### CLI Changes

```bash
# Fully autonomous (CI/CD)
skopaq run https://staging.myapp.com \
  --user admin@test.com --pass secret \
  --budget 15.00 --max-pages 200

# Interactive (QA engineer)
skopaq run https://staging.myapp.com --interactive

# Focus areas
skopaq run https://staging.myapp.com \
  --focus checkout,auth,settings \
  --skip admin,static

# Resume from previous exploration
skopaq run https://staging.myapp.com --resume
```

---

## 5. Cross-Run Learning

### Graph Merging (on --resume or same app_url)

```
Run N loads previous graph:
  - Same URL + same DOM hash → same node (update last_visited_at)
  - Same URL + different DOM hash → new variant node
  - New URL → new node
  - Missing URL (404) → mark status="removed", keep history

Exploration priorities for Run N:
  1. New pages (never explored)
  2. Low-coverage pages (< 50% elements explored)
  3. Low-reliability edges (flaky from previous runs)
  4. Previously healed edges (verify fix holds)
  5. Stale nodes (not visited in 5+ runs, reliability decayed)
  Skip: fully explored + high-reliability pages
```

### Learned Patterns (self-learning edge cases)

Instead of hardcoding every edge case, the LLM classifies unexpected situations and the classification is cached:

```
First encounter:  LLM classifies ($0.01) → save to LearnedPatterns
Second encounter: Use cached, LLM confirms ($0.005)
Third+ encounter: Use cached, no LLM ($0) — pattern locked
```

Examples of learned patterns:
- Cookie consent modal → dismiss (click "Accept")
- reCAPTCHA → skip, flag for QA
- Session expired toast → re-authenticate, retry
- Promotional popup → dismiss (click X)
- 2FA input → skip, flag for QA
- Drag-and-drop widget → skip (can't automate reliably)

---

## 6. Vision-Optional Design

Vision models are a quality enhancer, not a requirement. The system auto-detects vision capability and falls back to DOM-based approaches.

| Task | With Vision (~95% accuracy) | Without Vision (~75-80%) |
|------|---------------------------|-------------------------|
| Page classification | Screenshot → LLM | DOM text + URL + title + meta → LLM |
| Auth detection | Vision: "login page?" | Heuristic: password input, /login URL (existing 6 signals) |
| Element labeling | Screenshot: "what does this button do?" | DOM: aria-label, innerText, placeholder |
| Unexpected situations | Screenshot: "what happened?" | DOM diff + URL + error text → LLM |
| Report app map | Screenshot thumbnails per node | Text-only node labels |

Implementation: `self.ai.supports_vision` check before each vision call, with DOM-based fallback.

---

## 7. Budget Enforcement

```
Total budget ($15 default), allocated:
  Pass 1: max 20% ($3.00)  — vision calls at ~$0.05/page
  Pass 2: max 50% ($7.50)  — per-node budget = remaining / unexplored_nodes
  Pass 3: max 15% ($2.25)  — 3-5 LLM calls
  Pass 4-5: max 15% ($2.25) — existing UITester budget
  Pass 6: $0               — no LLM calls

Underspend rolls forward. Overspend triggers graceful stop:
  - Save partial graph
  - Mark remaining work as "budget_exhausted"
  - Generate tests for what was explored
  - Next run picks up where this one stopped
```

---

## 8. Error Handling

| Scenario | Handling |
|----------|----------|
| Page crashes browser tab | Mark node as `error`, skip, continue |
| Login fails | Mark auth `failed`, continue unauthenticated, warn user |
| Infinite redirect | Detect after 5 redirects, mark `redirect_loop`, skip |
| SPA no DOM change | 3 same-hash interactions → mark `fully_explored` |
| Rate limited | Backoff (1s, 2s, 4s), max 3 retries, then skip |
| Unparseable LLM JSON | Existing `_robust_json_parse()`, skip element on failure |
| Stale element | Re-query DOM, retry once |
| Budget exhausted | Save partial graph, test what's explored, note gaps |
| Unknown edge case | LLM classifies → LearnedPattern → handled next time |

---

## 9. Report Visualization

HTML report gains "App Map" section — graph visualization showing:

```
[Login] ──→ [Dashboard] ──→ [Products] ──→ [Detail]
   │              │              │              │
   │              ▼              ▼              ▼
   │         [Settings]    [Search]        [Cart]
   │                                         │
   └──────────────────────────────────── [Checkout]

Legend: green = tested+passed, yellow = explored, red = unexplored
        solid = reliable, dashed = flaky, bold = new since last run
```

Implementation: `ExplorationGraph.to_mermaid()` for Markdown reports. Styled HTML grid for self-contained HTML reports. `/dashboard/report?format=graph` returns raw graph JSON.

---

## 10. Component Summary

| Component | Type | Location | Status |
|-----------|------|----------|--------|
| ExplorationGraph | Data model | `src/discovery/graph.py` | New |
| DeepExplorerAgent | Agent | `src/agents/deep_explorer.py` | New |
| WorkflowSynthesizer | Agent | `src/agents/workflow_synthesizer.py` | New |
| AuthExecutor | Utility | `src/discovery/auth_executor.py` | New |
| FeedbackProcessor | Utility | `src/discovery/feedback.py` | New |
| ProgressiveInteraction | Utility | `src/discovery/progressive.py` | New |
| AutoDiscoveryAgent | Agent | `src/agents/auto_discovery.py` | Modified (graph building) |
| Supervisor | Orchestrator | `src/orchestrator/supervisor.py` | Modified (new phases/nodes) |
| CLI | Entry point | `src/cli.py` | Modified (new flags) |
| HTML Formatter | Report | `src/reports/formatters/html_fmt.py` | Modified (app map) |
| exploration_graphs | DB table | migration | New |

**New: 6 components. Modified: 4 components. Unchanged: 4 (UITester, SelfHealer, Reporter core, Dashboard).**

**Estimated budget per run:** $12-22 for a 200-page app.
