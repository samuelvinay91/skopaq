# Agent Evaluation Frameworks Reference

This document catalogs the major evaluation frameworks used to benchmark autonomous AI agents, with specific notes on how each relates to Skopaq's capabilities and metrics.

---

## 1. AgentBench

**Source:** Liu et al., 2023 -- Tsinghua University & Microsoft Research

### What It Measures

AgentBench evaluates LLM-based agents across eight distinct environments: operating system, database, knowledge graph, digital card game, lateral thinking puzzles, household tasks, web shopping, and web browsing. It tests whether an agent can execute multi-step tasks in realistic settings.

### Key Metric

**Pass@k** -- success rate over k attempts per task. The primary reported metric is overall success rate (effectively Pass@1) across all environments.

### Relevance to Skopaq

The **web browsing** and **web shopping** subsets are directly relevant. These test an agent's ability to navigate web UIs, fill forms, and verify outcomes -- the same capabilities Skopaq benchmarks via discovery coverage and flow coverage.

### Skopaq Mapping

| AgentBench Metric | Skopaq Equivalent |
|-------------------|-------------------|
| Web browsing success rate | `discovery_coverage` + `flow_coverage` combined |
| Web shopping success rate | Flow-level Pass@k on e-commerce reference apps |
| Multi-step task completion | Composite of `mutation_score` (detecting issues) + `heal_rate` (fixing them) |
| Overall success rate | `overall_score` (CLEAR composite) |

---

## 2. SWE-bench

**Source:** Jimenez et al., 2023 -- Princeton University

### What It Measures

SWE-bench evaluates an agent's ability to resolve real GitHub issues. Given a repository snapshot and an issue description, the agent must produce a patch that passes the repository's test suite. Tasks are drawn from 12 popular Python repositories (Django, Flask, scikit-learn, etc.).

### Key Metric

**% Resolved** -- the fraction of issues where the agent's patch passes all relevant tests. SWE-bench Lite (300 tasks) and SWE-bench Verified (500 human-validated tasks) are the standard subsets.

### Relevance to Skopaq

SWE-bench measures code repair capability, which maps loosely to Skopaq's self-healing dimension. However, SWE-bench is about fixing application code, while Skopaq's self-healing fixes test code. The underlying skill -- understanding failure context and producing a correct patch -- is analogous.

### Skopaq Mapping

| SWE-bench Metric | Skopaq Equivalent |
|------------------|-------------------|
| % Resolved | `heal_rate` * `heal_accuracy` (fraction of broken tests correctly fixed) |
| Patch correctness | `heal_accuracy` (healed tests that are functionally correct) |
| Patch applicability | `heal_rate` (fraction of broken tests the agent attempted to fix) |

---

## 3. WebArena

**Source:** Zhou et al., 2023 -- Carnegie Mellon University

### What It Measures

WebArena benchmarks web agents on 812 tasks across four real-world web applications (Reddit, GitLab, an e-commerce site, and a CMS). Each task has a natural language intent, a start URL, and a programmatic evaluation function. The agent must navigate, interact with forms, and manipulate application state.

### Key Metric

**Task success rate** -- binary pass/fail per task, reported as overall accuracy. Human performance is approximately 78%.

### Relevance to Skopaq

WebArena is the most directly relevant academic benchmark. Skopaq's benchmarking framework uses a compatible task format so that results can be compared against published baselines. The discovery and flow execution phases of a Skopaq benchmark are equivalent to WebArena task execution.

### Skopaq Mapping

| WebArena Metric | Skopaq Equivalent |
|-----------------|-------------------|
| Task success rate | Pass@1 on WebArena-format tasks |
| Navigation tasks | `discovery_coverage` (finding pages and elements) |
| Form interaction tasks | `flow_coverage` (completing multi-step flows) |
| Data validation tasks | `mutation_score` (detecting when data is wrong) |
| State management tasks | `heal_rate` (recovering from unexpected state) |

---

## 4. VisualWebArena

**Source:** Koh et al., 2024 -- Carnegie Mellon University

### What It Measures

An extension of WebArena that adds tasks requiring visual understanding -- interpreting charts, reading text from images, understanding layout, and comparing visual elements. It tests whether agents can go beyond DOM inspection to truly "see" the page.

### Key Metric

**Task success rate** with visual grounding -- same binary evaluation as WebArena, but many tasks cannot be solved without processing screenshots.

### Relevance to Skopaq

Skopaq's `VisualAI` agent performs screenshot comparison and visual regression detection. VisualWebArena tasks map to this capability. The `layout_change` mutation type in the benchmarking framework specifically tests visual awareness.

### Skopaq Mapping

| VisualWebArena Metric | Skopaq Equivalent |
|-----------------------|-------------------|
| Visual grounding accuracy | Visual AI comparison confidence score |
| Chart/image understanding | Not directly measured (planned) |
| Layout comprehension | `layout_change` mutation detection rate |

---

## 5. Mind2Web

**Source:** Deng et al., 2023 -- Ohio State University

### What It Measures

Mind2Web evaluates web agents on 2,350 tasks across 137 real-world websites spanning 31 domains. Unlike WebArena (which uses self-hosted apps), Mind2Web tests against live websites, making it more representative of real-world complexity but less reproducible.

### Key Metric

**Element accuracy** -- whether the agent selects the correct element at each step. Also reports **step success rate** (correct action on correct element) and **task success rate**.

### Relevance to Skopaq

Mind2Web's element accuracy directly measures what Skopaq calls discovery coverage -- finding the right interactive elements. The step success metric corresponds to flow execution accuracy.

### Skopaq Mapping

