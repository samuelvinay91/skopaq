"""Ground truth definitions for benchmark test applications.

A :class:`GroundTruth` describes the *ideal* discovery for an application:
which pages exist, which interactive elements are on each page, what user
flows are possible, and what business rules must hold.

Benchmark scorers compare agent output against a ``GroundTruth`` to produce
quantitative coverage metrics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GroundTruthElement:
    """A single interactive element on a page.

    Attributes
    ----------
    type : str
        Element category (``button``, ``link``, ``input``, ``form``,
        ``checkbox``).
    text : str
        Visible text or label.
    selector : str
        CSS / data-testid selector that uniquely identifies the element.
    page : str
        The page URL path this element lives on (e.g. ``/todos``).
    action : str
        Primary interaction (``click``, ``fill``, ``check``, ``submit``).
    purpose : str
        Human-readable description of what the element does.
    """

    type: str
    text: str
    selector: str
    page: str
    action: str = "click"
    purpose: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "text": self.text,
            "selector": self.selector,
            "page": self.page,
            "action": self.action,
            "purpose": self.purpose,
        }


@dataclass
class GroundTruthFlow:
    """A user journey spanning one or more pages.

    Attributes
    ----------
    name : str
        Short descriptive name (e.g. ``Add a new todo``).
    description : str
        What the flow achieves from the user's perspective.
    category : str
        Flow category (``navigation``, ``crud``, ``validation``,
        ``state_management``).
    priority : str
        ``critical``, ``high``, ``medium``, or ``low``.
    steps : list[dict]
        Ordered steps, each with ``page`` and ``action`` keys.
    """

    name: str
    description: str
    category: str = "user_journey"
    priority: str = "medium"
    steps: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "priority": self.priority,
            "steps": list(self.steps),
        }


@dataclass
class GroundTruthPage:
    """A page in the application.

    Attributes
    ----------
    path : str
        URL path (e.g. ``/todos``).
    title : str
        Expected ``<title>`` text.
    page_type : str
        Category (``landing``, ``list``, ``detail``, ``about``, ``health``).
    description : str
        What this page is for.
    """

    path: str
    title: str
    page_type: str = "other"
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "title": self.title,
            "page_type": self.page_type,
            "description": self.description,
        }


@dataclass
class GroundTruthEndpoint:
    """A backend API endpoint.

    Attributes
    ----------
    method : str
        HTTP method (``GET``, ``POST``, ``PATCH``, ``DELETE``).
    path : str
        URL path (e.g. ``/api/todos``).
    description : str
        What this endpoint does.
    request_body : dict | None
        Example request body (for ``POST``/``PATCH``).
    response_status : int
        Expected success status code.
    response_schema : dict | None
        Simplified expected response shape.
    """

    method: str
    path: str
    description: str = ""
    request_body: dict[str, Any] | None = None
    response_status: int = 200
    response_schema: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "path": self.path,
            "description": self.description,
            "request_body": self.request_body,
            "response_status": self.response_status,
            "response_schema": self.response_schema,
        }


@dataclass
class GroundTruthRule:
    """A business rule or validation constraint.

    Attributes
    ----------
    name : str
        Short name for the rule.
    description : str
        What the rule enforces.
    rule_type : str
        Category (``validation``, ``constraint``, ``error_handling``).
    """

    name: str
    description: str
    rule_type: str = "validation"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "rule_type": self.rule_type,
        }


@dataclass
class GroundTruth:
    """Complete ground truth for a test application.

    This is the *ideal* discovery: what a perfect agent would find.
    Benchmark scorers compare agent output against this to produce
    quantitative coverage metrics.
    """

    app_name: str
    pages: list[GroundTruthPage] = field(default_factory=list)
    interactive_elements: list[GroundTruthElement] = field(default_factory=list)
    user_flows: list[GroundTruthFlow] = field(default_factory=list)
    api_endpoints: list[GroundTruthEndpoint] = field(default_factory=list)
    business_rules: list[GroundTruthRule] = field(default_factory=list)

    # ------------------------------------------------------------------
    # Convenience accessors
    # ------------------------------------------------------------------

    def elements_on_page(self, page_path: str) -> list[GroundTruthElement]:
        """Return all interactive elements on a given page."""
        return [e for e in self.interactive_elements if e.page == page_path]

    def flows_by_priority(self, priority: str) -> list[GroundTruthFlow]:
        """Return flows matching a priority level."""
        return [f for f in self.user_flows if f.priority == priority]

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return {
            "app_name": self.app_name,
            "pages": [p.to_dict() for p in self.pages],
            "interactive_elements": [e.to_dict() for e in self.interactive_elements],
            "user_flows": [f.to_dict() for f in self.user_flows],
            "api_endpoints": [ep.to_dict() for ep in self.api_endpoints],
            "business_rules": [r.to_dict() for r in self.business_rules],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> GroundTruth:
        return cls(
            app_name=data.get("app_name", ""),
            pages=[
                GroundTruthPage(**p) for p in data.get("pages", [])
            ],
            interactive_elements=[
                GroundTruthElement(**e) for e in data.get("interactive_elements", [])
            ],
            user_flows=[
                GroundTruthFlow(**f) for f in data.get("user_flows", [])
            ],
            api_endpoints=[
                GroundTruthEndpoint(**ep) for ep in data.get("api_endpoints", [])
            ],
            business_rules=[
                GroundTruthRule(**r) for r in data.get("business_rules", [])
            ],
        )
