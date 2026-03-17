# Skopaq Benchmarking Framework

## Overview

Skopaq ships with a benchmarking framework that produces reproducible, quantitative quality scores for the autonomous testing agent. Benchmarks measure four categories of capability:

- **Discovery quality** -- does the agent find all interactive elements and user flows in an application?
- **Test quality** -- do the generated tests actually catch bugs (mutation testing)?
- **Self-healing** -- when the app changes and tests break, can the agent automatically fix them?
- **Efficiency** -- how fast and how cheap is the whole process?

These categories are evaluated across three complementary dimensions:

| Dimension | What it tells you | Origin |
|-----------|-------------------|--------|
| **CLEAR** | Proprietary composite score across Cost, Latency, Efficacy, Assurance, and Reliability | Skopaq internal |
| **WebArena-compatible tasks** | How the agent performs on standardized browser-based tasks in the UC Berkeley format | Academic (Zhou et al., 2023) |
| **Pass@k** | Probability of at least one success in k attempts, accounting for non-determinism | OpenAI Codex (Chen et al., 2021) |

Benchmarks run against **reference applications** -- small, fully instrumented apps with known ground truth. The default reference app is a Flask-based todo application at `test-apps/todo-app/`.

---

## CLEAR Framework

CLEAR is a five-dimensional scoring framework designed specifically for autonomous testing agents. Each dimension captures a different aspect of production readiness.

### Dimensions

#### Cost (C)

How much the agent costs to run per test in LLM API spend.

- **Maps to:** `BenchmarkMetrics.cost_per_test` (USD)
- **Normalization:** Inverse linear. $0.001 or below scores 1.0; $1.00 or above scores 0.0.
- **Weight:** 0.05 (5% of composite score)

| Level | cost_per_test | Score |
|-------|---------------|-------|
| Excellent | < $0.001 | 1.0 |
| Good | $0.01 | 0.99 |
| Acceptable | $0.10 | 0.90 |
| Poor | $0.50 | 0.50 |
| Failing | > $1.00 | 0.0 |

#### Latency (L)

How long from providing a URL to the first passing test.

- **Maps to:** `BenchmarkMetrics.time_to_test` (seconds)
- **Normalization:** Inverse linear. 60 seconds or below scores 1.0; 600 seconds or above scores 0.0.
- **Weight:** 0.10 (10% of composite score)

| Level | time_to_test | Score |
|-------|-------------|-------|
| Excellent | < 60s | 1.0 |
| Good | 120s | 0.89 |
| Acceptable | 300s | 0.56 |
| Poor | 480s | 0.22 |
| Failing | > 600s | 0.0 |

#### Efficacy (E)

Does the agent find what needs to be tested and catch real bugs?

This is the most heavily weighted dimension. It combines three metrics:

- **`discovery_coverage`** (weight 0.15): fraction of ground-truth interactive elements found.
- **`flow_coverage`** (weight 0.15): fraction of ground-truth user flows identified.
- **`mutation_score`** (weight 0.20): fraction of injected source mutations detected by generated tests.

| Level | discovery_coverage | flow_coverage | mutation_score |
|-------|--------------------|---------------|----------------|
| Excellent | > 0.95 | > 0.90 | > 0.85 |
| Good | 0.80 - 0.95 | 0.70 - 0.90 | 0.65 - 0.85 |
| Acceptable | 0.60 - 0.80 | 0.50 - 0.70 | 0.45 - 0.65 |
| Poor | < 0.60 | < 0.50 | < 0.45 |

#### Assurance (A)

Can we trust the test results? Assurance is measured by the false positive rate -- the fraction of tests that incorrectly pass on a broken (mutated) application.

- **Maps to:** `BenchmarkMetrics.false_positive_rate` (0-1, lower is better)
- **Normalization:** Inverted (1.0 - rate), so a 0% false positive rate scores 1.0.
- **Weight:** 0.10 (10% of composite score)

| Level | false_positive_rate | Normalized Score |
|-------|---------------------|------------------|
| Excellent | < 0.02 | > 0.98 |
| Good | 0.05 | 0.95 |
| Acceptable | 0.15 | 0.85 |
| Poor | 0.30 | 0.70 |
| Failing | > 0.50 | < 0.50 |

#### Reliability (R)

When things break, can the agent fix itself? Reliability combines:

- **`heal_rate`** (weight 0.15): fraction of broken tests that were automatically healed.
- **`heal_accuracy`** (weight 0.10): fraction of healed tests whose fixes are functionally correct (pass on the original, un-mutated app).

| Level | heal_rate | heal_accuracy |
|-------|-----------|---------------|
| Excellent | > 0.90 | > 0.95 |
| Good | 0.70 - 0.90 | 0.80 - 0.95 |
| Acceptable | 0.50 - 0.70 | 0.60 - 0.80 |
| Poor | < 0.50 | < 0.60 |

