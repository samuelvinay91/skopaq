"""Ground truth for the Todo App (``test-apps/todo-app/``).

Derived from manual inspection of ``app.py`` and all templates:
- 4 HTML pages: ``/``, ``/todos``, ``/about``, ``/health``
- 5 JSON API endpoints
- 18 interactive elements across all pages
- 7 user flows
- 6 business rules
"""

from __future__ import annotations

from benchmarks.ground_truth import (
    GroundTruth,
    GroundTruthElement,
    GroundTruthEndpoint,
    GroundTruthFlow,
    GroundTruthPage,
    GroundTruthRule,
)


def get_ground_truth() -> GroundTruth:
    """Return the complete ground truth for the Todo App."""
    return GroundTruth(
        app_name="Todo App",
        pages=_pages(),
        interactive_elements=_elements(),
        user_flows=_flows(),
        api_endpoints=_api_endpoints(),
        business_rules=_business_rules(),
    )


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


def _pages() -> list[GroundTruthPage]:
    return [
        GroundTruthPage(
            path="/",
            title="Todo App",
            page_type="landing",
            description="Landing page with hero card and Get Started CTA",
        ),
        GroundTruthPage(
            path="/todos",
            title="My Todos",
            page_type="list",
            description="Todo list page with add form, item list, toggle, delete",
        ),
        GroundTruthPage(
            path="/about",
            title="About - Todo App",
            page_type="about",
            description="About page describing app features and API docs",
        ),
        GroundTruthPage(
            path="/health",
            title="",
            page_type="health",
            description="JSON health check endpoint",
        ),
    ]


# ---------------------------------------------------------------------------
# Interactive elements
# ---------------------------------------------------------------------------


def _elements() -> list[GroundTruthElement]:
    return [
        # ── Navbar (present on every page via base.html) ──────────────
        GroundTruthElement(
            type="link",
            text="Todo App",
            selector='[data-testid="nav-home"]',
            page="*",
            action="click",
            purpose="Navigate to home page",
        ),
        GroundTruthElement(
            type="link",
            text="Todos",
            selector='[data-testid="nav-todos"]',
            page="*",
            action="click",
            purpose="Navigate to todo list",
        ),
        GroundTruthElement(
            type="link",
            text="About",
            selector='[data-testid="nav-about"]',
            page="*",
            action="click",
            purpose="Navigate to about page",
        ),
        # ── Landing page (/) ─────────────────────────────────────────
        GroundTruthElement(
            type="link",
            text="Get Started",
            selector="#get-started",
            page="/",
            action="click",
            purpose="Navigate to todos page from landing",
        ),
        # ── Todos page (/todos) ──────────────────────────────────────
        GroundTruthElement(
            type="input",
            text="What needs to be done?",
            selector='[data-testid="new-todo-input"]',
            page="/todos",
            action="fill",
            purpose="Enter new todo text",
        ),
        GroundTruthElement(
            type="button",
            text="Add",
            selector='[data-testid="add-btn"]',
            page="/todos",
            action="click",
            purpose="Submit new todo form",
        ),
        GroundTruthElement(
            type="form",
            text="Add todo form",
            selector='[data-testid="add-todo-form"] form',
            page="/todos",
            action="submit",
            purpose="Form wrapping new todo input and add button",
        ),
        GroundTruthElement(
            type="checkbox",
            text="Toggle todo",
            selector='[data-testid="todo-check"]',
            page="/todos",
            action="check",
            purpose="Toggle todo done/undone state",
        ),
        GroundTruthElement(
            type="button",
            text="Delete",
            selector='[data-testid="delete-btn"]',
            page="/todos",
            action="click",
            purpose="Delete a todo item",
        ),
    ]


# ---------------------------------------------------------------------------
# User flows
# ---------------------------------------------------------------------------