| Mind2Web Metric | Skopaq Equivalent |
|-----------------|-------------------|
| Element accuracy | `discovery_coverage` (finding correct elements) |
| Step success rate | Per-step accuracy within `flow_coverage` |
| Task success rate | End-to-end `flow_coverage` |
| Cross-domain generalization | Benchmark across multiple reference apps |

---

## 6. GAIA

**Source:** Mialon et al., 2023 -- Meta AI

### What It Measures

GAIA (General AI Assistants) benchmarks agents on multi-step reasoning tasks that require tool use, web browsing, file manipulation, and knowledge integration. Tasks are graded by difficulty (Level 1-3) and test whether agents can chain together multiple capabilities to answer a question.

### Key Metric

**Exact match accuracy** -- the agent's final answer must exactly match the reference answer. This is strict by design, leaving no room for partial credit.

### Relevance to Skopaq

GAIA's multi-step reasoning maps to Skopaq's orchestrator-level coordination: the supervisor agent must decompose a testing task, delegate to specialized agents (CodeAnalyzer, UITester, SelfHealer), and aggregate results. GAIA difficulty levels roughly correspond to:

- **Level 1**: Single-agent tasks (e.g., run one test)
- **Level 2**: Multi-agent coordination (e.g., discover + test + validate)
- **Level 3**: Full pipeline with self-healing and reporting

### Skopaq Mapping

| GAIA Metric | Skopaq Equivalent |
|-------------|-------------------|
| Level 1 accuracy | Individual agent success rate (e.g., discovery-only) |
| Level 2 accuracy | `overall_score` for simple apps |
| Level 3 accuracy | `overall_score` for complex apps with healing |
| Tool use correctness | Agent tool selection accuracy (internal metric) |

---

## 7. WorkArena

**Source:** Drouin et al., 2024 -- ServiceNow Research

### What It Measures

WorkArena evaluates agents on enterprise SaaS tasks within ServiceNow. It covers 33 task types across knowledge management, IT service management, and HR workflows. Tasks involve navigating complex enterprise UIs with deep menus, modal dialogs, and role-based access.

### Key Metric

**Task completion rate** -- binary per task, similar to WebArena but in enterprise context.

### Relevance to Skopaq

WorkArena is relevant for Skopaq deployments targeting enterprise applications. Enterprise UIs are significantly more complex than simple web apps, with dynamic rendering, access control, and multi-step workflows. Skopaq's `AutoDiscovery` agent and self-healing capabilities are particularly tested in these environments.

### Skopaq Mapping

| WorkArena Metric | Skopaq Equivalent |
|------------------|-------------------|
| Task completion rate | `flow_coverage` on enterprise reference apps |
| Navigation complexity handling | `discovery_coverage` on deep page hierarchies |
| Form completion accuracy | WebArena-compatible form interaction tasks |
| Cross-module navigation | Multi-page `flow_coverage` |

---

## Cross-Framework Metric Mapping

This table shows how Skopaq's eight core metrics correspond to metrics in each academic framework.

| Skopaq Metric | AgentBench | SWE-bench | WebArena | VisualWebArena | Mind2Web | GAIA | WorkArena |
|---------------|------------|-----------|----------|----------------|----------|------|-----------|
| `discovery_coverage` | Web browsing element finding | -- | Navigation task subset | Visual element identification | Element accuracy | -- | Navigation complexity |
| `flow_coverage` | Web shopping task completion | -- | Task success rate | Task success rate | Task success rate | Level 2+ accuracy | Task completion rate |
| `mutation_score` | -- | % Resolved (inverse) | Data validation tasks | -- | -- | -- | -- |
| `false_positive_rate` | -- | False patch rate | -- | -- | -- | -- | -- |
| `heal_rate` | -- | % Resolved | -- | -- | -- | Level 3 tool use | -- |
| `heal_accuracy` | -- | Patch correctness | -- | -- | -- | Exact match | -- |
| `time_to_test` | -- | Time per issue | Steps per task | Steps per task | Steps per task | Steps per question | Steps per task |
| `cost_per_test` | -- | Tokens per issue | Tokens per task | Tokens per task | -- | Tokens per question | Tokens per task |

### Coverage Gaps

No single academic benchmark covers all of Skopaq's evaluation dimensions. The CLEAR framework was designed to fill these gaps:

| Gap | Explanation |
|-----|-------------|
| **Self-healing measurement** | No academic benchmark explicitly measures an agent's ability to fix its own broken tests. SWE-bench measures code repair but not test repair. |
| **Mutation-based test quality** | Academic benchmarks evaluate task completion but not whether generated tests would catch regressions. Mutation testing is borrowed from software engineering, not agent research. |
| **Cost normalization** | Most benchmarks report token counts but do not normalize cost across different model price points. CLEAR normalizes to USD per test. |
| **Composite scoring** | Academic benchmarks typically report a single metric. CLEAR combines eight metrics with configurable weights to produce a single score that captures production readiness. |

---

## Choosing the Right Framework

| Your goal | Best framework |
|-----------|----------------|
| Compare Skopaq to code repair tools (SWE-Agent, OpenDevin) | SWE-bench, using `heal_rate` * `heal_accuracy` as the comparable metric |
| Compare Skopaq to browser agents (WebArena baselines) | WebArena, using Skopaq's compatible task format |
| Evaluate visual testing capabilities | VisualWebArena, using Skopaq's VisualAI agent |
| Benchmark on enterprise SaaS | WorkArena, with custom enterprise reference apps |
| Holistic production readiness | CLEAR (Skopaq's own framework), combining all eight metrics |
| Statistical reliability accounting for non-determinism | Pass@k with k=1 (strict), k=3 (practical), k=8 (potential) |
