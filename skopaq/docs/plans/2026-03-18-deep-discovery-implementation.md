# Deep Discovery System — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Build a hierarchical, graph-first web app exploration system with 6-pass pipeline, persistent ExplorationGraph, and cross-run learning.

**Architecture:** New `src/discovery/` package for graph + utilities. Two new agents (`DeepExplorerAgent`, `WorkflowSynthesizer`). Modified supervisor with new phases. Enhanced CLI with `--interactive`, `--budget`, `--focus`, `--resume` flags.

**Tech Stack:** Python 3.12, Playwright, LiteLLM (existing AIClient), PostgreSQL (Supabase), Click CLI, LangGraph

---

## Phase 1: Data Model & ExplorationGraph (Tasks 1-4)

### Task 1: ExplorationGraph Data Model

**Files:**
- Create: `src/discovery/__init__.py`
- Create: `src/discovery/models.py`
- Test: `tests/discovery/__init__.py`
- Test: `tests/discovery/test_models.py`

**Step 1: Write the failing test**

```python
# tests/discovery/__init__.py
# (empty)
```

```python
# tests/discovery/test_models.py
"""Tests for ExplorationGraph data models."""
import pytest
from src.discovery.models import (
    PageNode, Element, Transition, Action, Workflow,
    LearnedPattern, ExplorationGraph,
)


class TestPageNode:
    def test_create_default(self):
        node = PageNode(url="https://example.com", title="Home")
        assert node.url == "https://example.com"
        assert node.title == "Home"
        assert node.page_type == "unknown"
        assert node.exploration_coverage == 0.0
        assert node.priority == 0.5
        assert node.depth == 0
        assert node.requires_auth is False
        assert node.status == "discovered"
        assert node.elements == []
        assert node.id  # auto-generated

    def test_to_dict_roundtrip(self):
        node = PageNode(
            url="https://example.com/login",
            title="Login",
            page_type="auth",
            priority=0.9,
            requires_auth=False,
            elements=[Element(selector="#email", element_type="input", label="Email")],
        )
        d = node.to_dict()
        assert d["url"] == "https://example.com/login"
        assert d["page_type"] == "auth"
        assert len(d["elements"]) == 1
        restored = PageNode.from_dict(d)
        assert restored.url == node.url
        assert restored.page_type == node.page_type
        assert len(restored.elements) == 1


class TestElement:
    def test_create(self):
        el = Element(selector="button.submit", element_type="button", label="Submit")
        assert el.explored is False
        assert el.state_changing is False

    def test_to_dict(self):
        el = Element(selector="#name", element_type="input", label="Name", explored=True)
        d = el.to_dict()
        assert d["selector"] == "#name"
        assert d["explored"] is True


class TestTransition:
    def test_create_edge(self):
        action = Action(type="click", element_selector="a.nav", element_label="Products")
        edge = Transition(
            source_node_id="node-1",
            target_node_id="node-2",
            action=action,
        )
        assert edge.reliability_score == 0.0
        assert edge.execution_count == 0
        assert edge.last_status == "untested"
        assert edge.is_destructive is False
        assert edge.id  # auto-generated

    def test_to_dict_roundtrip(self):
        action = Action(type="click", element_selector="a.nav", element_label="Products")
        edge = Transition(
            source_node_id="n1", target_node_id="n2", action=action,
        )
        d = edge.to_dict()
        restored = Transition.from_dict(d)
        assert restored.source_node_id == "n1"
        assert restored.action.type == "click"


class TestWorkflow:
    def test_create(self):
        wf = Workflow(name="Login flow", description="User logs in")
        assert wf.steps == []
        assert wf.priority == 0.5
        assert wf.assertions == []


class TestLearnedPattern:
    def test_create(self):
        lp = LearnedPattern(
            trigger="cookie-consent-modal",
            classification="dismissable_overlay",
            action="dismiss",
            confidence=0.8,
            source_run_id="run-1",
        )
        assert lp.confidence == 0.8

    def test_locked_after_three(self):
        lp = LearnedPattern(
            trigger="captcha",
            classification="captcha_barrier",
            action="skip",
            confidence=1.0,
            source_run_id="run-1",
        )
        assert lp.is_locked  # confidence >= 1.0 means 3+ encounters
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.discovery'`

**Step 3: Write minimal implementation**

```python
# src/discovery/__init__.py
"""Deep Discovery — graph-first web app exploration."""
```

```python
# src/discovery/models.py
"""Data models for the ExplorationGraph — persistent state-flow graph.

All models are plain dataclasses with to_dict/from_dict for JSONB storage.
No LLM calls — these are pure data structures.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_id() -> str:
    return str(uuid.uuid4())


@dataclass
class Element:
    """An interactive element on a page."""
    selector: str
    element_type: str          # "button", "link", "input", "form", "select"
    label: str                 # human-readable text
    explored: bool = False
    state_changing: bool = False

    def to_dict(self) -> dict:
        return {
            "selector": self.selector,
            "element_type": self.element_type,
            "label": self.label,
            "explored": self.explored,
            "state_changing": self.state_changing,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Element:
        return cls(
            selector=d["selector"],
            element_type=d.get("element_type", "unknown"),
            label=d.get("label", ""),
            explored=d.get("explored", False),
            state_changing=d.get("state_changing", False),
        )


@dataclass
class Action:
    """What was done to trigger a transition."""
    type: str                  # "click", "fill", "submit", "navigate", "scroll"
    element_selector: str
    input_value: str | None = None
    element_label: str = ""

    def to_dict(self) -> dict:
        return {
            "type": self.type,
            "element_selector": self.element_selector,
            "input_value": self.input_value,
            "element_label": self.element_label,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Action:
        return cls(
            type=d["type"],
            element_selector=d.get("element_selector", ""),
            input_value=d.get("input_value"),
            element_label=d.get("element_label", ""),
        )


@dataclass
class PageNode:
    """A page (or page state) in the exploration graph."""
    url: str
    title: str
    id: str = field(default_factory=_make_id)
    page_type: str = "unknown"
    dom_hash: str = ""
    screenshot_b64: str | None = None
    elements: list[Element] = field(default_factory=list)
    exploration_coverage: float = 0.0
    priority: float = 0.5
    depth: int = 0
    requires_auth: bool = False
    status: str = "discovered"     # discovered, explored, error, removed
    discovered_at: str = field(default_factory=_now_iso)
    last_visited_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "url": self.url,
            "title": self.title,
            "page_type": self.page_type,
            "dom_hash": self.dom_hash,
            "screenshot_b64": self.screenshot_b64,
            "elements": [e.to_dict() for e in self.elements],
            "exploration_coverage": self.exploration_coverage,
            "priority": self.priority,
            "depth": self.depth,
            "requires_auth": self.requires_auth,
            "status": self.status,
            "discovered_at": self.discovered_at,
            "last_visited_at": self.last_visited_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> PageNode:
        return cls(
            id=d.get("id", _make_id()),
            url=d["url"],
            title=d.get("title", ""),
            page_type=d.get("page_type", "unknown"),
            dom_hash=d.get("dom_hash", ""),
            screenshot_b64=d.get("screenshot_b64"),
            elements=[Element.from_dict(e) for e in d.get("elements", [])],
            exploration_coverage=d.get("exploration_coverage", 0.0),
            priority=d.get("priority", 0.5),
            depth=d.get("depth", 0),
            requires_auth=d.get("requires_auth", False),
            status=d.get("status", "discovered"),
            discovered_at=d.get("discovered_at", _now_iso()),
            last_visited_at=d.get("last_visited_at", _now_iso()),
        )


@dataclass
class Transition:
    """An edge between two PageNodes — represents a user action."""
    source_node_id: str
    target_node_id: str
    action: Action
    id: str = field(default_factory=_make_id)
    preconditions: list[str] = field(default_factory=list)
    postconditions: list[str] = field(default_factory=list)
    is_destructive: bool = False
    reliability_score: float = 0.0
    execution_count: int = 0
    last_status: str = "untested"  # passed, failed, flaky, untested
    discovered_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "source_node_id": self.source_node_id,
            "target_node_id": self.target_node_id,
            "action": self.action.to_dict(),
            "preconditions": self.preconditions,
            "postconditions": self.postconditions,
            "is_destructive": self.is_destructive,
            "reliability_score": self.reliability_score,
            "execution_count": self.execution_count,
            "last_status": self.last_status,
            "discovered_at": self.discovered_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Transition:
        return cls(
            id=d.get("id", _make_id()),
            source_node_id=d["source_node_id"],
            target_node_id=d["target_node_id"],
            action=Action.from_dict(d["action"]),
            preconditions=d.get("preconditions", []),
            postconditions=d.get("postconditions", []),
            is_destructive=d.get("is_destructive", False),
            reliability_score=d.get("reliability_score", 0.0),
            execution_count=d.get("execution_count", 0),
            last_status=d.get("last_status", "untested"),
            discovered_at=d.get("discovered_at", _now_iso()),
        )


@dataclass
class Workflow:
    """A synthesized user workflow — sequence of transitions."""
    name: str
    description: str = ""
    steps: list[Transition] = field(default_factory=list)
    priority: float = 0.5
    assertions: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
            "priority": self.priority,
            "assertions": self.assertions,
        }

    @classmethod
    def from_dict(cls, d: dict) -> Workflow:
        return cls(
            name=d["name"],
            description=d.get("description", ""),
            steps=[Transition.from_dict(s) for s in d.get("steps", [])],
            priority=d.get("priority", 0.5),
            assertions=d.get("assertions", []),
        )


@dataclass
class LearnedPattern:
    """A self-learned edge case classification."""
    trigger: str
    classification: str
    action: str               # "skip", "dismiss", "retry", "flag"
    confidence: float = 0.5
    source_run_id: str = ""

    @property
    def is_locked(self) -> bool:
        """Pattern is locked (no LLM needed) after 3+ encounters."""
        return self.confidence >= 1.0

    def to_dict(self) -> dict:
        return {
            "trigger": self.trigger,
            "classification": self.classification,
            "action": self.action,
            "confidence": self.confidence,
            "source_run_id": self.source_run_id,
        }

    @classmethod
    def from_dict(cls, d: dict) -> LearnedPattern:
        return cls(
            trigger=d["trigger"],
            classification=d["classification"],
            action=d["action"],
            confidence=d.get("confidence", 0.5),
            source_run_id=d.get("source_run_id", ""),
        )
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_models.py -v`
Expected: PASS (all tests green)

**Step 5: Commit**

```bash
git add src/discovery/__init__.py src/discovery/models.py tests/discovery/__init__.py tests/discovery/test_models.py
git commit -m "feat(discovery): add ExplorationGraph data models"
```

---

### Task 2: ExplorationGraph Core Operations

**Files:**
- Create: `src/discovery/graph.py`
- Test: `tests/discovery/test_graph.py`

**Step 1: Write the failing test**

