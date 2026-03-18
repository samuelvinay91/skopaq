"""WorkflowSynthesizer — converts an ExplorationGraph into ranked Workflows and TestSpecs.

Given a fully explored ExplorationGraph (pages as nodes, transitions as edges),
this agent:

1. Identifies **critical paths** — routes from entry/auth pages to high-priority
   goal pages (checkout, settings, admin, etc.).
2. Identifies **form chains** — sequences of form-type pages linked by transitions,
   which represent multi-step wizards or checkout flows.
3. Converts each path/chain into a :class:`Workflow` with an LLM-ranked priority.
4. Transforms each :class:`Workflow` into one or more :class:`TestSpec` objects
   with concrete steps and assertions.
"""

from __future__ import annotations

import json
from collections import deque
from typing import Any

from src.agents.base import BaseAgent
from src.discovery.graph import ExplorationGraph
from src.discovery.models import Action, Transition, Workflow
from src.storage.models import TestAssertion, TestSpec, TestStep


# Page types that count as "entry" points for path-finding
_ENTRY_TYPES = {"auth", "login", "landing", "dashboard"}

# Page types that count as "goal" nodes for critical-path discovery
_GOAL_TYPES = {"form", "checkout", "settings", "admin", "payment", "confirmation"}

# Page types that belong to form-chain detection
_FORM_TYPES = {"form", "checkout", "payment", "wizard", "settings"}


