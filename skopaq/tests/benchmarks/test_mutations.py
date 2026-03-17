"""Tests for benchmarks.mutations — mutation apply, revert, and batch operations."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from benchmarks.mutations import MutationEngine, MutationRecord, MutationType


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

# Minimal todo app structure for mutation testing
_APP_PY = '''\
"""Simple TODO app."""
import uuid
from flask import Flask, render_template, request, redirect, url_for, jsonify

app = Flask(__name__)

todos = []

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/todos")
def todo_list():
    return render_template("todos.html", todos=todos)

@app.route("/todos/add", methods=["POST"])
def add_todo():
    text = request.form.get("text", "").strip()
    if text:
        todos.append({"id": str(uuid.uuid4()), "text": text, "done": False})
    return redirect(url_for("todo_list"))

@app.route("/about")
def about():
    return render_template("about.html")

@app.route("/api/todos", methods=["GET"])
def api_get_todos():
    return jsonify(todos)

@app.route("/api/todos", methods=["POST"])
def api_add_todo():
    data = request.get_json(silent=True) or {}
    text = data.get("text", "").strip()
    if not text:
        return jsonify({"error": "text is required"}), 400
    todo = {"id": str(uuid.uuid4()), "text": text, "done": False}
    todos.append(todo)
    return jsonify(todo), 201

@app.route("/health")
def health():
    return jsonify({"status": "ok", "todo_count": len(todos)})
'''

_INDEX_HTML = '''\
{% extends "base.html" %}
{% block title %}Todo App{% endblock %}
{% block content %}
<div class="card" data-testid="landing-card">
  <h1 data-testid="landing-title">Todo App</h1>
  <p>A simple todo list application.</p>
  <a href="/todos" class="btn" id="get-started" data-testid="get-started-link">
    Get Started
  </a>
</div>
{% endblock %}
'''

_TODOS_HTML = '''\
{% extends "base.html" %}
{% block title %}My Todos{% endblock %}
{% block content %}
<h1 data-testid="todos-heading">My Todos</h1>
<div class="card" data-testid="add-todo-form">
  <form method="POST" action="/todos/add" style="display:flex; gap:0.5rem;">
    <input
      type="text"
      name="text"
      id="new-todo"
      data-testid="new-todo-input"
      placeholder="What needs to be done?"
      autocomplete="off"
      required
    >
    <button type="submit" id="add-btn" data-testid="add-btn" class="btn btn-primary" style="white-space:nowrap;">
      Add
    </button>
  </form>
</div>
<ul id="todo-list" data-testid="todo-list">
  {% for todo in todos %}
  <li class="card" data-testid="todo-item" data-todo-id="{{ todo.id }}">
    <form method="POST" action="/todos/{{ todo.id }}/toggle">
      <input type="checkbox" class="todo-check" data-testid="todo-check"
        {{ "checked" if todo.done else "" }}
        onchange="this.form.submit()">
    </form>
    <span class="todo-text" data-testid="todo-text">{{ todo.text }}</span>
    <form method="POST" action="/todos/{{ todo.id }}/delete">
      <button type="submit" class="delete-btn btn btn-danger btn-sm" data-testid="delete-btn">
        Delete
      </button>
    </form>
  </li>
  {% endfor %}
</ul>
{% endblock %}
'''

_BASE_HTML = '''\
<!DOCTYPE html>
<html lang="en">
<head>
  <title>{% block title %}Todo App{% endblock %}</title>
</head>
<body>
  <nav data-testid="navbar">
    <a href="/" class="brand" data-testid="nav-home">Todo App</a>
    <a href="/todos" data-testid="nav-todos">Todos</a>
    <a href="/about" data-testid="nav-about">About</a>
  </nav>
  <div class="container">
    {% block content %}{% endblock %}
  </div>
</body>
</html>
'''

_ABOUT_HTML = '''\
{% extends "base.html" %}
{% block title %}About{% endblock %}
{% block content %}
<div class="card" data-testid="about-card">
  <h1 data-testid="about-title">About</h1>
  <p>This is a todo app.</p>
</div>
{% endblock %}
'''


@pytest.fixture()
def app_dir():
    """Create a temporary copy of the minimal todo app and clean up after."""
    tmpdir = tempfile.mkdtemp(prefix="skopaq_test_app_")
    templates = os.path.join(tmpdir, "templates")
    os.makedirs(templates)

    Path(os.path.join(tmpdir, "app.py")).write_text(_APP_PY, encoding="utf-8")
    Path(os.path.join(templates, "index.html")).write_text(_INDEX_HTML, encoding="utf-8")
    Path(os.path.join(templates, "todos.html")).write_text(_TODOS_HTML, encoding="utf-8")
    Path(os.path.join(templates, "base.html")).write_text(_BASE_HTML, encoding="utf-8")
    Path(os.path.join(templates, "about.html")).write_text(_ABOUT_HTML, encoding="utf-8")

    yield tmpdir

    shutil.rmtree(tmpdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestMutationRecord:

    def test_to_dict(self):
        rec = MutationRecord(
            mutation_type=MutationType.SELECTOR_RENAME,
            file_path="/tmp/test.html",
            original_content="old",
            mutated_content="new",
            description="renamed selector",
            details={"old": "#a", "new": "#b"},
        )
        d = rec.to_dict()
        assert d["mutation_type"] == "selector_rename"
        assert d["description"] == "renamed selector"
        assert "original_content" not in d  # not serialised
        assert "mutated_content" not in d


class TestMutationEngine:

    def test_selector_rename(self, app_dir):
        engine = MutationEngine(seed=0)
        rec = engine.apply_mutation(app_dir, "selector_rename")

        assert rec.mutation_type == MutationType.SELECTOR_RENAME
        assert rec.original_content != rec.mutated_content
        assert os.path.exists(rec.file_path)

        # File should actually be changed on disk
        current = Path(rec.file_path).read_text(encoding="utf-8")
        assert current == rec.mutated_content

    def test_revert_mutation(self, app_dir):
        engine = MutationEngine(seed=1)
        rec = engine.apply_mutation(app_dir, "selector_rename")

        # Verify mutation applied
        current = Path(rec.file_path).read_text(encoding="utf-8")
        assert current != rec.original_content

        # Revert
        engine.revert_mutation(rec)
        reverted = Path(rec.file_path).read_text(encoding="utf-8")
        assert reverted == rec.original_content

    def test_text_change(self, app_dir):
        engine = MutationEngine(seed=2)
        rec = engine.apply_mutation(app_dir, "text_change")

        assert rec.mutation_type == MutationType.TEXT_CHANGE
        assert rec.original_content != rec.mutated_content

        engine.revert_mutation(rec)

    def test_route_change(self, app_dir):
        engine = MutationEngine(seed=3)
        rec = engine.apply_mutation(app_dir, "route_change")

        assert rec.mutation_type == MutationType.ROUTE_CHANGE
        mutated = Path(rec.file_path).read_text(encoding="utf-8")
        # The route should have been changed
        assert ("/tasks" in mutated) or ("/info" in mutated)

        engine.revert_mutation(rec)

    def test_validation_removal(self, app_dir):
        engine = MutationEngine(seed=4)
        rec = engine.apply_mutation(app_dir, "validation_removal")

        assert rec.mutation_type == MutationType.VALIDATION_REMOVAL
        engine.revert_mutation(rec)

    def test_element_removal(self, app_dir):
        engine = MutationEngine(seed=5)
        rec = engine.apply_mutation(app_dir, "element_removal")

        assert rec.mutation_type == MutationType.ELEMENT_REMOVAL
        mutated = Path(rec.file_path).read_text(encoding="utf-8")
        assert "removed" in mutated.lower()

        engine.revert_mutation(rec)

    def test_api_schema_change(self, app_dir):
        engine = MutationEngine(seed=6)
        rec = engine.apply_mutation(app_dir, "api_schema_change")

        assert rec.mutation_type == MutationType.API_SCHEMA_CHANGE
        engine.revert_mutation(rec)

    def test_layout_change(self, app_dir):
        engine = MutationEngine(seed=7)
        rec = engine.apply_mutation(app_dir, "layout_change")

        assert rec.mutation_type == MutationType.LAYOUT_CHANGE
        mutated = Path(rec.file_path).read_text(encoding="utf-8")
        # Button should now appear before input
        btn_pos = mutated.find('id="add-btn"')
        input_pos = mutated.find('id="new-todo"')
        assert btn_pos < input_pos

        engine.revert_mutation(rec)

    def test_unknown_mutation_type_raises(self, app_dir):
        engine = MutationEngine()
        with pytest.raises(ValueError):
            engine.apply_mutation(app_dir, "nonexistent_type")

    def test_batch_apply_and_revert(self, app_dir):
        # Snapshot all files before mutations
        originals: dict[str, str] = {}
        for root, _dirs, files in os.walk(app_dir):
            for fn in files:
                fp = os.path.join(root, fn)
                originals[fp] = Path(fp).read_text(encoding="utf-8")

        engine = MutationEngine(seed=42)
        records = engine.apply_batch(app_dir, count=3)

        # Should have applied some mutations (may be fewer than 3 if some
        # fail due to already-mutated content)
        assert len(records) >= 1

        # All records have valid content
        for rec in records:
            assert rec.original_content
            assert rec.mutated_content

        # Revert all
        engine.revert_all(records)

        # Verify all files restored to pre-mutation state
        for fp, orig in originals.items():
            content = Path(fp).read_text(encoding="utf-8")
            assert content == orig, f"File not restored: {fp}"

    def test_deterministic_with_seed(self, app_dir):
        """Same seed produces the same first mutation."""
        engine1 = MutationEngine(seed=100)
        rec1 = engine1.apply_mutation(app_dir, "text_change")
        engine1.revert_mutation(rec1)

        engine2 = MutationEngine(seed=100)
        rec2 = engine2.apply_mutation(app_dir, "text_change")
        engine2.revert_mutation(rec2)

        assert rec1.description == rec2.description
        assert rec1.details == rec2.details

    def test_batch_with_type_filter(self, app_dir):
        engine = MutationEngine(seed=42)
        records = engine.apply_batch(
            app_dir, count=5, types=["text_change"]
        )

        for rec in records:
            assert rec.mutation_type == MutationType.TEXT_CHANGE

        engine.revert_all(records)

    def test_mutation_on_missing_dir_raises(self):
        engine = MutationEngine()
        with pytest.raises((FileNotFoundError, RuntimeError)):
            engine.apply_mutation("/nonexistent/dir", "selector_rename")


class TestMutationType:

    def test_all_types_listed(self):
        assert len(MutationType) == 7

    def test_mutation_types_match_engine(self):
        engine = MutationEngine()
        for mt in MutationType:
            assert mt.value in engine.MUTATION_TYPES