### Composite Score

The overall CLEAR score is a weighted average of all eight normalized metrics, mapped to a 0-100 scale:

```
overall_score = (SUM(normalized_metric_i * weight_i) / SUM(weight_i)) * 100
```

All weights sum to 1.0. See the Metrics Reference table below for the full breakdown.

### Interpreting CLEAR Scores

| Overall Score | Rating | Interpretation |
|---------------|--------|----------------|
| 90-100 | Excellent | Production-grade autonomous testing |
| 75-89 | Good | Reliable with minor gaps |
| 60-74 | Acceptable | Usable but needs improvement |
| 40-59 | Below average | Significant quality gaps |
| < 40 | Poor | Not production-ready |

---

## Metrics Reference

All eight core metrics and their properties:

| Metric | Range | Direction | Weight | CLEAR Dim. | Description |
|--------|-------|-----------|--------|------------|-------------|
| `discovery_coverage` | 0-1 | Higher better | 0.15 | Efficacy | Fraction of ground-truth interactive elements found by the discovery agent. Matching is done by CSS selector first, then by (type, text) fallback. |
| `flow_coverage` | 0-1 | Higher better | 0.15 | Efficacy | Fraction of ground-truth user flows identified. A flow is "found" if a discovered flow has a matching name (case-insensitive substring) or shares 50%+ of the same page URLs. |
| `mutation_score` | 0-1 | Higher better | 0.20 | Efficacy | Fraction of injected source-level mutations detected by the generated test suite. Higher means the tests actually catch real bugs. |
| `false_positive_rate` | 0-1 | Lower better | 0.10 | Assurance | Fraction of tests that incorrectly pass on a broken (mutated) application. Inverted for scoring: score = 1.0 - rate. |
| `heal_rate` | 0-1 | Higher better | 0.15 | Reliability | Fraction of broken tests (caused by mutations) that were automatically fixed by the self-healing agent. |
| `heal_accuracy` | 0-1 | Higher better | 0.10 | Reliability | Of the tests that were healed, what fraction are functionally correct (pass on the original, un-mutated app)? |
| `time_to_test` | 0+ sec | Lower better | 0.10 | Latency | Wall-clock seconds from providing a URL to the first passing test. Normalized: 60s = 1.0, 600s = 0.0. |
| `cost_per_test` | 0+ USD | Lower better | 0.05 | Cost | LLM API spend divided by number of tests generated. Normalized: $0.001 = 1.0, $1.00 = 0.0. |

**Composite formula:** `overall_score = (SUM(normalized[i] * weight[i])) * 100`

---

## Mutation Testing

Mutation testing is the most rigorous test-quality signal in the framework. The `MutationEngine` (in `benchmarks/mutations.py`) systematically injects known bugs into the reference application source code, then checks whether the generated tests detect them.

### Mutation Types

The engine supports seven mutation types:

| # | Type | What it does | Example |
|---|------|-------------|---------|
| 1 | `selector_rename` | Renames HTML `id` or `data-testid` attributes | `id="add-btn"` becomes `id="submit-btn"` |
| 2 | `text_change` | Changes visible text labels | `"Get Started"` becomes `"Begin Now"` |
| 3 | `element_removal` | Removes an interactive element entirely | Delete button form replaced with an HTML comment |
| 4 | `route_change` | Changes a backend URL route | `@app.route("/todos")` becomes `@app.route("/tasks")` |
| 5 | `api_schema_change` | Changes JSON response field names | `{"text": ..., "done": ...}` becomes `{"title": ..., "completed": ...}` |
| 6 | `validation_removal` | Removes a validation constraint | `required` attribute stripped from input, server-side check deleted |
| 7 | `layout_change` | Moves elements to different positions | Add button and input field swap order |

### How Mutation Score Is Calculated

For each mutation:

1. The engine applies the mutation to the app source files.
2. The generated test suite is run against the mutated app.
3. If at least one test fails, the mutation is **detected** (killed).
4. The mutation is reverted.

```
mutation_score = mutations_detected / mutations_total
```

### Interpreting Mutation Scores

| Score | Meaning |
|-------|---------|
| > 0.85 | Strong -- tests catch most real-world breakages |
| 0.65 - 0.85 | Good -- tests cover the main functionality |
| 0.45 - 0.65 | Acceptable -- noticeable gaps in coverage |
| < 0.45 | Weak -- tests miss many categories of bugs |

A high mutation score combined with a low false positive rate is the gold standard: the tests catch real bugs without crying wolf.

### Reproducibility

The `MutationEngine` accepts a `seed` parameter (default: 42) so that the same set of mutations is applied in the same order across runs. Use `apply_batch(app_dir, count=10)` for a standard batch, or `apply_mutation(app_dir, "selector_rename")` for a specific type.

---

