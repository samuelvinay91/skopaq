"""Mutation engine for test applications.

Systematically mutates a test app's source files (HTML templates, Python
routes) to test whether generated tests detect the breakage.  Every mutation
is recorded in a :class:`MutationRecord` so it can be reverted deterministically.

Usage::

    engine = MutationEngine(seed=42)
    record = engine.apply_mutation("test-apps/todo-app", "selector_rename")
    # ... run tests, check if they fail ...
    engine.revert_mutation(record)
"""

from __future__ import annotations

import os
import random
import re
import shutil
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Mutation types
# ---------------------------------------------------------------------------


class MutationType(StrEnum):
    """Categories of mutations that can be injected."""

    SELECTOR_RENAME = "selector_rename"
    TEXT_CHANGE = "text_change"
    ELEMENT_REMOVAL = "element_removal"
    ROUTE_CHANGE = "route_change"
    API_SCHEMA_CHANGE = "api_schema_change"
    VALIDATION_REMOVAL = "validation_removal"
    LAYOUT_CHANGE = "layout_change"


# ---------------------------------------------------------------------------
# Mutation record
# ---------------------------------------------------------------------------


@dataclass
class MutationRecord:
    """Describes a single mutation that was applied.

    Fields
    ------
    mutation_type : MutationType
        Which category of mutation.
    file_path : str
        Absolute path to the mutated file.
    original_content : str
        Full file content *before* the mutation.
    mutated_content : str
        Full file content *after* the mutation.
    description : str
        Human-readable description of what changed.
    details : dict
        Mutation-specific metadata (old selector, new selector, etc.).
    """

    mutation_type: MutationType
    file_path: str
    original_content: str
    mutated_content: str
    description: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mutation_type": str(self.mutation_type),
            "file_path": self.file_path,
            "description": self.description,
            "details": self.details,
        }


# ---------------------------------------------------------------------------
# Mutation engine
# ---------------------------------------------------------------------------