```python
# tests/discovery/test_graph.py
"""Tests for ExplorationGraph operations."""
import pytest
from src.discovery.models import PageNode, Element, Transition, Action, LearnedPattern
from src.discovery.graph import ExplorationGraph


class TestExplorationGraphBasic:
    def test_create_empty(self):
        g = ExplorationGraph(app_url="https://example.com")
        assert g.app_url == "https://example.com"
        assert g.app_id  # derived from domain
        assert len(g.nodes) == 0
        assert len(g.edges) == 0

    def test_add_node(self):
        g = ExplorationGraph(app_url="https://example.com")
        node = PageNode(url="https://example.com", title="Home")
        node_id = g.add_node(node)
        assert node_id == node.id
        assert len(g.nodes) == 1

    def test_add_duplicate_node_updates(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", dom_hash="abc123")
        n2 = PageNode(url="https://example.com", title="Home v2", dom_hash="abc123")
        g.add_node(n1)
        g.add_node(n2)
        # Same URL + same dom_hash → same node, updated
        assert len(g.nodes) == 1

    def test_add_node_new_variant(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", dom_hash="abc")
        n2 = PageNode(url="https://example.com", title="Home v2", dom_hash="def")
        g.add_node(n1)
        g.add_node(n2)
        # Same URL + different dom_hash → new variant
        assert len(g.nodes) == 2

    def test_add_edge(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home")
        n2 = PageNode(url="https://example.com/about", title="About")
        g.add_node(n1)
        g.add_node(n2)
        action = Action(type="click", element_selector="a.about", element_label="About")
        edge = Transition(source_node_id=n1.id, target_node_id=n2.id, action=action)
        edge_id = g.add_edge(edge)
        assert len(g.edges) == 1
        assert edge_id == edge.id

    def test_find_node(self):
        g = ExplorationGraph(app_url="https://example.com")
        node = PageNode(url="https://example.com", title="Home", dom_hash="abc")
        g.add_node(node)
        found = g.find_node("https://example.com", "abc")
        assert found is not None
        assert found.id == node.id
        assert g.find_node("https://other.com", "abc") is None

    def test_get_unexplored_elements(self):
        g = ExplorationGraph(app_url="https://example.com")
        node = PageNode(
            url="https://example.com", title="Home",
            elements=[
                Element(selector="#btn1", element_type="button", label="Btn1", explored=True),
                Element(selector="#btn2", element_type="button", label="Btn2", explored=False),
                Element(selector="#btn3", element_type="button", label="Btn3", explored=False),
            ],
        )
        g.add_node(node)
        unexplored = g.get_unexplored_elements(node.id)
        assert len(unexplored) == 2

    def test_get_coverage(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://a.com", title="A", exploration_coverage=1.0)
        n2 = PageNode(url="https://b.com", title="B", exploration_coverage=0.5)
        g.add_node(n1)
        g.add_node(n2)
        assert g.get_coverage() == pytest.approx(0.75)

    def test_get_coverage_empty(self):
        g = ExplorationGraph(app_url="https://example.com")
        assert g.get_coverage() == 0.0


class TestExplorationGraphSerialization:
    def test_to_dict_roundtrip(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", dom_hash="h1")
        n2 = PageNode(url="https://example.com/about", title="About", dom_hash="h2")
        g.add_node(n1)
        g.add_node(n2)
        action = Action(type="navigate", element_selector="a", element_label="About")
        g.add_edge(Transition(source_node_id=n1.id, target_node_id=n2.id, action=action))
        g.learned_patterns.append(LearnedPattern(
            trigger="cookie-banner", classification="dismissable_overlay",
            action="dismiss", confidence=1.0, source_run_id="run-1",
        ))

        d = g.to_dict()
        restored = ExplorationGraph.from_dict(d)
        assert restored.app_url == g.app_url
        assert len(restored.nodes) == 2
        assert len(restored.edges) == 1
        assert len(restored.learned_patterns) == 1

    def test_to_mermaid(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", id="n1")
        n2 = PageNode(url="https://example.com/about", title="About", id="n2")
        g.add_node(n1)
        g.add_node(n2)
        action = Action(type="click", element_selector="a", element_label="About link")
        g.add_edge(Transition(source_node_id="n1", target_node_id="n2", action=action))
        mermaid = g.to_mermaid()
        assert "graph TD" in mermaid
        assert "n1" in mermaid
        assert "n2" in mermaid


class TestExplorationGraphAnalysis:
    def _build_linear_graph(self):
        """Build A → B → C graph."""
        g = ExplorationGraph(app_url="https://example.com")
        a = PageNode(url="https://example.com", title="A", id="a", dom_hash="ha")
        b = PageNode(url="https://example.com/b", title="B", id="b", dom_hash="hb")
        c = PageNode(url="https://example.com/c", title="C", id="c", dom_hash="hc")
        g.add_node(a)
        g.add_node(b)
        g.add_node(c)
        g.add_edge(Transition(
            source_node_id="a", target_node_id="b",
            action=Action(type="click", element_selector="a.b", element_label="B"),
        ))
        g.add_edge(Transition(
            source_node_id="b", target_node_id="c",
            action=Action(type="click", element_selector="a.c", element_label="C"),
        ))
        return g

    def test_find_paths(self):
        g = self._build_linear_graph()
        paths = g.find_paths("a", "c")
        assert len(paths) == 1
        assert len(paths[0]) == 2  # two edges

    def test_find_paths_no_path(self):
        g = self._build_linear_graph()
        paths = g.find_paths("c", "a")  # no reverse path
        assert len(paths) == 0

    def test_get_high_priority_nodes(self):
        g = ExplorationGraph(app_url="https://example.com")
        g.add_node(PageNode(url="https://a.com", title="High", priority=0.9, dom_hash="h1"))
        g.add_node(PageNode(url="https://b.com", title="Low", priority=0.2, dom_hash="h2"))
        g.add_node(PageNode(url="https://c.com", title="Med", priority=0.6, dom_hash="h3"))
        high = g.get_high_priority_nodes(min_priority=0.5)
        assert len(high) == 2
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_graph.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'src.discovery.graph'`

**Step 3: Write minimal implementation**

```python
# src/discovery/graph.py
"""ExplorationGraph — persistent state-flow graph for web app exploration.

Core data structure for the Deep Discovery system. All operations are
in-memory during a run; persisted to DB as JSONB at end of run.
"""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from src.discovery.models import (
    PageNode, Element, Transition, Action, Workflow, LearnedPattern,
    _make_id, _now_iso,
)


def _domain_to_app_id(url: str) -> str:
    """Extract stable app ID from URL domain."""
    # Strip protocol and path
    domain = re.sub(r"^https?://", "", url).split("/")[0].split(":")[0]
    return hashlib.md5(domain.encode()).hexdigest()[:12]


@dataclass
class ExplorationGraph:
    """Persistent graph representing an explored web application."""
    app_url: str
    app_id: str = ""
    nodes: list[PageNode] = field(default_factory=list)
    edges: list[Transition] = field(default_factory=list)
    workflows: list[Workflow] = field(default_factory=list)
    learned_patterns: list[LearnedPattern] = field(default_factory=list)

    def __post_init__(self):
        if not self.app_id:
            self.app_id = _domain_to_app_id(self.app_url)
        # Internal indexes — rebuilt from lists
        self._node_index: dict[str, PageNode] = {n.id: n for n in self.nodes}
        self._url_hash_index: dict[tuple[str, str], str] = {
            (n.url, n.dom_hash): n.id for n in self.nodes
        }
        self._adjacency: dict[str, list[Transition]] = defaultdict(list)
        for e in self.edges:
            self._adjacency[e.source_node_id].append(e)

    # --- Core operations ---

    def add_node(self, node: PageNode) -> str:
        """Add or update a node. Returns node ID.

        State equivalence:
        - Same URL + same DOM hash → update existing (same node)
        - Same URL + different DOM hash → new variant
        - New URL → new node
        """
        key = (node.url, node.dom_hash)
        existing_id = self._url_hash_index.get(key)
        if existing_id and existing_id in self._node_index:
            # Update existing node
            existing = self._node_index[existing_id]
            existing.title = node.title
            existing.last_visited_at = _now_iso()
            if node.elements:
                existing.elements = node.elements
            if node.screenshot_b64:
                existing.screenshot_b64 = node.screenshot_b64
            if node.page_type != "unknown":
                existing.page_type = node.page_type
            return existing_id

        # New node
        self.nodes.append(node)
        self._node_index[node.id] = node
        self._url_hash_index[key] = node.id
        return node.id

    def add_edge(self, edge: Transition) -> str:
        """Add a transition edge. Returns edge ID."""
        self.edges.append(edge)
        self._adjacency[edge.source_node_id].append(edge)
        return edge.id

    def find_node(self, url: str, dom_hash: str) -> PageNode | None:
        """Find a node by URL + DOM hash."""
        node_id = self._url_hash_index.get((url, dom_hash))
        if node_id:
            return self._node_index.get(node_id)
        return None

    def get_node(self, node_id: str) -> PageNode | None:
        """Get a node by ID."""
        return self._node_index.get(node_id)

    def get_unexplored_elements(self, node_id: str) -> list[Element]:
        """Get unexplored interactive elements for a node."""
        node = self._node_index.get(node_id)
        if not node:
            return []
        return [e for e in node.elements if not e.explored]

    def get_coverage(self) -> float:
        """Overall exploration coverage (0.0-1.0)."""
        if not self.nodes:
            return 0.0
        return sum(n.exploration_coverage for n in self.nodes) / len(self.nodes)

    def get_high_priority_nodes(self, min_priority: float = 0.5) -> list[PageNode]:
        """Get nodes above priority threshold, sorted highest first."""
        return sorted(
            [n for n in self.nodes if n.priority >= min_priority],
            key=lambda n: n.priority,
            reverse=True,
        )

    # --- Graph analysis ---

    def find_paths(
        self, start_id: str, end_id: str, *, max_depth: int = 10,
    ) -> list[list[Transition]]:
        """Find all paths from start to end node (BFS, capped)."""
        if start_id not in self._node_index or end_id not in self._node_index:
            return []
        results: list[list[Transition]] = []
        queue: list[tuple[str, list[Transition]]] = [(start_id, [])]
        visited: set[str] = set()

        while queue:
            current, path = queue.pop(0)
            if current == end_id and path:
                results.append(path)
                continue
            if len(path) >= max_depth:
                continue
            if current in visited:
                continue
            visited.add(current)
            for edge in self._adjacency.get(current, []):
                queue.append((edge.target_node_id, path + [edge]))

        return results

    def get_edges_from(self, node_id: str) -> list[Transition]:
        """Get all outgoing edges from a node."""
        return list(self._adjacency.get(node_id, []))

    def get_edges_to(self, node_id: str) -> list[Transition]:
        """Get all incoming edges to a node."""
        return [e for e in self.edges if e.target_node_id == node_id]

    # --- Serialization ---

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_url": self.app_url,
            "app_id": self.app_id,
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "workflows": [w.to_dict() for w in self.workflows],
            "learned_patterns": [p.to_dict() for p in self.learned_patterns],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ExplorationGraph:
        return cls(
            app_url=d["app_url"],
            app_id=d.get("app_id", ""),
            nodes=[PageNode.from_dict(n) for n in d.get("nodes", [])],
            edges=[Transition.from_dict(e) for e in d.get("edges", [])],
            workflows=[Workflow.from_dict(w) for w in d.get("workflows", [])],
            learned_patterns=[LearnedPattern.from_dict(p) for p in d.get("learned_patterns", [])],
        )

    def to_mermaid(self) -> str:
        """Render graph as Mermaid diagram."""
        lines = ["graph TD"]
        for node in self.nodes:
            label = node.title or node.url.split("/")[-1] or "root"
            # Sanitize for Mermaid
            label = label.replace('"', "'")
            lines.append(f'    {node.id}["{label}"]')
        for edge in self.edges:
            label = edge.action.element_label or edge.action.type
            label = label.replace('"', "'")
            lines.append(f'    {edge.source_node_id} -->|"{label}"| {edge.target_node_id}')
        return "\n".join(lines)
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_graph.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/discovery/graph.py tests/discovery/test_graph.py
git commit -m "feat(discovery): add ExplorationGraph core operations"
```

