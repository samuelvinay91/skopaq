"""Data models for the ExplorationGraph — pages, elements, transitions, workflows."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def _new_id() -> str:
    return str(uuid.uuid4())


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Element — an interactive DOM element on a page
# ---------------------------------------------------------------------------


@dataclass
class Element:
    """A single interactive element found on a page."""

    selector: str
    element_type: str  # "button", "input", "link", "select", …
    label: str
    explored: bool = False
    state_changing: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "selector": self.selector,
            "element_type": self.element_type,
            "label": self.label,
            "explored": self.explored,
            "state_changing": self.state_changing,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Element:
        return cls(
            selector=d["selector"],
            element_type=d["element_type"],
            label=d["label"],
            explored=d.get("explored", False),
            state_changing=d.get("state_changing", False),
        )


# ---------------------------------------------------------------------------
# Action — describes what the agent did to trigger a transition
# ---------------------------------------------------------------------------


@dataclass
class Action:
    """An action performed on an element (click, type, select, …)."""

    type: str  # "click", "type", "select", "navigate", …
    element_selector: str = ""
    input_value: str | None = None
    element_label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "element_selector": self.element_selector,
            "input_value": self.input_value,
            "element_label": self.element_label,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Action:
        return cls(
            type=d["type"],
            element_selector=d.get("element_selector", ""),
            input_value=d.get("input_value"),
            element_label=d.get("element_label", ""),
        )


# ---------------------------------------------------------------------------
# PageNode — a unique page/state in the exploration graph
# ---------------------------------------------------------------------------


@dataclass
class PageNode:
    """A page (or distinct UI state) discovered during exploration."""

    url: str
    title: str

    # Identity
    id: str = field(default_factory=_new_id)
    page_type: str = "unknown"  # "auth", "form", "list", "detail", "dashboard", …
    dom_hash: str | None = None
    screenshot_b64: str | None = None

    # Children
    elements: list[Element] = field(default_factory=list)

    # Exploration metadata
    exploration_coverage: float = 0.0  # 0.0–1.0
    priority: float = 0.5
    depth: int = 0
    requires_auth: bool = False
    status: str = "discovered"  # "discovered", "exploring", "explored", "blocked"

    # Timestamps
    discovered_at: str = field(default_factory=_now_iso)
    last_visited_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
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
    def from_dict(cls, d: dict[str, Any]) -> PageNode:
        elements = [Element.from_dict(e) for e in d.get("elements", [])]
        return cls(
            url=d["url"],
            title=d["title"],
            id=d.get("id", _new_id()),
            page_type=d.get("page_type", "unknown"),
            dom_hash=d.get("dom_hash"),
            screenshot_b64=d.get("screenshot_b64"),
            elements=elements,
            exploration_coverage=d.get("exploration_coverage", 0.0),
            priority=d.get("priority", 0.5),
            depth=d.get("depth", 0),
            requires_auth=d.get("requires_auth", False),
            status=d.get("status", "discovered"),
            discovered_at=d.get("discovered_at", _now_iso()),
            last_visited_at=d.get("last_visited_at"),
        )


# ---------------------------------------------------------------------------
# Transition — a directed edge between two PageNodes
# ---------------------------------------------------------------------------


@dataclass
class Transition:
    """A directed edge: source_node --action--> target_node."""

    source_node_id: str
    target_node_id: str
    action: Action

    # Identity
    id: str = field(default_factory=_new_id)

    # Context
    preconditions: list[str] = field(default_factory=list)
    postconditions: list[str] = field(default_factory=list)
    is_destructive: bool = False

    # Reliability tracking
    reliability_score: float = 0.0  # 0.0–1.0
    execution_count: int = 0
    last_status: str = "untested"  # "untested", "passed", "failed", "flaky"
    last_run_number: int = 0  # run number when this edge was last exercised

    # Timestamp
    discovered_at: str = field(default_factory=_now_iso)

    def to_dict(self) -> dict[str, Any]:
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
            "last_run_number": self.last_run_number,
            "discovered_at": self.discovered_at,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Transition:
        return cls(
            source_node_id=d["source_node_id"],
            target_node_id=d["target_node_id"],
            action=Action.from_dict(d["action"]),
            id=d.get("id", _new_id()),
            preconditions=d.get("preconditions", []),
            postconditions=d.get("postconditions", []),
            is_destructive=d.get("is_destructive", False),
            reliability_score=d.get("reliability_score", 0.0),
            execution_count=d.get("execution_count", 0),
            last_status=d.get("last_status", "untested"),
            last_run_number=d.get("last_run_number", 0),
            discovered_at=d.get("discovered_at", _now_iso()),
        )


# ---------------------------------------------------------------------------
# Workflow — a named sequence of transitions (e.g. "login flow")
# ---------------------------------------------------------------------------


@dataclass
class Workflow:
    """A named sequence of steps representing a user workflow."""

    name: str
    description: str

    steps: list[Action] = field(default_factory=list)
    priority: float = 0.5
    assertions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
            "priority": self.priority,
            "assertions": self.assertions,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Workflow:
        steps = [Action.from_dict(s) for s in d.get("steps", [])]
        return cls(
            name=d["name"],
            description=d["description"],
            steps=steps,
            priority=d.get("priority", 0.5),
            assertions=d.get("assertions", []),
        )


# ---------------------------------------------------------------------------
# LearnedPattern — a pattern the agent has learned across runs
# ---------------------------------------------------------------------------


@dataclass
class LearnedPattern:
    """A pattern the agent has learned (e.g. dismiss cookie banner)."""

    trigger: str  # what triggers this pattern (e.g. "cookie-consent-modal")
    classification: str  # category (e.g. "dismissable_overlay", "captcha_barrier")
    action: str  # what to do (e.g. "dismiss", "skip", "fill")
    confidence: float  # 0.0–1.0; increases with repeated encounters
    source_run_id: str  # the run that first observed this pattern

    @property
    def is_locked(self) -> bool:
        """A pattern is locked (stable) once confidence reaches 1.0."""
        return self.confidence >= 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "trigger": self.trigger,
            "classification": self.classification,
            "action": self.action,
            "confidence": self.confidence,
            "source_run_id": self.source_run_id,
            "is_locked": self.is_locked,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> LearnedPattern:
        return cls(
            trigger=d["trigger"],
            classification=d["classification"],
            action=d["action"],
            confidence=d["confidence"],
            source_run_id=d["source_run_id"],
        )