class MutationEngine:
    """Applies and reverts source-level mutations on test applications.

    Parameters
    ----------
    seed : int | None
        Random seed for reproducible mutation selection.  When ``None``,
        mutations are non-deterministic.
    """

    MUTATION_TYPES: list[str] = [m.value for m in MutationType]

    def __init__(self, seed: int | None = None):
        self._rng = random.Random(seed)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def apply_mutation(
        self,
        app_dir: str,
        mutation_type: str,
    ) -> MutationRecord:
        """Apply a single mutation of *mutation_type* to the app at *app_dir*.

        Returns a :class:`MutationRecord` that can be passed to
        :meth:`revert_mutation`.

        Raises
        ------
        ValueError
            If the mutation type is unknown.
        FileNotFoundError
            If the target file does not exist.
        RuntimeError
            If the mutation could not be applied (e.g. target string not found).
        """
        mtype = MutationType(mutation_type)
        handler = _MUTATION_HANDLERS.get(mtype)
        if handler is None:
            raise ValueError(f"Unknown mutation type: {mutation_type}")
        return handler(self, app_dir)

    def revert_mutation(self, record: MutationRecord) -> None:
        """Restore the file to its original content."""
        Path(record.file_path).write_text(record.original_content, encoding="utf-8")

    def apply_batch(
        self,
        app_dir: str,
        count: int = 10,
        *,
        types: list[str] | None = None,
    ) -> list[MutationRecord]:
        """Apply *count* random mutations (with replacement from *types*).

        Parameters
        ----------
        app_dir : str
            Root of the test application.
        count : int
            Number of mutations to apply.
        types : list[str] | None
            Mutation types to choose from.  If ``None``, all types are used.

        Returns
        -------
        list[MutationRecord]
            Records in the order they were applied.  Revert in reverse order.
        """
        allowed = types or self.MUTATION_TYPES
        records: list[MutationRecord] = []
        for _ in range(count):
            mt = self._rng.choice(allowed)
            try:
                rec = self.apply_mutation(app_dir, mt)
                records.append(rec)
            except (RuntimeError, FileNotFoundError):
                # Skip mutations that cannot be applied (e.g. already mutated)
                continue
        return records

    def revert_all(self, records: list[MutationRecord]) -> None:
        """Revert all mutations in reverse order."""
        for record in reversed(records):
            self.revert_mutation(record)

    # ------------------------------------------------------------------
    # Mutation implementations
    # ------------------------------------------------------------------

    def _mutate_selector_rename(self, app_dir: str) -> MutationRecord:
        """Rename an HTML id or data-testid attribute."""
        targets = [
            ("templates/todos.html", 'id="add-btn"', 'id="submit-btn"'),
            ("templates/todos.html", 'data-testid="add-btn"', 'data-testid="submit-btn"'),
            ("templates/todos.html", 'id="new-todo"', 'id="todo-input"'),
            ("templates/todos.html", 'data-testid="new-todo-input"', 'data-testid="todo-input"'),
            ("templates/index.html", 'id="get-started"', 'id="begin-now"'),
            ("templates/todos.html", 'data-testid="todo-check"', 'data-testid="toggle-checkbox"'),
            ("templates/todos.html", 'data-testid="delete-btn"', 'data-testid="remove-btn"'),
        ]
        return self._apply_string_replacement(
            app_dir, targets, MutationType.SELECTOR_RENAME
        )

    def _mutate_text_change(self, app_dir: str) -> MutationRecord:
        """Change visible text labels."""
        targets = [
            ("templates/index.html", "Get Started", "Begin Now"),
            ("templates/todos.html", "What needs to be done?", "Enter a task..."),
            ("templates/todos.html", ">Add<", ">Create<"),  # button inner text
            ("templates/todos.html", ">Delete<", ">Remove<"),  # button inner text
            ("templates/todos.html", "My Todos", "Task List"),
            ("templates/index.html", "Todo App</h1>", "Task Manager</h1>"),
            ("templates/about.html", "About</h1>", "Info</h1>"),
        ]
        return self._apply_string_replacement(
            app_dir, targets, MutationType.TEXT_CHANGE
        )

    def _mutate_element_removal(self, app_dir: str) -> MutationRecord:
        """Remove an interactive element entirely."""
        removals = [
            (
                "templates/todos.html",
                # Remove the entire delete button form
                re.compile(
                    r'<form method="POST" action="/todos/\{\{ todo\.id \}\}/delete".*?</form>',
                    re.DOTALL,
                ),
                "<!-- delete button removed -->",
                "Removed delete button from todo items",
            ),
            (
                "templates/base.html",
                # Remove the About nav link
                re.compile(
                    r'<a href="/about"[^>]*>About</a>',
                ),
                "<!-- about link removed -->",
                "Removed About link from navbar",
            ),
        ]
        return self._apply_regex_replacement(
            app_dir, removals, MutationType.ELEMENT_REMOVAL
        )

    def _mutate_route_change(self, app_dir: str) -> MutationRecord:
        """Change a URL route in the Python backend."""
        targets = [
            ("app.py", '@app.route("/todos")', '@app.route("/tasks")'),
            ("app.py", '@app.route("/about")', '@app.route("/info")'),
        ]
        return self._apply_string_replacement(
            app_dir, targets, MutationType.ROUTE_CHANGE
        )

    def _mutate_api_schema_change(self, app_dir: str) -> MutationRecord:
        """Change the JSON response shape of an API endpoint."""
        targets = [
            # Change the "text" field name to "title" in the add response
            (
                "app.py",
                '{"id": str(uuid.uuid4()), "text": text, "done": False}',
                '{"id": str(uuid.uuid4()), "title": text, "completed": False}',
            ),
            # Change health response shape
            (
                "app.py",
                '{"status": "ok", "todo_count": len(todos)}',
                '{"healthy": True, "count": len(todos)}',
            ),
        ]
        return self._apply_string_replacement(
            app_dir, targets, MutationType.API_SCHEMA_CHANGE
        )

    def _mutate_validation_removal(self, app_dir: str) -> MutationRecord:
        """Remove a validation constraint."""
        targets = [
            # Remove the required attribute from the input
            (
                "templates/todos.html",
                "      required\n",
                "\n",
            ),
            # Remove server-side validation for empty text on API
            (
                "app.py",
                '    if not text:\n        return jsonify({"error": "text is required"}), 400\n',
                "",
            ),
        ]
        return self._apply_string_replacement(
            app_dir, targets, MutationType.VALIDATION_REMOVAL
        )

    def _mutate_layout_change(self, app_dir: str) -> MutationRecord:
        """Move an element to a different position (swap order)."""
        file_rel = "templates/todos.html"
        filepath = os.path.join(app_dir, file_rel)
        original = Path(filepath).read_text(encoding="utf-8")

        # Swap the Add button to appear before the input
        old = (
            '    <input\n'
            '      type="text"\n'
            '      name="text"\n'
            '      id="new-todo"\n'
            '      data-testid="new-todo-input"\n'
            '      placeholder="What needs to be done?"\n'
            '      autocomplete="off"\n'
            '      required\n'
            '    >\n'
            '    <button type="submit" id="add-btn" data-testid="add-btn" '
            'class="btn btn-primary" style="white-space:nowrap;">\n'
            '      Add\n'
            '    </button>'
        )

        new = (
            '    <button type="submit" id="add-btn" data-testid="add-btn" '
            'class="btn btn-primary" style="white-space:nowrap;">\n'
            '      Add\n'
            '    </button>\n'
            '    <input\n'
            '      type="text"\n'
            '      name="text"\n'
            '      id="new-todo"\n'
            '      data-testid="new-todo-input"\n'
            '      placeholder="What needs to be done?"\n'
            '      autocomplete="off"\n'
            '      required\n'
            '    >'
        )

        if old not in original:
            raise RuntimeError(
                f"Layout mutation target not found in {filepath} (may already be mutated)"
            )

        mutated = original.replace(old, new, 1)
        Path(filepath).write_text(mutated, encoding="utf-8")

        return MutationRecord(
            mutation_type=MutationType.LAYOUT_CHANGE,
            file_path=filepath,
            original_content=original,
            mutated_content=mutated,
            description="Swapped Add button and input field order",
            details={"element": "add-todo-form", "change": "button before input"},
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _apply_string_replacement(
        self,
        app_dir: str,
        targets: list[tuple[str, str, str]],
        mutation_type: MutationType,
    ) -> MutationRecord:
        """Pick a random target from *targets*, do the replacement.

        Each target is ``(relative_path, old_string, new_string)``.
        """
        self._rng.shuffle(targets)

        for rel_path, old, new in targets:
            filepath = os.path.join(app_dir, rel_path)
            if not os.path.exists(filepath):
                continue

            content = Path(filepath).read_text(encoding="utf-8")
            if old not in content:
                continue

            mutated = content.replace(old, new, 1)
            Path(filepath).write_text(mutated, encoding="utf-8")

            return MutationRecord(
                mutation_type=mutation_type,
                file_path=filepath,
                original_content=content,
                mutated_content=mutated,
                description=f"{mutation_type}: '{old[:40]}' -> '{new[:40]}'",
                details={"old": old, "new": new, "file": rel_path},
            )

        raise RuntimeError(
            f"No applicable target found for {mutation_type} in {app_dir}"
        )

    def _apply_regex_replacement(
        self,
        app_dir: str,
        removals: list[tuple[str, re.Pattern, str, str]],
        mutation_type: MutationType,
    ) -> MutationRecord:
        """Pick a random regex-based removal target."""
        self._rng.shuffle(removals)

        for rel_path, pattern, replacement, desc in removals:
            filepath = os.path.join(app_dir, rel_path)
            if not os.path.exists(filepath):
                continue

            content = Path(filepath).read_text(encoding="utf-8")
            if not pattern.search(content):
                continue

            mutated = pattern.sub(replacement, content, count=1)
            Path(filepath).write_text(mutated, encoding="utf-8")

            return MutationRecord(
                mutation_type=mutation_type,
                file_path=filepath,
                original_content=content,
                mutated_content=mutated,
                description=desc,
                details={"pattern": pattern.pattern, "replacement": replacement},
            )

        raise RuntimeError(
            f"No applicable target found for {mutation_type} in {app_dir}"
        )


# ---------------------------------------------------------------------------
# Handler registry
# ---------------------------------------------------------------------------

_MUTATION_HANDLERS: dict[MutationType, Any] = {
    MutationType.SELECTOR_RENAME: MutationEngine._mutate_selector_rename,
    MutationType.TEXT_CHANGE: MutationEngine._mutate_text_change,
    MutationType.ELEMENT_REMOVAL: MutationEngine._mutate_element_removal,
    MutationType.ROUTE_CHANGE: MutationEngine._mutate_route_change,
    MutationType.API_SCHEMA_CHANGE: MutationEngine._mutate_api_schema_change,
    MutationType.VALIDATION_REMOVAL: MutationEngine._mutate_validation_removal,
    MutationType.LAYOUT_CHANGE: MutationEngine._mutate_layout_change,
}