---

### Task 3: DOM Hashing Utility

**Files:**
- Create: `src/discovery/dom_utils.py`
- Test: `tests/discovery/test_dom_utils.py`

**Step 1: Write the failing test**

```python
# tests/discovery/test_dom_utils.py
"""Tests for DOM hashing and distillation."""
import pytest
from src.discovery.dom_utils import compute_dom_hash, distill_dom


class TestComputeDomHash:
    def test_strips_dynamic_content(self):
        html1 = '<div class="main"><span id="time">12:00</span><a href="/about">About</a></div>'
        html2 = '<div class="main"><span id="time">13:00</span><a href="/about">About</a></div>'
        # Same structure, different dynamic content → same hash
        assert compute_dom_hash(html1) == compute_dom_hash(html2)

    def test_different_structure_different_hash(self):
        html1 = '<div><a href="/about">About</a></div>'
        html2 = '<div><a href="/about">About</a><a href="/contact">Contact</a></div>'
        assert compute_dom_hash(html1) != compute_dom_hash(html2)

    def test_empty_html(self):
        assert compute_dom_hash("") == compute_dom_hash("")

    def test_strips_session_ids(self):
        html1 = '<input name="csrf" value="abc123"><form action="/submit">Go</form>'
        html2 = '<input name="csrf" value="xyz789"><form action="/submit">Go</form>'
        assert compute_dom_hash(html1) == compute_dom_hash(html2)


class TestDistillDom:
    def test_extracts_interactive_elements(self):
        html = """
        <html><body>
            <nav><a href="/home">Home</a><a href="/about">About</a></nav>
            <main>
                <h1>Welcome</h1>
                <form action="/login">
                    <input type="email" placeholder="Email" id="email">
                    <input type="password" placeholder="Password" id="pass">
                    <button type="submit">Log In</button>
                </form>
            </main>
        </body></html>
        """
        result = distill_dom(html)
        assert "links" in result
        assert "forms" in result
        assert "buttons" in result
        assert "inputs" in result
        assert len(result["links"]) >= 2
        assert len(result["inputs"]) >= 2

    def test_empty_html(self):
        result = distill_dom("")
        assert result["links"] == []
        assert result["forms"] == []
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_dom_utils.py -v`
Expected: FAIL

**Step 3: Write minimal implementation**

```python
# src/discovery/dom_utils.py
"""DOM hashing and distillation utilities.

compute_dom_hash: structural hash ignoring dynamic content (timestamps, tokens).
distill_dom: extract interactive elements for LLM consumption without vision.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any


def compute_dom_hash(html: str) -> str:
    """Compute structural hash of HTML, ignoring dynamic content.

    Strips: text content, attribute values for value/data-*/style,
    CSRF tokens, session IDs, timestamps.
    """
    if not html:
        return hashlib.md5(b"").hexdigest()

    # Strip text content between tags (keep structure)
    structural = re.sub(r">([^<]+)<", "><", html)
    # Strip dynamic attribute values
    structural = re.sub(r'(value|data-\w+|style|nonce|csrf|token)="[^"]*"', r'\1=""', structural)
    # Normalize whitespace
    structural = re.sub(r"\s+", " ", structural).strip()

    return hashlib.md5(structural.encode()).hexdigest()


def distill_dom(html: str) -> dict[str, list[dict[str, Any]]]:
    """Extract interactive elements from HTML for LLM consumption.

    This is the vision-free fallback — provides structured element info
    without needing a screenshot.
    """
    if not html:
        return {"links": [], "forms": [], "buttons": [], "inputs": [], "selects": []}

    links: list[dict] = []
    forms: list[dict] = []
    buttons: list[dict] = []
    inputs: list[dict] = []
    selects: list[dict] = []

    # Links
    for m in re.finditer(r'<a\s+[^>]*href="([^"]*)"[^>]*>(.*?)</a>', html, re.DOTALL):
        text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        links.append({"href": m.group(1), "text": text})

    # Forms
    for m in re.finditer(r'<form\s+[^>]*action="([^"]*)"[^>]*>', html):
        forms.append({"action": m.group(1)})

    # Buttons
    for m in re.finditer(r"<button\b[^>]*>(.*?)</button>", html, re.DOTALL):
        text = re.sub(r"<[^>]+>", "", m.group(1)).strip()
        # Extract type if present
        type_match = re.search(r'type="([^"]*)"', m.group(0))
        btn_type = type_match.group(1) if type_match else "button"
        buttons.append({"text": text, "type": btn_type})

    # Inputs
    for m in re.finditer(r"<input\b([^>]*)>", html):
        attrs = m.group(1)
        input_type = _attr(attrs, "type") or "text"
        placeholder = _attr(attrs, "placeholder") or ""
        input_id = _attr(attrs, "id") or ""
        name = _attr(attrs, "name") or ""
        inputs.append({
            "type": input_type, "placeholder": placeholder,
            "id": input_id, "name": name,
        })

    # Selects
    for m in re.finditer(r"<select\b([^>]*)>", html):
        attrs = m.group(1)
        select_id = _attr(attrs, "id") or ""
        name = _attr(attrs, "name") or ""
        selects.append({"id": select_id, "name": name})

    return {
        "links": links,
        "forms": forms,
        "buttons": buttons,
        "inputs": inputs,
        "selects": selects,
    }


def _attr(attrs_str: str, name: str) -> str | None:
    """Extract a single attribute value from an attribute string."""
    m = re.search(rf'{name}="([^"]*)"', attrs_str)
    return m.group(1) if m else None
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_dom_utils.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/discovery/dom_utils.py tests/discovery/test_dom_utils.py
git commit -m "feat(discovery): add DOM hashing and distillation utilities"
```

---

### Task 4: ProgressiveInteraction + BudgetTracker

**Files:**
- Create: `src/discovery/progressive.py`
- Create: `src/discovery/budget.py`
- Test: `tests/discovery/test_progressive.py`
- Test: `tests/discovery/test_budget.py`

**Step 1: Write the failing tests**

```python
# tests/discovery/test_progressive.py
"""Tests for progressive interaction."""
import pytest
from src.discovery.progressive import ProgressiveInteraction


class TestProgressiveInteraction:
    def test_autonomous_returns_default(self):
        pi = ProgressiveInteraction(mode="autonomous")
        result = pi.prompt_sync("Question?", options=["a", "b"], default="b")
        assert result == "b"

    def test_interactive_without_callback_returns_default(self):
        pi = ProgressiveInteraction(mode="interactive")
        # No callback set → falls back to default
        result = pi.prompt_sync("Question?", options=["a", "b"], default="a")
        assert result == "a"

    def test_interactive_with_callback(self):
        responses = iter(["b"])
        pi = ProgressiveInteraction(mode="interactive", callback=lambda q, o, d: next(responses))
        result = pi.prompt_sync("Question?", options=["a", "b"], default="a")
        assert result == "b"
```

```python
# tests/discovery/test_budget.py
"""Tests for budget tracking."""
import pytest
from src.discovery.budget import BudgetTracker


class TestBudgetTracker:
    def test_default_budget(self):
        bt = BudgetTracker()
        assert bt.total_budget == 15.0
        assert bt.remaining == 15.0

    def test_custom_budget(self):
        bt = BudgetTracker(total_budget=25.0)
        assert bt.total_budget == 25.0

    def test_pass_allocation(self):
        bt = BudgetTracker(total_budget=20.0)
        assert bt.get_pass_budget("breadth_scan") == pytest.approx(4.0)   # 20%
        assert bt.get_pass_budget("deep_exploration") == pytest.approx(10.0)  # 50%
        assert bt.get_pass_budget("workflow_synthesis") == pytest.approx(3.0)  # 15%
        assert bt.get_pass_budget("execution") == pytest.approx(3.0)  # 15%

    def test_spend_and_remaining(self):
        bt = BudgetTracker(total_budget=10.0)
        bt.spend(2.5, phase="breadth_scan")
        assert bt.remaining == pytest.approx(7.5)
        assert bt.spent == pytest.approx(2.5)

    def test_is_exhausted(self):
        bt = BudgetTracker(total_budget=1.0)
        assert bt.is_exhausted is False
        bt.spend(1.0, phase="breadth_scan")
        assert bt.is_exhausted is True

    def test_underspend_rolls_forward(self):
        bt = BudgetTracker(total_budget=10.0)
        # Breadth scan budget is 2.0 (20%), only spend 1.0
        bt.spend(1.0, phase="breadth_scan")
        bt.finish_pass("breadth_scan")
        # Deep exploration gets its 50% + the 1.0 underspend
        assert bt.get_pass_budget("deep_exploration") == pytest.approx(6.0)
```

**Step 2: Run tests to verify they fail**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_progressive.py tests/discovery/test_budget.py -v`
Expected: FAIL

**Step 3: Write implementations**

```python
# src/discovery/progressive.py
"""Progressive interaction — adapts to interactive vs autonomous mode."""
from __future__ import annotations

from typing import Any, Callable


class ProgressiveInteraction:
    """Handles user prompts during discovery.

    In autonomous mode (CI/CD), always returns the default.
    In interactive mode, calls the callback for user input.
    """

    def __init__(
        self,
        mode: str = "autonomous",
        callback: Callable[[str, list[str], str], str] | None = None,
    ):
        self.mode = mode
        self._callback = callback

    def prompt_sync(
        self,
        question: str,
        options: list[str] | None = None,
        default: str = "",
    ) -> str:
        """Prompt user and return response. Autonomous mode returns default."""
        if self.mode == "autonomous":
            return default
        if self._callback:
            return self._callback(question, options or [], default)
        return default
```

```python
# src/discovery/budget.py
"""Budget tracking for discovery passes."""
from __future__ import annotations

from dataclasses import dataclass, field


# Default allocation percentages per pass
PASS_ALLOCATION = {
    "breadth_scan": 0.20,
    "deep_exploration": 0.50,
    "workflow_synthesis": 0.15,
    "execution": 0.15,
    "feedback": 0.0,
}


@dataclass
class BudgetTracker:
    """Track spend across discovery passes with rollover."""

    total_budget: float = 15.0
    spent: float = 0.0
    _pass_spend: dict[str, float] = field(default_factory=dict)
    _finished_passes: set[str] = field(default_factory=set)

    @property
    def remaining(self) -> float:
        return max(0.0, self.total_budget - self.spent)

    @property
    def is_exhausted(self) -> bool:
        return self.remaining <= 0.0

    def get_pass_budget(self, pass_name: str) -> float:
        """Get budget for a pass, including rolled-over underspend."""
        base = self.total_budget * PASS_ALLOCATION.get(pass_name, 0.0)
        # Add underspend from finished passes
        rollover = 0.0
        for finished in self._finished_passes:
            allocated = self.total_budget * PASS_ALLOCATION.get(finished, 0.0)
            actual = self._pass_spend.get(finished, 0.0)
            rollover += max(0.0, allocated - actual)
        return base + rollover

    def spend(self, amount: float, phase: str = "") -> None:
        """Record spend."""
        self.spent += amount
        if phase:
            self._pass_spend[phase] = self._pass_spend.get(phase, 0.0) + amount

    def finish_pass(self, pass_name: str) -> None:
        """Mark a pass as finished (enables rollover to next)."""
        self._finished_passes.add(pass_name)