## WebArena-Compatible Tasks

### What Is WebArena?

WebArena is a benchmark by UC Berkeley (Zhou et al., 2023) that evaluates autonomous web agents on realistic browser-based tasks. Each task defines:

- An **intent** (what the agent should accomplish)
- A **start URL** (where the agent begins)
- An **evaluation function** (how to check success)

### How Skopaq Maps to WebArena

Skopaq uses a compatible task format so benchmark results can be compared against published WebArena baselines. Each task file in `benchmarks/tasks/` follows this structure:

```json
{
  "task_id": "todo_001",
  "intent": "Add a new todo item with text 'Buy milk' and verify it appears in the list",
  "start_url": "http://localhost:5050/todos",
  "category": "form_interaction",
  "evaluation": {
    "type": "element_check",
    "selector": "[data-testid='todo-item']",
    "expected_text": "Buy milk"
  },
  "max_steps": 10,
  "difficulty": "easy"
}
```

### Task Categories

| Category | Description | Example |
|----------|-------------|---------|
| `navigation` | Navigate between pages, follow links | Click "Get Started" to reach /todos |
| `form_interaction` | Fill forms and submit data | Add a new todo item |
| `data_validation` | Verify data integrity after operations | Check todo count after adding/deleting |
| `state_management` | Toggle states, verify persistence | Mark a todo as complete, refresh, verify still complete |
| `api_testing` | Interact with JSON endpoints | POST to /api/todos and verify 201 response |

### Adding New Tasks

1. Create a JSON file in `benchmarks/tasks/` following the schema above.
2. Each task needs a unique `task_id`, a human-readable `intent`, and an `evaluation` block.
3. Evaluation types:
   - `element_check` -- verify an element exists with expected text
   - `url_check` -- verify the browser navigated to an expected URL
   - `api_response_check` -- verify an API response matches expected schema
   - `state_check` -- verify application state (e.g., item count)

---

## Pass@k Scoring

### Why Pass@k?

Autonomous agents are non-deterministic. The same task run twice may succeed once and fail once due to LLM sampling, network timing, or UI rendering differences. A single pass/fail result is noisy. Pass@k addresses this by measuring the probability of at least one success across k independent attempts.

### Formula

Given:
- **n** = total number of independent runs
- **c** = number of successful runs
- **k** = number of attempts we want to evaluate

```
Pass@k = 1 - C(n-c, k) / C(n, k)
```

Where `C(a, b)` is the binomial coefficient ("a choose b"). If `n-c < k`, then `Pass@k = 1.0` (guaranteed success).

### Intuition

- **Pass@1**: probability of success on a single attempt. This is the strictest measure -- the agent must be reliable enough to succeed on the first try.
- **Pass@3**: probability of at least one success in three attempts. This is the practical measure -- in production, retrying up to three times is reasonable.
- **Pass@8**: probability of at least one success in eight attempts. This measures potential -- can the agent ever solve this task?

### Typical Values

| Scenario | Pass@1 | Pass@3 | Pass@8 |
|----------|--------|--------|--------|
| Highly reliable agent | 0.95 | 1.00 | 1.00 |
| Good agent with some flakiness | 0.70 | 0.97 | 1.00 |
| Marginal agent | 0.30 | 0.66 | 0.94 |
| Poor agent | 0.10 | 0.27 | 0.57 |

### When to Use Each

- **CI/CD gates:** Use Pass@1. The agent must work on the first try.
- **Development iteration:** Use Pass@3. Acceptable if a retry fixes things.
- **Capability assessment:** Use Pass@8. Can the agent solve this task at all?

---

## Running Benchmarks

### Prerequisites

1. The reference application must be running (the todo app listens on port 5050 by default).
2. Python dependencies must be installed (`pip install -e .` from the repo root).

### Against the Todo App

```bash
# Start the reference app
cd test-apps/todo-app && python app.py &

# Run the benchmark
python3 benchmarks/run_benchmark.py
```

### Custom Application

```bash
# Point to your own app
python3 -m benchmarks.runner --app-url http://localhost:3000 --app-dir ./my-app
```

### With Options

```bash
# Specify mutation count and seed
python3 -m benchmarks.runner \
  --app-url http://localhost:5050 \
  --app-dir test-apps/todo-app \
  --mutation-count 20 \
  --seed 42
```

### Output

The benchmark runner produces two outputs:

1. **JSON report** (`output/benchmark_results.json`) -- machine-readable, suitable for tracking over time in CI/CD.
2. **Markdown report** (`output/benchmark_results.md`) -- human-readable table with metric values and optional competitive comparison.

Example JSON output:

