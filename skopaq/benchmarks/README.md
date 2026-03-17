# Skopaq Benchmarks

Reproducible, quantitative quality metrics for the Skopaq autonomous testing agent.

## Directory Structure

```
benchmarks/
  __init__.py            # Package marker
  metrics.py             # 8 core metrics + composite scoring (BenchmarkMetrics)
  mutations.py           # MutationEngine -- inject 7 types of source-level bugs
  ground_truth.py        # GroundTruth data classes (pages, elements, flows, endpoints, rules)
  runner.py              # BenchmarkRunner -- orchestrates discovery, mutation, healing
  reporter.py            # BenchmarkReporter -- JSON + Markdown output
  apps/
    __init__.py
    todo_app.py          # Ground truth for test-apps/todo-app/ (4 pages, 9 elements, 7 flows)
```

Related directories:

```
test-apps/
  todo-app/              # Reference Flask app (the default benchmark target)
    app.py               # Routes and API endpoints
    templates/           # Jinja2 HTML templates
    Dockerfile

output/                  # Generated reports land here
```

## Quick Start

### 1. Start the reference app

```bash
cd test-apps/todo-app
pip install -r requirements.txt
python app.py
# Runs on http://localhost:5050
```

### 2. Run the benchmark

```bash
python3 benchmarks/run_benchmark.py
```

Or with explicit options:

```bash
python3 -m benchmarks.runner \
  --app-url http://localhost:5050 \
  --app-dir test-apps/todo-app \
  --mutation-count 10 \
  --seed 42
```

### 3. Read the results

Results are written to `output/`:

- `benchmark_results.json` -- machine-readable, for CI/CD tracking
- `benchmark_results.md` -- human-readable Markdown table

Key numbers to look at:

| Metric | Good Target | What It Means |
|--------|-------------|---------------|
| `overall_score` | > 75 | Composite 0-100 score across all dimensions |
| `discovery_coverage` | > 0.80 | Fraction of interactive elements found |
| `flow_coverage` | > 0.70 | Fraction of user flows identified |
| `mutation_score` | > 0.65 | Fraction of injected bugs caught by tests |
| `false_positive_rate` | < 0.10 | Fraction of tests that pass on broken apps |
| `heal_rate` | > 0.70 | Fraction of broken tests auto-fixed |

## How It Works

The benchmark runner executes three phases:

### Phase 1: Discovery

The `AutoDiscoveryAgent` crawls the app URL and finds interactive elements and user flows. Results are scored against the ground truth defined in `benchmarks/apps/todo_app.py`.

- **discovery_coverage** = matched elements / ground truth elements
- **flow_coverage** = matched flows / ground truth flows
- **time_to_test** = wall-clock seconds for discovery
- **cost_per_test** = LLM API spend / number of test suggestions

### Phase 2: Mutation

The `MutationEngine` injects bugs into the app source code (selector renames, text changes, element removals, route changes, API schema changes, validation removals, layout swaps). The generated test suite is run against each mutation to check whether it catches the bug.

- **mutation_score** = mutations detected / mutations total
- **false_positive_rate** = tests incorrectly passing on broken app / total tests

### Phase 3: Healing

Mutations break tests. The self-healing agent attempts to fix the broken tests. After healing, the tests are run against the original (un-mutated) app to verify correctness.

- **heal_rate** = tests healed / tests broken
- **heal_accuracy** = correctly healed tests / total healed tests

## Adding a New Test App

1. **Create the ground truth module:**

   ```python
   # benchmarks/apps/my_app.py
   from benchmarks.ground_truth import GroundTruth, GroundTruthPage, GroundTruthElement, GroundTruthFlow

   def get_ground_truth() -> GroundTruth:
       return GroundTruth(
           app_name="My App",
           pages=[GroundTruthPage(path="/", title="My App", page_type="landing")],
           interactive_elements=[
               GroundTruthElement(type="button", text="Submit", selector="#submit", page="/form"),
           ],
           user_flows=[
               GroundTruthFlow(name="Submit form", description="Fill and submit", category="crud", priority="critical"),
           ],
       )
   ```

2. **Run the benchmark against it:**

   ```bash
   python3 -m benchmarks.runner \
     --app-url http://localhost:PORT \
     --app-dir path/to/my-app \
     --ground-truth benchmarks.apps.my_app
   ```

3. **Record baselines** and track regressions over time.

## Programmatic Usage

```python
from benchmarks.runner import BenchmarkRunner
from benchmarks.apps.todo_app import get_ground_truth

runner = BenchmarkRunner(seed=42, mutation_count=10)
result = await runner.run_benchmark(
    app_url="http://localhost:5050",
    app_dir="test-apps/todo-app",
    ground_truth=get_ground_truth(),
)

print(f"Overall score: {result.metrics.overall_score}/100")
print(f"Discovery: {result.metrics.discovery_coverage:.0%}")
print(f"Mutations caught: {result.metrics.mutation_score:.0%}")
```

## Further Reading

- [Benchmarking Guide](../docs/benchmarking.md) -- full CLEAR framework, Pass@k scoring, competitive comparison
- [Evaluation Frameworks Reference](../docs/evaluation-frameworks.md) -- AgentBench, SWE-bench, WebArena, and more