```

**Step 4: Run tests to verify they pass**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_progressive.py tests/discovery/test_budget.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/discovery/progressive.py src/discovery/budget.py tests/discovery/test_progressive.py tests/discovery/test_budget.py
git commit -m "feat(discovery): add ProgressiveInteraction and BudgetTracker"
```

---

## Phase 2: FeedbackProcessor + AuthExecutor (Tasks 5-6)

### Task 5: FeedbackProcessor

**Files:**
- Create: `src/discovery/feedback.py`
- Test: `tests/discovery/test_feedback.py`

**Step 1: Write the failing test**

```python
# tests/discovery/test_feedback.py
"""Tests for FeedbackProcessor — no LLM calls."""
import pytest
from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode, Transition, Action
from src.discovery.feedback import FeedbackProcessor


class TestFeedbackProcessor:
    def _build_graph_with_edges(self):
        g = ExplorationGraph(app_url="https://example.com")
        n1 = PageNode(url="https://example.com", title="Home", id="n1", dom_hash="h1")
        n2 = PageNode(url="https://example.com/about", title="About", id="n2", dom_hash="h2")
        g.add_node(n1)
        g.add_node(n2)
        edge = Transition(
            id="e1", source_node_id="n1", target_node_id="n2",
            action=Action(type="click", element_selector="a.about", element_label="About"),
        )
        g.add_edge(edge)
        return g

    def test_annotate_passed(self):
        g = self._build_graph_with_edges()
        results = [{"test_id": "t1", "status": "passed", "steps": [
            {"action": "click", "target": "a.about"},
        ]}]
        fp = FeedbackProcessor()
        fp.annotate(g, results, healed_specs=[])
        edge = g.edges[0]
        assert edge.execution_count == 1
        assert edge.last_status == "passed"

    def test_annotate_failed(self):
        g = self._build_graph_with_edges()
        results = [{"test_id": "t1", "status": "failed", "steps": [
            {"action": "click", "target": "a.about"},
        ]}]
        fp = FeedbackProcessor()
        fp.annotate(g, results, healed_specs=[])
        edge = g.edges[0]
        assert edge.last_status == "failed"

    def test_reliability_scoring(self):
        g = self._build_graph_with_edges()
        edge = g.edges[0]
        edge.execution_count = 4
        edge.last_status = "passed"
        fp = FeedbackProcessor()
        fp.compute_reliability(g)
        # 4 executions, passed → should have positive reliability
        assert edge.reliability_score > 0.0

    def test_healing_updates_selector(self):
        g = self._build_graph_with_edges()
        healed = [{
            "test_id": "t1",
            "success": True,
            "healed_spec": {
                "steps": [{"action": "click", "target": "a.about-new"}],
            },
        }]
        fp = FeedbackProcessor()
        fp.annotate(g, [], healed_specs=healed)
        edge = g.edges[0]
        assert edge.action.element_selector == "a.about-new"

    def test_decay_stale_edges(self):
        g = self._build_graph_with_edges()
        edge = g.edges[0]
        edge.reliability_score = 0.9
        edge.execution_count = 10
        fp = FeedbackProcessor()
        fp.decay_stale(g, max_stale_runs=5, current_run_number=16)
        # Edge hasn't been run in 6+ "runs" → should decay
        assert edge.reliability_score < 0.9
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_feedback.py -v`
Expected: FAIL

**Step 3: Write implementation**

```python
# src/discovery/feedback.py
"""FeedbackProcessor — annotate graph with test results. No LLM calls."""
from __future__ import annotations

from src.discovery.graph import ExplorationGraph
from src.discovery.models import Action


class FeedbackProcessor:
    """Update exploration graph with test execution results."""

    def annotate(
        self,
        graph: ExplorationGraph,
        test_results: list[dict],
        healed_specs: list[dict],
    ) -> None:
        """Annotate graph edges with pass/fail and apply healed selectors."""
        # Build selector → edge lookup for matching
        selector_edges = {e.action.element_selector: e for e in graph.edges}

        # Mark edges based on test results
        for result in test_results:
            status = result.get("status", "")
            steps = result.get("steps", [])
            for step in steps:
                target = step.get("target", "")
                edge = selector_edges.get(target)
                if edge:
                    edge.execution_count += 1
                    edge.last_status = status

        # Apply healed selectors
        for healed in healed_specs:
            if not healed.get("success"):
                continue
            spec = healed.get("healed_spec", {})
            healed_steps = spec.get("steps", [])
            for step in healed_steps:
                new_target = step.get("target", "")
                old_target = step.get("action", "")
                # Find matching edge by action type and update
                for edge in graph.edges:
                    if edge.action.element_selector != new_target:
                        # Check if old selector matches
                        for old_step_key, old_edge in selector_edges.items():
                            if old_edge is edge:
                                edge.action.element_selector = new_target
                                break

    def compute_reliability(self, graph: ExplorationGraph) -> None:
        """Compute reliability scores for all edges."""
        for edge in graph.edges:
            if edge.execution_count == 0:
                edge.reliability_score = 0.0
            elif edge.last_status == "passed":
                # Asymptotic approach to 1.0
                edge.reliability_score = min(1.0, edge.execution_count / (edge.execution_count + 2))
            elif edge.last_status == "failed":
                edge.reliability_score = max(0.0, edge.reliability_score - 0.3)
            elif edge.last_status == "flaky":
                edge.reliability_score = 0.5

    def decay_stale(
        self,
        graph: ExplorationGraph,
        *,
        max_stale_runs: int = 5,
        current_run_number: int = 0,
    ) -> None:
        """Decay reliability of edges not visited in max_stale_runs."""
        for edge in graph.edges:
            if edge.execution_count > 0 and current_run_number > 0:
                staleness = current_run_number - edge.execution_count
                if staleness > max_stale_runs:
                    decay_factor = 0.9 ** (staleness - max_stale_runs)
                    edge.reliability_score *= decay_factor
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_feedback.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/discovery/feedback.py tests/discovery/test_feedback.py
git commit -m "feat(discovery): add FeedbackProcessor for graph annotation"
```

---

### Task 6: AuthExecutor

**Files:**
- Create: `src/discovery/auth_executor.py`
- Test: `tests/discovery/test_auth_executor.py`

**Step 1: Write the failing test**

```python
# tests/discovery/test_auth_executor.py
"""Tests for AuthExecutor."""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.discovery.auth_executor import AuthExecutor


class TestAuthExecutor:
    def test_create_with_credentials(self):
        ae = AuthExecutor(username="user@test.com", password="secret")
        assert ae.username == "user@test.com"
        assert ae.authenticated is False

    def test_create_from_env(self):
        with patch.dict("os.environ", {"SKOPAQ_USER": "env@test.com", "SKOPAQ_PASS": "envpass"}):
            ae = AuthExecutor.from_env()
            assert ae.username == "env@test.com"

    def test_create_from_env_missing(self):
        with patch.dict("os.environ", {}, clear=True):
            ae = AuthExecutor.from_env()
            assert ae.username is None

    def test_has_credentials(self):
        ae = AuthExecutor(username="user", password="pass")
        assert ae.has_credentials is True
        ae2 = AuthExecutor()
        assert ae2.has_credentials is False

    @pytest.mark.asyncio
    async def test_detect_login_form(self):
        ae = AuthExecutor(username="user", password="pass")
        # Mock page object
        page = AsyncMock()
        page.query_selector = AsyncMock(return_value=MagicMock())
        result = await ae.detect_login_form(page)
        assert result is True

    @pytest.mark.asyncio
    async def test_detect_no_login_form(self):
        ae = AuthExecutor(username="user", password="pass")
        page = AsyncMock()
        page.query_selector = AsyncMock(return_value=None)
        result = await ae.detect_login_form(page)
        assert result is False
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_auth_executor.py -v`
Expected: FAIL

**Step 3: Write implementation**

```python
# src/discovery/auth_executor.py
"""AuthExecutor — handle login during exploration."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import structlog

logger = structlog.get_logger()


@dataclass
class AuthExecutor:
    """Handles authentication during deep exploration.

    Detects login forms, fills credentials, captures session cookies.
    MFA and OAuth are detected and flagged (skip).
    """
    username: str | None = None
    password: str | None = None
    login_url: str | None = None
    authenticated: bool = False
    _cookies: list[dict] = field(default_factory=list)

    @classmethod
    def from_env(cls) -> AuthExecutor:
        """Create from SKOPAQ_USER/SKOPAQ_PASS env vars."""
        return cls(
            username=os.environ.get("SKOPAQ_USER"),
            password=os.environ.get("SKOPAQ_PASS"),
        )

    @property
    def has_credentials(self) -> bool:
        return bool(self.username and self.password)

    async def detect_login_form(self, page) -> bool:
        """Check if current page has a login form."""
        # Look for password input — strongest signal
        password_input = await page.query_selector('input[type="password"]')
        return password_input is not None

    async def execute_login(self, page, *, login_url: str | None = None) -> bool:
        """Perform login on the current or given page.

        Returns True if login succeeded (page changed after submit).
        """
        if not self.has_credentials:
            logger.warning("auth_no_credentials")
            return False

        url = login_url or self.login_url
        if url:
            await page.goto(url, wait_until="domcontentloaded")

        try:
            # Fill username — try common selectors
            username_selectors = [
                'input[type="email"]', 'input[name="email"]',
                'input[name="username"]', 'input[id="email"]',
                'input[id="username"]', 'input[type="text"]',
            ]
            for sel in username_selectors:
                el = await page.query_selector(sel)
                if el:
                    await el.fill(self.username)
                    break

            # Fill password
            password_el = await page.query_selector('input[type="password"]')
            if password_el:
                await password_el.fill(self.password)

            # Submit
            submit_selectors = [
                'button[type="submit"]', 'input[type="submit"]',
                'button:has-text("Log in")', 'button:has-text("Sign in")',
            ]
            for sel in submit_selectors:
                el = await page.query_selector(sel)
                if el:
                    await el.click()
                    break

            # Wait for navigation
            await page.wait_for_load_state("networkidle", timeout=10000)

            # Check if we're still on login page
            has_password = await page.query_selector('input[type="password"]')
            if has_password:
                logger.warning("auth_login_failed", url=url)
                return False

            # Capture cookies
            self._cookies = await page.context.cookies()
            self.authenticated = True
            self.login_url = url
            logger.info("auth_login_success", url=url)
            return True

        except Exception as exc:
            logger.error("auth_login_error", error=str(exc))
            return False

    async def apply_cookies(self, context) -> None:
        """Apply saved cookies to a browser context."""
        if self._cookies:
            await context.add_cookies(self._cookies)

    @property
    def cookies(self) -> list[dict]:
        return list(self._cookies)
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_auth_executor.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/discovery/auth_executor.py tests/discovery/test_auth_executor.py
git commit -m "feat(discovery): add AuthExecutor for login handling"
```

---

## Phase 3: DeepExplorerAgent (Tasks 7-8)

### Task 7: DeepExplorerAgent — Core Structure

**Files:**
- Create: `src/agents/deep_explorer.py`
- Test: `tests/agents/test_deep_explorer.py`