def _flows() -> list[GroundTruthFlow]:
    return [
        GroundTruthFlow(
            name="Navigate from landing to todos",
            description="User clicks Get Started on landing page and arrives at /todos",
            category="navigation",
            priority="critical",
            steps=[
                {"page": "/", "action": "click Get Started link"},
                {"page": "/todos", "action": "verify todos page loaded"},
            ],
        ),
        GroundTruthFlow(
            name="Add a new todo",
            description="User types text and clicks Add to create a new todo item",
            category="crud",
            priority="critical",
            steps=[
                {"page": "/todos", "action": "type text into new-todo-input"},
                {"page": "/todos", "action": "click Add button"},
                {"page": "/todos", "action": "verify new item appears in list"},
            ],
        ),
        GroundTruthFlow(
            name="Toggle todo completion",
            description="User clicks checkbox to mark a todo as done or undone",
            category="state_management",
            priority="high",
            steps=[
                {"page": "/todos", "action": "click checkbox on a todo"},
                {"page": "/todos", "action": "verify strikethrough style toggles"},
            ],
        ),
        GroundTruthFlow(
            name="Delete a todo",
            description="User clicks Delete button to remove a todo item",
            category="crud",
            priority="high",
            steps=[
                {"page": "/todos", "action": "click Delete button on a todo"},
                {"page": "/todos", "action": "verify item removed from list"},
            ],
        ),
        GroundTruthFlow(
            name="Navigate via navbar",
            description="User navigates between pages using the top navbar",
            category="navigation",
            priority="medium",
            steps=[
                {"page": "/", "action": "click Todos nav link"},
                {"page": "/todos", "action": "click About nav link"},
                {"page": "/about", "action": "click Todo App brand link"},
                {"page": "/", "action": "verify back on landing"},
            ],
        ),
        GroundTruthFlow(
            name="Empty state display",
            description="Delete all todos to verify empty state message appears",
            category="state_management",
            priority="medium",
            steps=[
                {"page": "/todos", "action": "delete all existing todos"},
                {"page": "/todos", "action": "verify 'No todos yet' message shown"},
            ],
        ),
        GroundTruthFlow(
            name="Todo count updates",
            description="Verify the item count and completed count update correctly",
            category="state_management",
            priority="medium",
            steps=[
                {"page": "/todos", "action": "note current count"},
                {"page": "/todos", "action": "add a new todo"},
                {"page": "/todos", "action": "verify count incremented by 1"},
                {"page": "/todos", "action": "toggle the new todo"},
                {"page": "/todos", "action": "verify completed count incremented"},
            ],
        ),
    ]


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------


def _api_endpoints() -> list[GroundTruthEndpoint]:
    return [
        GroundTruthEndpoint(
            method="GET",
            path="/api/todos",
            description="List all todos as JSON array",
            response_status=200,
            response_schema={"type": "array", "items": {"id": "str", "text": "str", "done": "bool"}},
        ),
        GroundTruthEndpoint(
            method="POST",
            path="/api/todos",
            description="Create a new todo; requires {\"text\": \"...\"}",
            request_body={"text": "Example todo"},
            response_status=201,
            response_schema={"id": "str", "text": "str", "done": "bool"},
        ),
        GroundTruthEndpoint(
            method="DELETE",
            path="/api/todos/:id",
            description="Delete a todo by ID; returns 404 if not found",
            response_status=200,
            response_schema={"deleted": "str"},
        ),
        GroundTruthEndpoint(
            method="PATCH",
            path="/api/todos/:id/toggle",
            description="Toggle a todo's done state; returns 404 if not found",
            response_status=200,
            response_schema={"id": "str", "text": "str", "done": "bool"},
        ),
        GroundTruthEndpoint(
            method="GET",
            path="/health",
            description="Health check returning {\"status\": \"ok\", \"todo_count\": N}",
            response_status=200,
            response_schema={"status": "str", "todo_count": "int"},
        ),
    ]


# ---------------------------------------------------------------------------
# Business rules
# ---------------------------------------------------------------------------


def _business_rules() -> list[GroundTruthRule]:
    return [
        GroundTruthRule(
            name="Todo text required (HTML)",
            description="The new-todo input has the 'required' attribute, preventing empty submissions via the form",
            rule_type="validation",
        ),
        GroundTruthRule(
            name="Todo text required (API)",
            description="POST /api/todos returns 400 when text is missing or empty",
            rule_type="validation",
        ),
        GroundTruthRule(
            name="404 on missing todo (DELETE)",
            description="DELETE /api/todos/:id returns 404 when ID does not exist",
            rule_type="error_handling",
        ),
        GroundTruthRule(
            name="404 on missing todo (PATCH toggle)",
            description="PATCH /api/todos/:id/toggle returns 404 when ID does not exist",
            rule_type="error_handling",
        ),
        GroundTruthRule(
            name="Toggle is idempotent-pair",
            description="Toggling a todo twice returns it to original state",
            rule_type="constraint",
        ),
        GroundTruthRule(
            name="Pre-populated seed data",
            description="App starts with 3 seed todos: Buy groceries, Read a book (done), Write tests",
            rule_type="constraint",
        ),
    ]
