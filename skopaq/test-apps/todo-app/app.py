"""Simple TODO app for testing Skopaq E2E testing capabilities."""

import uuid
from flask import Flask, render_template, request, redirect, url_for, jsonify

app = Flask(__name__)

# In-memory todo storage
todos: list[dict] = [
    {"id": str(uuid.uuid4()), "text": "Buy groceries", "done": False},
    {"id": str(uuid.uuid4()), "text": "Read a book", "done": True},
    {"id": str(uuid.uuid4()), "text": "Write tests", "done": False},
]


# ── HTML Routes ──────────────────────────────────────────────────────


@app.route("/")
def index():
    """Landing page."""
    return render_template("index.html")


@app.route("/todos")
def todo_list():
    """Todo list page."""
    return render_template("todos.html", todos=todos)


@app.route("/todos/add", methods=["POST"])
def add_todo():
    """Add a new todo via form submission."""
    text = request.form.get("text", "").strip()
    if text:
        todos.append({"id": str(uuid.uuid4()), "text": text, "done": False})
    return redirect(url_for("todo_list"))


@app.route("/todos/<todo_id>/toggle", methods=["POST"])
def toggle_todo(todo_id: str):
    """Toggle a todo's done state."""
    for todo in todos:
        if todo["id"] == todo_id:
            todo["done"] = not todo["done"]
            break
    return redirect(url_for("todo_list"))


@app.route("/todos/<todo_id>/delete", methods=["POST"])
def delete_todo(todo_id: str):
    """Delete a todo."""
    global todos
    todos = [t for t in todos if t["id"] != todo_id]
    return redirect(url_for("todo_list"))


@app.route("/about")
def about():
    """About page."""
    return render_template("about.html")


# ── JSON API ─────────────────────────────────────────────────────────


@app.route("/api/todos", methods=["GET"])
def api_get_todos():
    """Return all todos as JSON."""
    return jsonify(todos)


@app.route("/api/todos", methods=["POST"])
def api_add_todo():
    """Add a todo via JSON API. Expects {"text": "..."}."""
    data = request.get_json(silent=True) or {}
    text = data.get("text", "").strip()
    if not text:
        return jsonify({"error": "text is required"}), 400
    todo = {"id": str(uuid.uuid4()), "text": text, "done": False}
    todos.append(todo)
    return jsonify(todo), 201


@app.route("/api/todos/<todo_id>", methods=["DELETE"])
def api_delete_todo(todo_id: str):
    """Delete a todo via JSON API."""
    global todos
    before = len(todos)
    todos = [t for t in todos if t["id"] != todo_id]
    if len(todos) == before:
        return jsonify({"error": "not found"}), 404
    return jsonify({"deleted": todo_id}), 200


@app.route("/api/todos/<todo_id>/toggle", methods=["PATCH"])
def api_toggle_todo(todo_id: str):
    """Toggle a todo's done state via JSON API."""
    for todo in todos:
        if todo["id"] == todo_id:
            todo["done"] = not todo["done"]
            return jsonify(todo), 200
    return jsonify({"error": "not found"}), 404


# ── Health ───────────────────────────────────────────────────────────


@app.route("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "ok", "todo_count": len(todos)})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5050, debug=True)