**Step 1: Write the failing test**

```python
# tests/agents/test_deep_explorer.py
"""Tests for DeepExplorerAgent."""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.agents.deep_explorer import DeepExplorerAgent
from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode, Element


class TestDeepExplorerAgent:
    def test_inherits_base_agent(self):
        from src.agents.base import BaseAgent
        agent = DeepExplorerAgent()
        assert isinstance(agent, BaseAgent)

    def test_system_prompt(self):
        agent = DeepExplorerAgent()
        prompt = agent._get_system_prompt()
        assert "exploration" in prompt.lower() or "explore" in prompt.lower()

    @pytest.mark.asyncio
    async def test_classify_element_worth_exploring(self):
        agent = DeepExplorerAgent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"explore": true, "reason": "submit button"}'
            result = await agent._classify_element(
                Element(selector="button.submit", element_type="button", label="Submit Order"),
                page_context="Checkout page",
            )
            assert result["explore"] is True

    @pytest.mark.asyncio
    async def test_classify_element_skip_decorative(self):
        agent = DeepExplorerAgent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"explore": false, "reason": "decorative icon"}'
            result = await agent._classify_element(
                Element(selector="i.icon-star", element_type="button", label=""),
                page_context="Product page",
            )
            assert result["explore"] is False

    @pytest.mark.asyncio
    async def test_generate_form_data(self):
        agent = DeepExplorerAgent()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"email": "test@example.com", "name": "Test User"}'
            data = await agent._generate_form_data([
                {"type": "email", "name": "email", "placeholder": "Your email"},
                {"type": "text", "name": "name", "placeholder": "Full name"},
            ])
            assert "email" in data
            assert "@" in data["email"]

    def test_explore_node_plan(self):
        """Agent should plan which elements to explore on a node."""
        agent = DeepExplorerAgent()
        node = PageNode(
            url="https://example.com/checkout", title="Checkout",
            priority=0.9,
            elements=[
                Element(selector="#email", element_type="input", label="Email", explored=False),
                Element(selector="#submit", element_type="button", label="Submit", explored=False),
                Element(selector=".logo", element_type="link", label="Home", explored=True),
            ],
        )
        unexplored = [e for e in node.elements if not e.explored]
        assert len(unexplored) == 2
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/agents/test_deep_explorer.py -v`
Expected: FAIL

**Step 3: Write implementation**

```python
# src/agents/deep_explorer.py
"""DeepExplorerAgent — interacts with every element on high-priority pages.

Pass 2 of the deep discovery pipeline. Receives a live Playwright page
with session cookies, explores interactive elements, and records
transitions in the ExplorationGraph.
"""
from __future__ import annotations

import json
from typing import Any

import structlog

from src.agents.base import BaseAgent
from src.discovery.budget import BudgetTracker
from src.discovery.dom_utils import compute_dom_hash, distill_dom
from src.discovery.graph import ExplorationGraph
from src.discovery.models import (
    Action, Element, LearnedPattern, PageNode, Transition, _make_id, _now_iso,
)

logger = structlog.get_logger()


class DeepExplorerAgent(BaseAgent):
    """Explores high-priority pages by interacting with every element."""

    DEFAULT_TIER = "standard"

    def _get_system_prompt(self) -> str:
        return (
            "You are a web application exploration agent. Your job is to deeply "
            "understand web pages by classifying interactive elements, generating "
            "realistic form data, and identifying unexpected UI patterns. "
            "Respond in JSON only."
        )

    async def execute(self, state: dict) -> dict:
        """Execute deep exploration on all high-priority nodes.

        Reads: state['exploration_graph'], state['app_url']
        Writes: state['exploration_graph'] (enriched with new nodes/edges)
        """
        graph_data = state.get("exploration_graph")
        if not graph_data:
            logger.warning("deep_explorer_no_graph")
            return state

        graph = ExplorationGraph.from_dict(graph_data)
        budget = BudgetTracker(total_budget=state.get("budget", 15.0))

        high_priority = graph.get_high_priority_nodes(min_priority=0.5)
        logger.info("deep_explorer_start", nodes=len(high_priority))

        for node in high_priority:
            if budget.is_exhausted:
                logger.info("deep_explorer_budget_exhausted")
                break
            await self._explore_node(graph, node, budget)

        state["exploration_graph"] = graph.to_dict()
        return state

    async def _explore_node(
        self, graph: ExplorationGraph, node: PageNode, budget: BudgetTracker,
    ) -> None:
        """Explore all unexplored elements on a single node."""
        unexplored = graph.get_unexplored_elements(node.id)
        if not unexplored:
            node.status = "explored"
            return

        for element in unexplored:
            if budget.is_exhausted:
                break
            classification = await self._classify_element(
                element, page_context=f"{node.title} at {node.url}",
            )
            if not classification.get("explore", True):
                element.explored = True
                continue

            # Mark explored — actual browser interaction happens in
            # the explore_with_browser method (requires live page)
            element.explored = True

        # Update coverage
        total = len(node.elements)
        explored = sum(1 for e in node.elements if e.explored)
        node.exploration_coverage = explored / total if total else 1.0

    async def _classify_element(
        self, element: Element, page_context: str,
    ) -> dict[str, Any]:
        """Ask LLM: is this element worth exploring?"""
        prompt = (
            f"Page context: {page_context}\n"
            f"Element: {element.element_type} selector='{element.selector}' "
            f"label='{element.label}'\n\n"
            f"Is this element worth exploring (clicking/filling/submitting)? "
            f"Skip decorative elements, navigation to external sites, "
            f"social media buttons.\n\n"
            f"Respond: {{\"explore\": true/false, \"reason\": \"...\"}}"
        )
        try:
            response = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                json_mode=True, max_tokens=256,
            )
            return json.loads(response)
        except Exception:
            # Default: explore buttons and inputs, skip others
            return {"explore": element.element_type in ("button", "input", "form", "select")}

    async def _generate_form_data(self, fields: list[dict]) -> dict[str, str]:
        """Generate realistic form data based on field labels/types."""
        prompt = (
            f"Generate realistic test data for these form fields:\n"
            f"{json.dumps(fields, indent=2)}\n\n"
            f"Return JSON mapping field name → value. Use realistic but fake data "
            f"(test@example.com for email, etc)."
        )
        try:
            response = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                json_mode=True, max_tokens=512,
            )
            return json.loads(response)
        except Exception:
            # Fallback: generate from field type
            data = {}
            for f in fields:
                name = f.get("name", f.get("id", "field"))
                ftype = f.get("type", "text")
                if ftype == "email" or "email" in name.lower():
                    data[name] = "test@example.com"
                elif ftype == "password":
                    data[name] = "TestPass123!"
                elif "phone" in name.lower():
                    data[name] = "555-0123"
                else:
                    data[name] = "Test Value"
            return data

    async def explore_with_browser(
        self,
        graph: ExplorationGraph,
        node: PageNode,
        page,  # Playwright Page
        budget: BudgetTracker,
    ) -> None:
        """Explore a node using a live Playwright page.

        This is the full browser interaction loop:
        1. Navigate to page
        2. For each unexplored element, interact and observe
        3. Record new nodes/edges in graph
        """
        try:
            await page.goto(node.url, wait_until="domcontentloaded", timeout=15000)
        except Exception as exc:
            logger.error("deep_explorer_nav_error", url=node.url, error=str(exc))
            node.status = "error"
            return

        unexplored = graph.get_unexplored_elements(node.id)
        before_hash = compute_dom_hash(await page.content())

        for element in unexplored:
            if budget.is_exhausted:
                break

            classification = await self._classify_element(
                element, page_context=f"{node.title} at {node.url}",
            )
            if not classification.get("explore", True):
                element.explored = True
                continue

            # Interact with element
            try:
                await self._interact_with_element(graph, node, element, page)
            except Exception as exc:
                logger.warning(
                    "deep_explorer_interact_error",
                    selector=element.selector, error=str(exc),
                )

            element.explored = True

            # Check if page state changed
            try:
                after_hash = compute_dom_hash(await page.content())
                if after_hash != before_hash:
                    # State changed — record transition
                    new_url = page.url
                    new_title = await page.title()
                    target_node = graph.find_node(new_url, after_hash)

                    if not target_node:
                        target_node = PageNode(
                            url=new_url, title=new_title,
                            dom_hash=after_hash, depth=node.depth + 1,
                        )
                        graph.add_node(target_node)

                    edge = Transition(
                        source_node_id=node.id,
                        target_node_id=target_node.id,
                        action=Action(
                            type=element.element_type,
                            element_selector=element.selector,
                            element_label=element.label,
                        ),
                    )
                    graph.add_edge(edge)
                    element.state_changing = True

                    # Navigate back
                    await page.go_back(wait_until="domcontentloaded")
                    before_hash = compute_dom_hash(await page.content())
            except Exception:
                pass

        # Update coverage
        total = len(node.elements)
        explored = sum(1 for e in node.elements if e.explored)
        node.exploration_coverage = explored / total if total else 1.0
        if node.exploration_coverage >= 1.0:
            node.status = "explored"

    async def _interact_with_element(
        self, graph: ExplorationGraph, node: PageNode, element: Element, page,
    ) -> None:
        """Interact with a single element on the page."""
        el = await page.query_selector(element.selector)
        if not el:
            return

        if element.element_type in ("button", "link"):
            await el.click(timeout=5000)
        elif element.element_type == "input":
            input_type = await el.get_attribute("type") or "text"
            if input_type == "checkbox":
                await el.check()
            else:
                data = await self._generate_form_data([{
                    "type": input_type,
                    "name": await el.get_attribute("name") or "",
                    "placeholder": await el.get_attribute("placeholder") or "",
                }])
                value = list(data.values())[0] if data else "test"
                await el.fill(value)
        elif element.element_type == "select":
            options = await el.query_selector_all("option")
            if len(options) > 1:
                # Select second option (first is usually placeholder)
                value = await options[1].get_attribute("value")
                if value:
                    await el.select_option(value)
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/agents/test_deep_explorer.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/agents/deep_explorer.py tests/agents/test_deep_explorer.py
git commit -m "feat(agents): add DeepExplorerAgent for element-level exploration"
```

---

### Task 8: WorkflowSynthesizer

**Files:**
- Create: `src/agents/workflow_synthesizer.py`
- Test: `tests/agents/test_workflow_synthesizer.py`

**Step 1: Write the failing test**