class WorkflowSynthesizer(BaseAgent):
    """Synthesize test workflows from an exploration graph."""

    DEFAULT_TIER = "standard"

    # ------------------------------------------------------------------
    # BaseAgent abstract methods
    # ------------------------------------------------------------------

    def _get_system_prompt(self) -> str:
        return (
            "You are a test workflow analyst. Given a description of "
            "application navigation paths, you rank them by business "
            "criticality and suggest assertions.\n\n"
            "Always respond with valid JSON."
        )

    async def execute(self, state: dict) -> dict:
        """Read ``exploration_graph`` from state, synthesize workflows and test specs.

        Writes ``workflows`` (list of dicts) and ``test_specs`` (list of dicts)
        back into state.
        """
        graph = state.get("exploration_graph")
        if graph is None:
            return {**state, "error": "No exploration_graph in state"}

        workflows = await self.synthesize(graph)

        all_specs: list[TestSpec] = []
        for wf in workflows:
            specs = await self._workflow_to_test_specs(wf)
            all_specs.extend(specs)

        return {
            **state,
            "workflows": [w.to_dict() for w in workflows],
            "test_specs": [s.to_dict() for s in all_specs],
        }

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def synthesize(self, graph: ExplorationGraph) -> list[Workflow]:
        """Find critical paths and form chains, convert to Workflows, rank via LLM."""
        candidate_paths: list[list[Transition]] = []

        critical = self._find_critical_paths(graph)
        candidate_paths.extend(critical)

        form_chains = self._find_form_chains(graph)
        candidate_paths.extend(form_chains)

        if not candidate_paths:
            # Fallback: treat any path of length >= 2 as a candidate
            candidate_paths = self._find_any_paths(graph, min_length=2)

        if not candidate_paths:
            return []

        # Deduplicate paths by their node-set fingerprint
        candidate_paths = self._deduplicate_paths(candidate_paths)

        # Convert raw paths to Workflow objects
        workflows = self._paths_to_workflows(candidate_paths, graph)

        # Rank via LLM
        workflows = await self._rank_workflows(workflows, graph)

        return workflows

    # ------------------------------------------------------------------
    # Graph analysis
    # ------------------------------------------------------------------

    def _find_critical_paths(
        self, graph: ExplorationGraph
    ) -> list[list[Transition]]:
        """Find paths from entry-type nodes to goal-type nodes."""
        entry_ids = [
            n.id for n in graph.nodes if n.page_type in _ENTRY_TYPES
        ]
        goal_ids = [
            n.id for n in graph.nodes if n.page_type in _GOAL_TYPES
        ]

        if not entry_ids or not goal_ids:
            # If no explicit entry nodes, try using the highest-priority node
            # as a proxy entry and highest-priority goal
            if not entry_ids and graph.nodes:
                entry_ids = [
                    sorted(graph.nodes, key=lambda n: n.priority, reverse=True)[0].id
                ]
            if not goal_ids and graph.nodes:
                goal_ids = [
                    sorted(graph.nodes, key=lambda n: n.priority, reverse=True)[0].id
                ]

        paths: list[list[Transition]] = []
        for start in entry_ids:
            for end in goal_ids:
                if start == end:
                    continue
                found = graph.find_paths(start, end, max_depth=10)
                paths.extend(found)
        return paths

    def _find_form_chains(
        self, graph: ExplorationGraph
    ) -> list[list[Transition]]:
        """Find sequences of form-type pages connected by transitions."""
        form_ids = {n.id for n in graph.nodes if n.page_type in _FORM_TYPES}
        if not form_ids:
            return []

        chains: list[list[Transition]] = []

        # For each form node with no incoming form edge, do a DFS to find chains
        for start_id in form_ids:
            # Check if there is an incoming edge from another form node
            incoming_form = any(
                e.source_node_id in form_ids
                for e in graph.get_edges_to(start_id)
            )
            if incoming_form:
                continue  # not a chain start

            chain = self._trace_form_chain(graph, start_id, form_ids)
            if len(chain) >= 1:
                chains.append(chain)

        return chains

    def _trace_form_chain(
        self,
        graph: ExplorationGraph,
        start_id: str,
        form_ids: set[str],
    ) -> list[Transition]:
        """Trace a chain of form-type nodes starting from *start_id*."""
        chain: list[Transition] = []
        visited: set[str] = {start_id}
        current = start_id

        while True:
            outgoing = graph.get_edges_from(current)
            # Find the first outgoing edge to another form node
            next_edge = None
            for edge in outgoing:
                if edge.target_node_id in form_ids and edge.target_node_id not in visited:
                    next_edge = edge
                    break

            if next_edge is None:
                break

            chain.append(next_edge)
            visited.add(next_edge.target_node_id)
            current = next_edge.target_node_id

        return chain

    def _find_any_paths(
        self, graph: ExplorationGraph, min_length: int = 2
    ) -> list[list[Transition]]:
        """Fallback: BFS from every node to collect paths of at least *min_length*."""
        paths: list[list[Transition]] = []
        for node in graph.nodes:
            for other in graph.nodes:
                if node.id == other.id:
                    continue
                found = graph.find_paths(node.id, other.id, max_depth=6)
                for p in found:
                    if len(p) >= min_length:
                        paths.append(p)
        return paths[:20]  # Cap to avoid explosion

    @staticmethod
    def _deduplicate_paths(
        paths: list[list[Transition]],
    ) -> list[list[Transition]]:
        """Remove paths that traverse exactly the same set of edges."""
        seen: set[tuple[str, ...]] = set()
        unique: list[list[Transition]] = []
        for path in paths:
            key = tuple(e.id for e in path)
            if key not in seen:
                seen.add(key)
                unique.append(path)
        return unique

    # ------------------------------------------------------------------
    # Conversion helpers
    # ------------------------------------------------------------------

    def _paths_to_workflows(
        self,
        paths: list[list[Transition]],
        graph: ExplorationGraph,
    ) -> list[Workflow]:
        """Convert transition paths into Workflow objects."""
        workflows: list[Workflow] = []
        for i, path in enumerate(paths):
            if not path:
                continue

            # Build a readable name from the start/end nodes
            start_node = self._get_node(graph, path[0].source_node_id)
            end_node = self._get_node(graph, path[-1].target_node_id)
            start_title = start_node.title if start_node else "Start"
            end_title = end_node.title if end_node else "End"

            name = f"{start_title} -> {end_title}"
            description = (
                f"Workflow from {start_title} to {end_title} "
                f"({len(path)} step{'s' if len(path) != 1 else ''})"
            )

            # Extract actions from transitions
            steps = [edge.action for edge in path]

            # Compute a base priority from the average node priority in the path
            node_ids = {path[0].source_node_id} | {
                e.target_node_id for e in path
            }
            priorities = []
            for nid in node_ids:
                n = self._get_node(graph, nid)
                if n:
                    priorities.append(n.priority)
            avg_priority = sum(priorities) / len(priorities) if priorities else 0.5

            workflows.append(
                Workflow(
                    name=name,
                    description=description,
                    steps=steps,
                    priority=avg_priority,
                )
            )

        return workflows

    @staticmethod
    def _get_node(
        graph: ExplorationGraph, node_id: str
    ) -> Any:
        """Look up a node by id (returns None if missing)."""
        return graph._node_index.get(node_id)

    # ------------------------------------------------------------------
    # LLM-based ranking
    # ------------------------------------------------------------------

    async def _rank_workflows(
        self,
        workflows: list[Workflow],
        graph: ExplorationGraph,
    ) -> list[Workflow]:
        """Use the LLM to re-rank workflows by business criticality."""
        if not workflows:
            return workflows

        summaries = []
        for i, wf in enumerate(workflows):
            step_labels = [
                s.element_label or s.element_selector or s.type
                for s in wf.steps
            ]
            summaries.append({
                "index": i,
                "name": wf.name,
                "description": wf.description,
                "steps": step_labels,
                "current_priority": wf.priority,
            })

        prompt = (
            "Below are candidate user workflows discovered in a web application.\n"
            "Rank them by business criticality (0.0 to 1.0). Higher = more critical.\n"
            "Also suggest a short, descriptive name for each.\n\n"
            f"Workflows:\n{json.dumps(summaries, indent=2)}\n\n"
            "Respond with a JSON array. Each element must have:\n"
            '  {"index": <int>, "priority": <float>, "name": "<string>"}\n'
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
        )

        rankings = self._parse_rankings(raw)

        for r in rankings:
            idx = r.get("index")
            if idx is not None and 0 <= idx < len(workflows):
                if "priority" in r:
                    workflows[idx].priority = float(r["priority"])
                if "name" in r:
                    workflows[idx].name = r["name"]

        # Sort by priority descending
        workflows.sort(key=lambda w: w.priority, reverse=True)
        return workflows

    def _parse_rankings(self, raw: str) -> list[dict]:
        """Parse LLM ranking response — handles both array and wrapped forms."""
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            parsed = self._parse_json_safe(raw, {})

        if isinstance(parsed, list):
            return parsed
        if isinstance(parsed, dict):
            # Try common wrapper keys
            for key in ("rankings", "workflows", "results"):
                if key in parsed and isinstance(parsed[key], list):
                    return parsed[key]
            # If the dict itself looks like a single ranking, wrap it
            if "index" in parsed:
                return [parsed]
        return []

    # ------------------------------------------------------------------
    # Workflow -> TestSpec conversion
    # ------------------------------------------------------------------

    async def _workflow_to_test_specs(
        self, workflow: Workflow
    ) -> list[TestSpec]:
        """Convert a Workflow into one or more TestSpec objects.

        Each Workflow produces at least one TestSpec. The LLM is asked to
        generate assertions for the workflow steps.
        """
        # Build test steps from workflow actions
        test_steps: list[TestStep] = []
        for action in workflow.steps:
            test_steps.append(
                TestStep(
                    action=action.type,
                    target=action.element_selector or action.element_label,
                    value=action.input_value,
                )
            )

        if not test_steps:
            return []

        # Ask LLM for assertions
        step_desc = json.dumps(
            [{"action": s.action, "target": s.target, "value": s.value} for s in test_steps],
            indent=2,
        )
        prompt = (
            f"Workflow: {workflow.name}\n"
            f"Description: {workflow.description}\n"
            f"Steps:\n{step_desc}\n\n"
            "Suggest assertions to verify the workflow completed successfully.\n"
            "Respond with JSON:\n"
            '{"assertions": [{"type": "<assertion_type>", "target": "<selector>", "expected": "<value>"}]}\n'
        )

        raw = await self._call_ai(
            messages=[{"role": "user", "content": prompt}],
            json_mode=True,
        )

        assertion_data = self._parse_json_safe(
            raw, {"assertions": []}
        )

        # Handle case where LLM returns a list directly instead of a dict
        if isinstance(assertion_data, list):
            assertion_data = {"assertions": assertion_data}

        assertions: list[TestAssertion] = []
        for a in assertion_data.get("assertions", []):
            assertions.append(
                TestAssertion(
                    type=a.get("type", "element_visible"),
                    target=a.get("target"),
                    expected=a.get("expected"),
                )
            )

        spec = TestSpec(
            name=workflow.name,
            description=workflow.description,
            steps=test_steps,
            assertions=assertions,
            tags=["workflow", "generated"],
        )
        return [spec]