```json
{
  "app_name": "Todo App",
  "metrics": {
    "discovery_coverage": 0.89,
    "flow_coverage": 0.71,
    "mutation_score": 0.80,
    "false_positive_rate": 0.05,
    "heal_rate": 0.75,
    "heal_accuracy": 0.90,
    "time_to_test": 95.3,
    "cost_per_test": 0.012,
    "overall_score": 78.4
  },
  "timestamp": "2026-03-17T10:30:00Z",
  "version": "0.1.0",
  "duration_seconds": 142.5
}
```

---

## Adding a New Reference App

To benchmark against a new application:

### 1. Create Ground Truth

Create a ground truth module in `benchmarks/apps/`:

```python
# benchmarks/apps/my_app.py
from benchmarks.ground_truth import (
    GroundTruth, GroundTruthPage, GroundTruthElement,
    GroundTruthFlow, GroundTruthEndpoint, GroundTruthRule,
)

def get_ground_truth() -> GroundTruth:
    return GroundTruth(
        app_name="My App",
        pages=[
            GroundTruthPage(path="/", title="My App", page_type="landing"),
            # ...
        ],
        interactive_elements=[
            GroundTruthElement(
                type="button", text="Submit",
                selector='[data-testid="submit-btn"]',
                page="/form", action="click",
                purpose="Submit the registration form",
            ),
            # ...
        ],
        user_flows=[
            GroundTruthFlow(
                name="User registration",
                description="Fill form and submit to create account",
                category="crud", priority="critical",
                steps=[
                    {"page": "/form", "action": "fill name field"},
                    {"page": "/form", "action": "click Submit"},
                    {"page": "/success", "action": "verify confirmation"},
                ],
            ),
            # ...
        ],
    )
```

### 2. Create WebArena Tasks (Optional)

Create task files in `benchmarks/tasks/my_app/` following the WebArena format described above.

### 3. Add Mutation Targets (Optional)

If the app has different file structures than the todo app, extend `MutationEngine` with app-specific mutation targets. The engine uses string replacement and regex patterns, so new targets are straightforward to add.

### 4. Run Baseline Benchmarks

```bash
python3 -m benchmarks.runner \
  --app-url http://localhost:PORT \
  --app-dir path/to/my-app \
  --ground-truth benchmarks.apps.my_app
```

Record the baseline results. Future runs will show improvement or regression.

---

## Competitive Comparison

The table below shows how Skopaq's benchmarking dimensions map to capabilities of comparable tools. Scores are illustrative and based on published benchmarks where available.

| Dimension | Skopaq | GitHub Copilot | SWE-Agent | OpenDevin | Claude Computer Use |
|-----------|--------|----------------|-----------|-----------|---------------------|
| **Discovery Coverage** | Measured (0-1) | N/A (code completion, not discovery) | N/A (issue resolution) | Partial (can browse) | Partial (screenshot-based) |
| **Flow Coverage** | Measured (0-1) | N/A | N/A | N/A | Limited |
| **Mutation Score** | Measured (0-1) | N/A | Applicable via SWE-bench | Applicable via SWE-bench | N/A |
| **False Positive Rate** | Measured (0-1) | N/A | Applicable | Applicable | N/A |
| **Heal Rate** | Measured (0-1) | N/A | N/A | N/A | N/A |
| **Heal Accuracy** | Measured (0-1) | N/A | N/A | N/A | N/A |
| **Time to Test** | Measured (seconds) | Fast (inline) | Minutes per issue | Minutes per task | Minutes per task |
| **Cost per Test** | Measured (USD) | Subscription | Per-token | Per-token | Per-token |
| **Pass@k** | Measured | N/A | Published | Published | Measurable |
| **WebArena** | Compatible format | N/A | N/A | Compatible | Partial |
| **SWE-bench** | Not directly applicable | Not directly applicable | Primary benchmark | Primary benchmark | Not directly applicable |

### Key Differentiators

- **Skopaq** is the only tool that measures self-healing (heal rate + heal accuracy) as a first-class metric.
- **SWE-Agent / OpenDevin** focus on code-level issue resolution, not UI testing. Their SWE-bench scores are not directly comparable to Skopaq's discovery and mutation metrics.
- **GitHub Copilot** operates at the code-completion level and does not perform autonomous testing.
- **Claude Computer Use** can execute browser tasks but does not include built-in mutation testing or self-healing measurement.

### Applicable Benchmarks per Tool

| Benchmark | Skopaq | GitHub Copilot | SWE-Agent | OpenDevin | Claude Computer Use |
|-----------|--------|----------------|-----------|-----------|---------------------|
| CLEAR (proprietary) | Primary | -- | -- | -- | -- |
| WebArena | Yes | -- | -- | Yes | Yes |
| SWE-bench | -- | -- | Primary | Primary | -- |
| AgentBench | Partial (web subset) | -- | Partial | Yes | Yes |
| HumanEval / Pass@k | Adaptable | Yes | -- | -- | -- |
| VisualWebArena | Planned | -- | -- | -- | Yes |