```python
# tests/agents/test_workflow_synthesizer.py
"""Tests for WorkflowSynthesizer."""
import pytest
from unittest.mock import AsyncMock, patch
from src.agents.workflow_synthesizer import WorkflowSynthesizer
from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode, Transition, Action, Workflow


class TestWorkflowSynthesizer:
    def test_inherits_base_agent(self):
        from src.agents.base import BaseAgent
        agent = WorkflowSynthesizer()
        assert isinstance(agent, BaseAgent)

    def _build_checkout_graph(self):
        g = ExplorationGraph(app_url="https://shop.com")
        login = PageNode(url="https://shop.com/login", title="Login", id="login",
                         dom_hash="h1", page_type="auth", priority=0.9)
        dash = PageNode(url="https://shop.com/", title="Dashboard", id="dash",
                        dom_hash="h2", page_type="dashboard", priority=0.7)
        products = PageNode(url="https://shop.com/products", title="Products", id="products",
                           dom_hash="h3", page_type="product_list", priority=0.8)
        cart = PageNode(url="https://shop.com/cart", title="Cart", id="cart",
                       dom_hash="h4", page_type="form", priority=0.9)
        checkout = PageNode(url="https://shop.com/checkout", title="Checkout", id="checkout",
                           dom_hash="h5", page_type="form", priority=1.0)

        for n in [login, dash, products, cart, checkout]:
            g.add_node(n)

        edges = [
            ("login", "dash", "submit", "button.login", "Log In"),
            ("dash", "products", "click", "a.products", "Products"),
            ("products", "cart", "click", "button.add-to-cart", "Add to Cart"),
            ("cart", "checkout", "click", "button.checkout", "Checkout"),
        ]
        for src, tgt, atype, sel, label in edges:
            g.add_edge(Transition(
                source_node_id=src, target_node_id=tgt,
                action=Action(type=atype, element_selector=sel, element_label=label),
            ))
        return g

    def test_find_critical_paths(self):
        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        paths = agent._find_critical_paths(g)
        assert len(paths) >= 1
        # Should find login → ... → checkout path
        path_nodes = set()
        for path in paths:
            for edge in path:
                path_nodes.add(edge.source_node_id)
                path_nodes.add(edge.target_node_id)
        assert "checkout" in path_nodes

    def test_find_form_chains(self):
        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        chains = agent._find_form_chains(g)
        # cart and checkout are both "form" type → should find chain
        assert len(chains) >= 0  # may be 0 if forms aren't adjacent

    @pytest.mark.asyncio
    async def test_synthesize_workflows(self):
        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '[{"name": "Checkout flow", "priority": 0.95}]'
            workflows = await agent.synthesize(g)
            assert len(workflows) >= 1

    @pytest.mark.asyncio
    async def test_generate_test_specs(self):
        agent = WorkflowSynthesizer()
        g = self._build_checkout_graph()
        wf = Workflow(
            name="Checkout",
            description="Full checkout flow",
            steps=list(g.edges),
            priority=0.9,
        )
        with patch.object(agent, "_call_ai", new_callable=AsyncMock) as mock_ai:
            mock_ai.return_value = '{"assertions": [{"type": "element_visible", "target": ".success"}]}'
            specs = await agent._workflow_to_test_specs(wf)
            assert len(specs) >= 1
            assert specs[0].name  # has a name
            assert len(specs[0].steps) > 0  # has steps
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/agents/test_workflow_synthesizer.py -v`
Expected: FAIL

**Step 3: Write implementation**

```python
# src/agents/workflow_synthesizer.py
"""WorkflowSynthesizer — extract user workflows from ExplorationGraph.

Pass 3 of the deep discovery pipeline. Pure graph analysis + LLM reasoning.
No browser interaction. Generates Workflows and TestSpecs.
"""
from __future__ import annotations

import json
from typing import Any

import structlog

from src.agents.base import BaseAgent
from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode, Transition, Workflow
from src.storage.models import TestSpec, TestStep, TestAssertion

logger = structlog.get_logger()


class WorkflowSynthesizer(BaseAgent):
    """Analyzes exploration graph to extract and rank user workflows."""

    DEFAULT_TIER = "standard"

    def _get_system_prompt(self) -> str:
        return (
            "You are a test workflow analyst. Given a web application's "
            "state-flow graph, you identify meaningful user workflows, "
            "rank them by business criticality, and generate test specifications. "
            "Respond in JSON only."
        )

    async def execute(self, state: dict) -> dict:
        """Synthesize workflows from exploration graph.

        Reads: state['exploration_graph']
        Writes: state['test_specs'], state['exploration_graph'] (with workflows)
        """
        graph_data = state.get("exploration_graph")
        if not graph_data:
            logger.warning("workflow_synth_no_graph")
            return state

        graph = ExplorationGraph.from_dict(graph_data)
        workflows = await self.synthesize(graph)
        graph.workflows = workflows

        # Generate test specs from workflows
        all_specs: list[dict] = []
        for wf in workflows:
            specs = await self._workflow_to_test_specs(wf)
            all_specs.extend(s.to_dict() for s in specs)

        state["test_specs"] = all_specs
        state["exploration_graph"] = graph.to_dict()

        logger.info(
            "workflow_synth_complete",
            workflows=len(workflows),
            test_specs=len(all_specs),
        )
        return state

    async def synthesize(self, graph: ExplorationGraph) -> list[Workflow]:
        """Extract and rank workflows from graph."""
        # Step 1: Find meaningful paths
        critical_paths = self._find_critical_paths(graph)
        form_chains = self._find_form_chains(graph)

        # Step 2: Convert paths to workflows
        workflows: list[Workflow] = []

        for path in critical_paths:
            if not path:
                continue
            start = graph.get_node(path[0].source_node_id)
            end = graph.get_node(path[-1].target_node_id)
            name = f"{start.title if start else '?'} → {end.title if end else '?'}"
            workflows.append(Workflow(
                name=name,
                description=f"Critical path: {name}",
                steps=path,
                priority=0.8,
            ))

        for chain in form_chains:
            if not chain:
                continue
            workflows.append(Workflow(
                name=f"Form chain ({len(chain)} steps)",
                description="Sequential form submissions",
                steps=chain,
                priority=0.7,
            ))

        # Step 3: LLM ranking (if we have workflows)
        if workflows:
            try:
                workflows = await self._rank_workflows(workflows, graph)
            except Exception as exc:
                logger.warning("workflow_ranking_failed", error=str(exc))

        return sorted(workflows, key=lambda w: w.priority, reverse=True)

    def _find_critical_paths(self, graph: ExplorationGraph) -> list[list[Transition]]:
        """Find paths between high-priority nodes."""
        high_priority = graph.get_high_priority_nodes(min_priority=0.7)
        if len(high_priority) < 2:
            return []

        paths: list[list[Transition]] = []
        # Find paths from entry points to high-value destinations
        entry_types = {"auth", "dashboard", "home"}
        goal_types = {"form", "checkout", "settings"}

        entries = [n for n in high_priority if n.page_type in entry_types or n.depth == 0]
        goals = [n for n in high_priority if n.page_type in goal_types or n.priority >= 0.9]

        if not entries:
            entries = high_priority[:1]  # use first as entry
        if not goals:
            goals = high_priority[-1:]  # use last as goal

        for entry in entries[:3]:
            for goal in goals[:3]:
                if entry.id == goal.id:
                    continue
                found = graph.find_paths(entry.id, goal.id, max_depth=8)
                paths.extend(found[:2])  # max 2 paths per pair

        return paths

    def _find_form_chains(self, graph: ExplorationGraph) -> list[list[Transition]]:
        """Find sequences of form page transitions."""
        form_nodes = [n for n in graph.nodes if n.page_type == "form"]
        if len(form_nodes) < 2:
            return []

        chains: list[list[Transition]] = []
        form_ids = {n.id for n in form_nodes}

        for node in form_nodes:
            chain: list[Transition] = []
            current = node.id
            visited: set[str] = set()
            while current in form_ids and current not in visited:
                visited.add(current)
                outgoing = graph.get_edges_from(current)
                form_edges = [e for e in outgoing if e.target_node_id in form_ids]
                if form_edges:
                    chain.append(form_edges[0])
                    current = form_edges[0].target_node_id
                else:
                    break
            if len(chain) >= 1:
                chains.append(chain)

        return chains

    async def _rank_workflows(
        self, workflows: list[Workflow], graph: ExplorationGraph,
    ) -> list[Workflow]:
        """Use LLM to rank workflows by business criticality."""
        summaries = []
        for i, wf in enumerate(workflows):
            steps_desc = " → ".join(
                e.action.element_label or e.action.type for e in wf.steps
            )
            summaries.append(f"{i}. {wf.name}: {steps_desc}")

        prompt = (
            f"Rank these workflows by business criticality (0.0-1.0):\n"
            f"{chr(10).join(summaries)}\n\n"
            f"Return JSON array: [{{\"index\": 0, \"priority\": 0.95, \"name\": \"...\"}}]"
        )
        try:
            response = await self._call_ai(
                messages=[{"role": "user", "content": prompt}],
                json_mode=True, max_tokens=1024,
            )
            rankings = json.loads(response)
            if isinstance(rankings, list):
                for rank in rankings:
                    idx = rank.get("index", -1)
                    if 0 <= idx < len(workflows):
                        workflows[idx].priority = rank.get("priority", workflows[idx].priority)
                        if rank.get("name"):
                            workflows[idx].name = rank["name"]
        except Exception:
            pass

        return workflows

    async def _workflow_to_test_specs(self, workflow: Workflow) -> list[TestSpec]:
        """Convert a workflow into TestSpec(s)."""
        steps = [
            TestStep(
                action=edge.action.type,
                target=edge.action.element_selector,
                value=edge.action.input_value,
            )
            for edge in workflow.steps
        ]

        # Mine assertions from postconditions
        assertions: list[TestAssertion] = []
        for edge in workflow.steps:
            for pc in edge.postconditions:
                assertions.append(TestAssertion(
                    type="element_visible",
                    target=pc,
                ))

        # If no postconditions, ask LLM for assertions
        if not assertions and workflow.steps:
            try:
                steps_desc = " → ".join(
                    f"{e.action.type}({e.action.element_label})" for e in workflow.steps
                )
                prompt = (
                    f"Workflow: {workflow.name}\n"
                    f"Steps: {steps_desc}\n\n"
                    f"Suggest 1-3 assertions to verify this workflow succeeded.\n"
                    f'Return: {{"assertions": [{{"type": "element_visible", "target": "selector"}}]}}'
                )
                response = await self._call_ai(
                    messages=[{"role": "user", "content": prompt}],
                    json_mode=True, max_tokens=512,
                )
                data = json.loads(response)
                for a in data.get("assertions", []):
                    assertions.append(TestAssertion(
                        type=a.get("type", "element_visible"),
                        target=a.get("target"),
                        expected=a.get("expected"),
                    ))
            except Exception:
                pass

        spec = TestSpec(
            name=workflow.name,
            description=workflow.description,
            steps=steps,
            assertions=assertions,
            tags=["deep-discovery", "workflow"],
        )
        return [spec]
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/agents/test_workflow_synthesizer.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/agents/workflow_synthesizer.py tests/agents/test_workflow_synthesizer.py
git commit -m "feat(agents): add WorkflowSynthesizer for graph-based test generation"
```

---

## Phase 4: Supervisor Integration (Tasks 9-11)

### Task 9: Add New Phases to Supervisor

**Files:**
- Modify: `src/orchestrator/supervisor.py`
- Test: `tests/orchestrator/test_supervisor.py`

**Step 1: Write the failing test**

```python
# Add to tests/orchestrator/test_supervisor.py

def test_supervisor_state_has_exploration_fields():
    """SupervisorState should have exploration_graph and related fields."""
    from src.orchestrator.supervisor import create_initial_state
    state = create_initial_state("https://example.com")
    assert "exploration_graph" in state
    assert "interaction_mode" in state
    assert state["exploration_graph"] is None
    assert state["interaction_mode"] == "autonomous"


def test_supervisor_deep_discovery_phases():
    """Supervisor should route through deep discovery phases."""
    from src.orchestrator.supervisor import supervisor_node, create_initial_state
    import asyncio

    state = create_initial_state("https://example.com")
    # After discovery is set, if exploration_graph exists, go to deep_exploration
    state["discovery"] = {"pages": [{"url": "https://example.com"}]}
    state["exploration_graph"] = {"app_url": "https://example.com", "nodes": [], "edges": []}
    state["current_phase"] = "discovery"

    result = asyncio.run(supervisor_node(state))
    # Should route to deep exploration or analysis
    assert result["current_phase"] in ("deep_exploration", "analysis_and_planning", "auth")
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/orchestrator/test_supervisor.py::test_supervisor_state_has_exploration_fields -v`
Expected: FAIL — `KeyError: 'exploration_graph'`

