"""Data models for the Skopaq testing pipeline."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class TestStatus(StrEnum):
    """Status of a single test execution."""

    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    HEALED = "healed"
    SKIPPED = "skipped"


# ---------------------------------------------------------------------------
# Test building blocks
# ---------------------------------------------------------------------------


@dataclass
class TestStep:
    """A single UI or API action within a test."""

    action: str
    target: str
    value: str | None = None
    timeout: int = 5000

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "target": self.target,
            "value": self.value,
            "timeout": self.timeout,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TestStep:
        return cls(
            action=data.get("action", ""),
            target=data.get("target", ""),
            value=data.get("value"),
            timeout=data.get("timeout", 5000),
        )


@dataclass
class TestAssertion:
    """An assertion to verify after executing test steps."""

    type: str
    target: str | None = None
    expected: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "target": self.target,
            "expected": self.expected,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TestAssertion:
        return cls(
            type=data.get("type", "element_visible"),
            target=data.get("target"),
            expected=data.get("expected"),
        )


@dataclass
class TestSpec:
    """Complete specification for a single test case."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    description: str = ""
    steps: list[TestStep] = field(default_factory=list)
    assertions: list[TestAssertion] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
            "assertions": [a.to_dict() for a in self.assertions],
            "tags": list(self.tags),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TestSpec:
        return cls(
            id=data.get("id", str(uuid.uuid4())),
            name=data.get("name", ""),
            description=data.get("description", ""),
            steps=[TestStep.from_dict(s) for s in data.get("steps", [])],
            assertions=[TestAssertion.from_dict(a) for a in data.get("assertions", [])],
            tags=data.get("tags", []),
        )


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


@dataclass
class TestResult:
    """Outcome of executing a single test."""

    test_id: str
    status: TestStatus
    duration_seconds: float = 0.0
    error_message: str | None = None
    screenshot: bytes | None = None
    steps_passed: int = 0
    steps_failed: int = 0
    healed: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_id": self.test_id,
            "status": str(self.status),
            "duration_seconds": self.duration_seconds,
            "error_message": self.error_message,
            "steps_passed": self.steps_passed,
            "steps_failed": self.steps_failed,
            "healed": self.healed,
            "created_at": self.created_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------


@dataclass
class DiscoveredPage:
    """A page found during app crawling."""

    url: str = ""
    title: str = ""
    elements: list[dict[str, Any]] = field(default_factory=list)
    forms: list[dict[str, Any]] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "elements": self.elements,
            "forms": self.forms,
            "links": self.links,
        }


@dataclass
class DiscoveryResult:
    """Complete output of an app discovery crawl."""

    pages: list[DiscoveredPage] = field(default_factory=list)
    flows: list[dict[str, Any]] = field(default_factory=list)
    test_suggestions: list[dict[str, Any]] = field(default_factory=list)
    app_url: str = ""
    total_pages_crawled: int = 0
    auth_detected: bool = False
    login_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "pages": [p.to_dict() for p in self.pages],
            "flows": self.flows,
            "test_suggestions": self.test_suggestions,
            "app_url": self.app_url,
            "total_pages_crawled": self.total_pages_crawled,
            "auth_detected": self.auth_detected,
            "login_url": self.login_url,
        }


# ---------------------------------------------------------------------------
# Healing
# ---------------------------------------------------------------------------


@dataclass
class HealingRecord:
    """Record of a self-healing attempt on a failed test."""

    test_id: str
    failure_type: str
    error_message: str
    fix_applied: str
    success: bool = False
    attempt: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_id": self.test_id,
            "failure_type": self.failure_type,
            "error_message": self.error_message,
            "fix_applied": self.fix_applied,
            "success": self.success,
            "attempt": self.attempt,
            "created_at": self.created_at.isoformat(),
        }


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


@dataclass
class PipelineRun:
    """Top-level record for a full test pipeline execution."""

    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    app_url: str = ""
    status: str = "pending"
    discovery: DiscoveryResult | None = None
    test_specs: list[TestSpec] = field(default_factory=list)
    results: list[TestResult] = field(default_factory=list)
    healing_records: list[HealingRecord] = field(default_factory=list)
    total_cost: float = 0.0
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: datetime | None = None

    @property
    def passed(self) -> int:
        """Number of tests that passed."""
        return sum(1 for r in self.results if r.status == TestStatus.PASSED)

    @property
    def failed(self) -> int:
        """Number of tests that failed."""
        return sum(1 for r in self.results if r.status == TestStatus.FAILED)

    @property
    def healed(self) -> int:
        """Number of tests that were healed."""
        return sum(1 for r in self.results if r.status == TestStatus.HEALED)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "app_url": self.app_url,
            "status": self.status,
            "discovery": self.discovery.to_dict() if self.discovery else None,
            "test_specs": [s.to_dict() for s in self.test_specs],
            "results": [r.to_dict() for r in self.results],
            "healing_records": [h.to_dict() for h in self.healing_records],
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "passed": self.passed,
            "failed": self.failed,
            "healed": self.healed,
        }