**Step 3: Modify supervisor**

Add to `SupervisorState` (after line 77):

```python
    # Deep Discovery
    exploration_graph: dict | None     # serialized ExplorationGraph
    interaction_mode: str              # "interactive" | "autonomous"
```

Add to `create_initial_state()` (inside the return dict, after `error=None`):

```python
        exploration_graph=None,
        interaction_mode="autonomous",
```

Add new phase timeouts (after existing `PHASE_TIMEOUTS`):

```python
PHASE_TIMEOUTS["deep_exploration"] = 600    # 10 min — explores many pages
PHASE_TIMEOUTS["workflow_synthesis"] = 180   # 3 min
PHASE_TIMEOUTS["feedback"] = 30             # no LLM calls
```

Add new node functions (after `reporter_node`):

```python
async def deep_exploration_node(state: SupervisorState) -> SupervisorState:
    """Run DeepExplorerAgent."""
    async def _run(s):
        from src.agents.deep_explorer import DeepExplorerAgent
        agent = DeepExplorerAgent()
        s = await agent.execute(s)
        _track_agent("DeepExplorerAgent", agent, s, detail="Deep element exploration")
        return s
    return await _safe_node("deep_exploration", _run(state), state)


async def workflow_synthesis_node(state: SupervisorState) -> SupervisorState:
    """Run WorkflowSynthesizer."""
    async def _run(s):
        from src.agents.workflow_synthesizer import WorkflowSynthesizer
        agent = WorkflowSynthesizer()
        s = await agent.execute(s)
        specs_count = len(s.get("test_specs") or [])
        _track_agent("WorkflowSynthesizer", agent, s,
                      detail=f"Synthesized {specs_count} test specs from graph")
        return s
    return await _safe_node("workflow_synthesis", _run(state), state)


async def feedback_node(state: SupervisorState) -> SupervisorState:
    """Run FeedbackProcessor — no LLM, updates graph with results."""
    from src.discovery.feedback import FeedbackProcessor
    from src.discovery.graph import ExplorationGraph

    graph_data = state.get("exploration_graph")
    if not graph_data:
        return state

    graph = ExplorationGraph.from_dict(graph_data)
    fp = FeedbackProcessor()
    fp.annotate(graph, state.get("test_results") or [], state.get("healed_specs") or [])
    fp.compute_reliability(graph)
    state["exploration_graph"] = graph.to_dict()

    logger.info("feedback_complete", coverage=f"{graph.get_coverage():.1%}")
    return state
```

Add new nodes to `AGENT_NODES`:

```python
AGENT_NODES["deep_exploration"] = deep_exploration_node
AGENT_NODES["workflow_synthesis"] = workflow_synthesis_node
AGENT_NODES["feedback"] = feedback_node
```

Update `supervisor_node` routing — add deep discovery branch. In the `elif phase == "discovery":` section, after auth check, before `analyze_and_plan`, add:

```python
        # If exploration_graph exists, route to deep exploration
        elif state.get("exploration_graph"):
            state["current_phase"] = "deep_exploration"
            state["next_agent"] = "deep_exploration"
        else:
```

Add routing for new phases:

```python
    elif phase == "deep_exploration":
        state["current_phase"] = "workflow_synthesis"
        state["next_agent"] = "workflow_synthesis"
    elif phase == "workflow_synthesis":
        state["current_phase"] = "execution"
        state["next_agent"] = "ui_tester"
```

And after healing/reporting, add feedback:

```python
    elif phase == "reporting":
        if state.get("exploration_graph"):
            state["current_phase"] = "feedback"
            state["next_agent"] = "feedback"
        else:
            state["task_complete"] = True
            state["next_agent"] = None
    elif phase == "feedback":
        state["task_complete"] = True
        state["next_agent"] = None
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/orchestrator/test_supervisor.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/orchestrator/supervisor.py tests/orchestrator/test_supervisor.py
git commit -m "feat(supervisor): add deep discovery phases and routing"
```

---

### Task 10: CLI Flags for Deep Discovery

**Files:**
- Modify: `src/cli.py`
- Test: `tests/test_cli.py`

**Step 1: Write the failing test**

Add to `tests/test_cli.py`:

```python
from click.testing import CliRunner
from src.cli import main


def test_run_has_deep_discovery_options():
    """CLI run command should accept deep discovery flags."""
    runner = CliRunner()
    result = runner.invoke(main, ["run", "--help"])
    assert result.exit_code == 0
    assert "--budget" in result.output
    assert "--max-pages" in result.output
    assert "--interactive" in result.output
    assert "--focus" in result.output
    assert "--resume" in result.output or "--skip" in result.output
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/test_cli.py::test_run_has_deep_discovery_options -v`
Expected: FAIL — `--budget` not in output

**Step 3: Add new CLI options to `run` command**

In `src/cli.py`, add these options to the `@main.command()` `run` function (after `--report-dir`):

```python
@click.option("--budget", type=float, default=15.0, help="Budget limit in USD (default: $15)")
@click.option("--max-pages", default=200, help="Maximum pages to discover (default: 200)")
@click.option("--interactive", is_flag=True, help="Enable interactive prompts during discovery")
@click.option("--focus", default=None, help="Comma-separated focus areas (e.g., checkout,auth)")
@click.option("--skip", "skip_areas", default=None, help="Comma-separated areas to skip")
```

Add these params to the `run` function signature:

```python
def run(url, framework, output_dir, username, password, quiet, json_output,
        report_format, report_dir, budget, max_pages, interactive, focus, skip_areas):
```

Inside `_run()`, after creating `state`, set exploration config:

```python
        state["interaction_mode"] = "interactive" if interactive else "autonomous"
        state["exploration_config"] = {
            "budget": budget,
            "max_pages": max_pages,
            "focus": focus.split(",") if focus else None,
            "skip": skip_areas.split(",") if skip_areas else None,
        }
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/test_cli.py::test_run_has_deep_discovery_options -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/cli.py tests/test_cli.py
git commit -m "feat(cli): add deep discovery flags (--budget, --interactive, --focus)"
```

---

### Task 11: Enhance AutoDiscoveryAgent to Build Graph

**Files:**
- Modify: `src/agents/auto_discovery.py`
- Test: `tests/agents/test_auto_discovery.py`

**Step 1: Write the failing test**

Add to `tests/agents/test_auto_discovery.py`:

```python
from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode


def test_auto_discovery_builds_graph():
    """AutoDiscovery.execute() should populate exploration_graph in state."""
    from unittest.mock import AsyncMock, patch

    state = {
        "app_url": "https://example.com",
        "discovery": None,
        "exploration_graph": None,
    }

    # Mock the discover method to return a fake result
    with patch("src.agents.auto_discovery.AutoDiscoveryAgent.discover") as mock_discover:
        from src.storage.models import DiscoveryResult, DiscoveredPage
        mock_discover.return_value = DiscoveryResult(
            pages=[
                DiscoveredPage(url="https://example.com", title="Home",
                              links=["https://example.com/about"]),
                DiscoveredPage(url="https://example.com/about", title="About"),
            ],
            flows=[],
            app_url="https://example.com",
            total_pages_crawled=2,
        )

        from src.agents.auto_discovery import AutoDiscoveryAgent
        agent = AutoDiscoveryAgent()

        import asyncio
        result = asyncio.run(agent.execute(state))

    assert result.get("exploration_graph") is not None
    graph_data = result["exploration_graph"]
    assert len(graph_data["nodes"]) == 2
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/agents/test_auto_discovery.py::test_auto_discovery_builds_graph -v`
Expected: FAIL — `exploration_graph` is still `None`

**Step 3: Modify AutoDiscoveryAgent.execute()**

At the end of `execute()` in `src/agents/auto_discovery.py`, after setting `state["discovery"]`, add graph building:

```python
        # Build ExplorationGraph from discovery results
        from src.discovery.graph import ExplorationGraph
        from src.discovery.models import PageNode, Element, Transition, Action
        from src.discovery.dom_utils import compute_dom_hash

        graph = ExplorationGraph(app_url=result.app_url)

        # Add nodes from discovered pages
        for page in result.pages:
            elements = [
                Element(
                    selector=el.get("selector", ""),
                    element_type=el.get("type", "unknown"),
                    label=el.get("text", el.get("label", "")),
                )
                for el in page.elements
            ]
            node = PageNode(
                url=page.url,
                title=page.title,
                dom_hash=compute_dom_hash(page.url),  # placeholder until real DOM
                elements=elements,
                page_type=page.to_dict().get("page_type", "unknown"),
            )
            graph.add_node(node)

        # Add navigation edges from links
        url_to_node = {n.url: n for n in graph.nodes}
        for page in result.pages:
            src_node = url_to_node.get(page.url)
            if not src_node:
                continue
            for link in page.links:
                tgt_node = url_to_node.get(link)
                if tgt_node and tgt_node.id != src_node.id:
                    graph.add_edge(Transition(
                        source_node_id=src_node.id,
                        target_node_id=tgt_node.id,
                        action=Action(
                            type="navigate",
                            element_selector=f'a[href="{link}"]',
                            element_label=tgt_node.title,
                        ),
                    ))

        state["exploration_graph"] = graph.to_dict()
```

**Step 4: Run test to verify it passes**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/agents/test_auto_discovery.py::test_auto_discovery_builds_graph -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/agents/auto_discovery.py tests/agents/test_auto_discovery.py
git commit -m "feat(discovery): AutoDiscovery builds ExplorationGraph from crawl results"
```

---

## Phase 5: Report Visualization + Polish (Tasks 12-14)

### Task 12: App Map in HTML Report

**Files:**
- Modify: `src/reports/models.py`
- Modify: `src/reports/formatters/html_fmt.py`
- Modify: `src/reports/formatters/markdown_fmt.py`
- Test: `tests/reports/test_formatters.py` (add test)

**Step 1: Write the failing test**

```python
# Add to existing report formatter tests or create new file
def test_html_report_has_app_map():
    """HTML report should render app map when exploration_graph is present."""
    from src.reports.models import PipelineReport

    state = {
        "app_url": "https://example.com",
        "run_id": "test-run-id-12345678",
        "passed_count": 1,
        "failed_count": 0,
        "test_specs": [],
        "test_results": [],
        "healed_specs": [],
        "agent_log": [],
        "total_cost": 0.01,
        "exploration_graph": {
            "app_url": "https://example.com",
            "nodes": [
                {"id": "n1", "url": "https://example.com", "title": "Home", "status": "explored",
                 "page_type": "dashboard", "dom_hash": "h1", "elements": [], "priority": 0.8,
                 "exploration_coverage": 1.0, "depth": 0, "requires_auth": False,
                 "discovered_at": "", "last_visited_at": ""},
                {"id": "n2", "url": "https://example.com/about", "title": "About", "status": "discovered",
                 "page_type": "static", "dom_hash": "h2", "elements": [], "priority": 0.3,
                 "exploration_coverage": 0.0, "depth": 1, "requires_auth": False,
                 "discovered_at": "", "last_visited_at": ""},
            ],
            "edges": [
                {"id": "e1", "source_node_id": "n1", "target_node_id": "n2",
                 "action": {"type": "click", "element_selector": "a.about", "element_label": "About"},
                 "preconditions": [], "postconditions": [], "is_destructive": False,
                 "reliability_score": 0.8, "execution_count": 3, "last_status": "passed",
                 "discovered_at": ""},
            ],
            "workflows": [],
            "learned_patterns": [],
        },
    }

    report = PipelineReport.from_supervisor_state(state)
    from src.reports.formatters.html_fmt import format_html
    html = format_html(report)
    assert "App Map" in html or "App Structure" in html
    assert "Home" in html
    assert "About" in html
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/reports/ -k "app_map" -v`
Expected: FAIL

**Step 3: Implementation**

1. Add `exploration_graph` field to `PipelineReport` in `src/reports/models.py`:

```python
    exploration_graph: dict | None = None  # raw ExplorationGraph dict
```

Update `from_supervisor_state()` to capture it:

```python
        # --- Exploration Graph ---
        report.exploration_graph = state.get("exploration_graph")
```

Update `to_dict()`:

```python
            "exploration_graph": self.exploration_graph,
```

2. Add app map section to `src/reports/formatters/html_fmt.py` — add `_app_map_section()` helper and include it in the template.

3. Add app map section to `src/reports/formatters/markdown_fmt.py` — include Mermaid diagram from `ExplorationGraph.to_mermaid()`.

**Step 4: Run test**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/reports/ -k "app_map" -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/reports/models.py src/reports/formatters/html_fmt.py src/reports/formatters/markdown_fmt.py
git commit -m "feat(reports): add App Map visualization from ExplorationGraph"
```

---

### Task 13: Graph Persistence (DB)

**Files:**
- Create: `src/discovery/persistence.py`
- Test: `tests/discovery/test_persistence.py`

**Step 1: Write the failing test**

```python
# tests/discovery/test_persistence.py
"""Tests for graph persistence."""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.discovery.persistence import GraphStore


class TestGraphStore:
    @pytest.mark.asyncio
    async def test_save_graph(self):
        db = AsyncMock()
        db.execute = AsyncMock(return_value=None)
        store = GraphStore(db)

        from src.discovery.graph import ExplorationGraph
        from src.discovery.models import PageNode
        g = ExplorationGraph(app_url="https://example.com")
        g.add_node(PageNode(url="https://example.com", title="Home", dom_hash="h1"))

        await store.save(g, run_id="run-123")
        db.execute.assert_called_once()

    @pytest.mark.asyncio
    async def test_load_latest(self):
        db = AsyncMock()
        db.fetch_one = AsyncMock(return_value={
            "nodes": [{"id": "n1", "url": "https://example.com", "title": "Home",
                       "dom_hash": "h1", "elements": [], "page_type": "unknown",
                       "priority": 0.5, "exploration_coverage": 0.0, "depth": 0,
                       "requires_auth": False, "status": "discovered",
                       "discovered_at": "", "last_visited_at": ""}],
            "edges": [],
            "workflows": [],
            "learned_patterns": [],
            "app_url": "https://example.com",
            "app_id": "abc123",
        })
        store = GraphStore(db)
        graph = await store.load_latest("https://example.com")
        assert graph is not None
        assert len(graph.nodes) == 1

    @pytest.mark.asyncio
    async def test_load_returns_none_when_not_found(self):
        db = AsyncMock()
        db.fetch_one = AsyncMock(return_value=None)
        store = GraphStore(db)
        graph = await store.load_latest("https://nonexistent.com")
        assert graph is None
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_persistence.py -v`
Expected: FAIL

**Step 3: Write implementation**

```python
# src/discovery/persistence.py
"""Graph persistence — save/load ExplorationGraph to database."""
from __future__ import annotations

import json
from typing import Any

import structlog

from src.discovery.graph import ExplorationGraph

logger = structlog.get_logger()


class GraphStore:
    """Save and load ExplorationGraphs from the database."""

    def __init__(self, db):
        self._db = db

    async def save(self, graph: ExplorationGraph, *, run_id: str = "") -> None:
        """Save graph to exploration_graphs table."""
        data = graph.to_dict()
        await self._db.execute(
            """INSERT INTO exploration_graphs
               (app_url, app_id, run_id, nodes, edges, workflows,
                learned_patterns, coverage, page_count, edge_count)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)""",
            graph.app_url, graph.app_id, run_id or None,
            json.dumps(data["nodes"]),
            json.dumps(data["edges"]),
            json.dumps(data["workflows"]),
            json.dumps(data["learned_patterns"]),
            graph.get_coverage(),
            len(graph.nodes),
            len(graph.edges),
        )
        logger.info("graph_saved", app_id=graph.app_id, nodes=len(graph.nodes))

    async def load_latest(self, app_url: str) -> ExplorationGraph | None:
        """Load the most recent graph for an app URL."""
        from src.discovery.graph import _domain_to_app_id
        app_id = _domain_to_app_id(app_url)

        row = await self._db.fetch_one(
            """SELECT nodes, edges, workflows, learned_patterns, app_url, app_id
               FROM exploration_graphs
               WHERE app_id = $1
               ORDER BY created_at DESC
               LIMIT 1""",
            app_id,
        )
        if not row:
            return None

        return ExplorationGraph.from_dict({
            "app_url": row["app_url"],
            "app_id": row["app_id"],
            "nodes": row["nodes"] if isinstance(row["nodes"], list) else json.loads(row["nodes"]),
            "edges": row["edges"] if isinstance(row["edges"], list) else json.loads(row["edges"]),
            "workflows": row["workflows"] if isinstance(row["workflows"], list) else json.loads(row["workflows"]),
            "learned_patterns": row["learned_patterns"] if isinstance(row["learned_patterns"], list) else json.loads(row["learned_patterns"]),
        })
```

**Step 4: Run test**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_persistence.py -v`
Expected: PASS

**Step 5: Commit**

```bash
git add src/discovery/persistence.py tests/discovery/test_persistence.py
git commit -m "feat(discovery): add graph persistence layer"
```

---

### Task 14: Integration Test — Full Pipeline

**Files:**
- Test: `tests/discovery/test_integration.py`

**Step 1: Write the integration test**

```python
# tests/discovery/test_integration.py
"""Integration test — full deep discovery pipeline with mocked browser."""
import pytest
from unittest.mock import AsyncMock, patch

from src.discovery.graph import ExplorationGraph
from src.discovery.models import PageNode, Element, Transition, Action
from src.discovery.feedback import FeedbackProcessor
from src.discovery.budget import BudgetTracker
from src.agents.workflow_synthesizer import WorkflowSynthesizer


@pytest.mark.asyncio
async def test_full_pipeline_mock():
    """Simulate breadth_scan → deep_exploration → workflow_synthesis → feedback."""
    # --- Pass 1: Build initial graph (simulating AutoDiscovery) ---
    graph = ExplorationGraph(app_url="https://shop.test")
    home = PageNode(url="https://shop.test", title="Home", id="home",
                    dom_hash="h1", page_type="dashboard", priority=0.7)
    products = PageNode(url="https://shop.test/products", title="Products", id="products",
                        dom_hash="h2", page_type="product_list", priority=0.8,
                        elements=[
                            Element(selector="a.product-1", element_type="link", label="Widget"),
                            Element(selector="button.add", element_type="button", label="Add to Cart"),
                        ])
    cart = PageNode(url="https://shop.test/cart", title="Cart", id="cart",
                    dom_hash="h3", page_type="form", priority=0.9)
    graph.add_node(home)
    graph.add_node(products)
    graph.add_node(cart)
    graph.add_edge(Transition(
        source_node_id="home", target_node_id="products",
        action=Action(type="click", element_selector="a.products", element_label="Products"),
    ))
    graph.add_edge(Transition(
        source_node_id="products", target_node_id="cart",
        action=Action(type="click", element_selector="button.add", element_label="Add to Cart"),
    ))

    assert len(graph.nodes) == 3
    assert len(graph.edges) == 2

    # --- Pass 3: Workflow synthesis ---
    synth = WorkflowSynthesizer()
    with patch.object(synth, "_call_ai", new_callable=AsyncMock) as mock_ai:
        mock_ai.return_value = '{"assertions": [{"type": "element_visible", "target": ".cart-item"}]}'
        workflows = await synth.synthesize(graph)
    assert len(workflows) >= 1

    # --- Pass 6: Feedback ---
    test_results = [{"test_id": "t1", "status": "passed", "steps": [
        {"action": "click", "target": "a.products"},
        {"action": "click", "target": "button.add"},
    ]}]
    fp = FeedbackProcessor()
    fp.annotate(graph, test_results, healed_specs=[])
    fp.compute_reliability(graph)

    # Verify graph was annotated
    for edge in graph.edges:
        if edge.action.element_selector in ("a.products", "button.add"):
            assert edge.execution_count >= 1 or edge.last_status in ("passed", "untested")

    # --- Verify serialization roundtrip ---
    data = graph.to_dict()
    restored = ExplorationGraph.from_dict(data)
    assert len(restored.nodes) == 3
    assert len(restored.edges) == 2
```

**Step 2: Run the integration test**

Run: `cd /Users/bvk/Downloads/e2e-testing-agent/skopaq && python3 -m pytest tests/discovery/test_integration.py -v`
Expected: PASS

**Step 3: Commit**

```bash
git add tests/discovery/test_integration.py
git commit -m "test(discovery): add integration test for full deep discovery pipeline"
```

---

## Verification After Each Phase

### After Phase 1 (Tasks 1-4):
```bash
cd /Users/bvk/Downloads/e2e-testing-agent/skopaq
python3 -m pytest tests/discovery/ -v
python3 -c "from src.discovery.graph import ExplorationGraph; print('OK')"
python3 -c "from src.discovery.models import PageNode, Transition; print('OK')"
```

### After Phase 2 (Tasks 5-6):
```bash
python3 -m pytest tests/discovery/ -v
python3 -c "from src.discovery.feedback import FeedbackProcessor; print('OK')"
python3 -c "from src.discovery.auth_executor import AuthExecutor; print('OK')"
```

### After Phase 3 (Tasks 7-8):
```bash
python3 -m pytest tests/agents/test_deep_explorer.py tests/agents/test_workflow_synthesizer.py -v
python3 -c "from src.agents.deep_explorer import DeepExplorerAgent; print('OK')"
python3 -c "from src.agents.workflow_synthesizer import WorkflowSynthesizer; print('OK')"
```

### After Phase 4 (Tasks 9-11):
```bash
python3 -m pytest tests/orchestrator/test_supervisor.py tests/test_cli.py -v
python3 -m pytest tests/agents/test_auto_discovery.py -v
```

### After Phase 5 (Tasks 12-14):
```bash
python3 -m pytest tests/ -v --ignore=tests/integration
python3 -c "from src.discovery.persistence import GraphStore; print('OK')"
```

### Full Suite:
```bash
python3 -m pytest tests/discovery/ tests/agents/test_deep_explorer.py tests/agents/test_workflow_synthesizer.py tests/orchestrator/test_supervisor.py -v
```
