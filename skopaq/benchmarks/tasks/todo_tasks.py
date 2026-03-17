"""WebArena-compatible task definitions for the Todo App benchmark."""
from __future__ import annotations

from benchmarks.evaluation import WebArenaTask


def get_todo_tasks(base_url: str = "http://localhost:5050") -> list[WebArenaTask]:
    """Return WebArena-style tasks for the Todo App.

    Tasks span five categories: navigation, form_interaction, data_validation,
    state_management, and api_testing. Difficulties: easy, medium, hard.
    """
    return [
        # --- Navigation (easy) ---
        WebArenaTask(
            task_id="nav_1",
            intent="Navigate to the home page and verify the landing card is visible",
            category="navigation",
            difficulty="easy",
            success_criteria=[
                "Page loads successfully",
                "Landing card with 'Todo App' title is visible",
                "Get Started link is present",
            ],
            reference_url=base_url,
            tags=["smoke", "landing"],
        ),
        WebArenaTask(
            task_id="nav_2",
            intent="Navigate from the home page to the Todos page using the Get Started link",
            category="navigation",
            difficulty="easy",
            success_criteria=[
                "Click the Get Started link",
                "Todos page loads with heading 'My Todos'",
                "Add todo form is visible",
            ],
            reference_url=f"{base_url}/",
            tags=["navigation", "flow"],
        ),
        WebArenaTask(
            task_id="nav_3",
            intent="Navigate to the About page using the navbar",
            category="navigation",
            difficulty="easy",
            success_criteria=[
                "Click the About link in navbar",
                "About page loads with 'About' heading",
            ],
            reference_url=f"{base_url}/",
            tags=["navigation", "navbar"],
        ),
        WebArenaTask(
            task_id="nav_4",
            intent="Navigate through all pages using the navbar links",
            category="navigation",
            difficulty="medium",
            success_criteria=[
                "Visit Home page",
                "Visit Todos page via navbar",
                "Visit About page via navbar",
                "Return to Home via navbar brand link",
            ],
            reference_url=f"{base_url}/",
            tags=["navigation", "comprehensive"],
        ),

        # --- Form Interaction (easy-medium) ---
        WebArenaTask(
            task_id="form_1",
            intent="Add a new todo item with text 'Buy groceries'",
            category="form_interaction",
            difficulty="easy",
            success_criteria=[
                "Navigate to Todos page",
                "Type 'Buy groceries' in the input field",
                "Click the Add button",
                "New todo appears in the list",
            ],
            reference_url=f"{base_url}/todos",
            tags=["form", "crud"],
        ),
        WebArenaTask(
            task_id="form_2",
            intent="Add three todo items: 'Task A', 'Task B', 'Task C'",
            category="form_interaction",
            difficulty="medium",
            success_criteria=[
                "Add 'Task A' and verify it appears",
                "Add 'Task B' and verify it appears",
                "Add 'Task C' and verify it appears",
                "All three items visible in the todo list",
            ],
            reference_url=f"{base_url}/todos",
            tags=["form", "crud", "multiple"],
        ),
        WebArenaTask(
            task_id="form_3",
            intent="Try to add an empty todo (submit the form with no text)",
            category="form_interaction",
            difficulty="easy",
            success_criteria=[
                "Navigate to Todos page",
                "Click Add without entering text",
                "No empty todo is added to the list",
            ],
            reference_url=f"{base_url}/todos",
            tags=["form", "validation"],
        ),

        # --- Data Validation (medium) ---
        WebArenaTask(
            task_id="data_1",
            intent="Verify the health endpoint returns correct todo count",
            category="data_validation",
            difficulty="medium",
            success_criteria=[
                "Check /health endpoint",
                "Response contains 'status': 'ok'",
                "todo_count matches actual number of todos",
            ],
            reference_url=f"{base_url}/health",
            tags=["api", "health"],
        ),
        WebArenaTask(
            task_id="data_2",
            intent="Add a todo via the UI and verify it appears in the API response",
            category="data_validation",
            difficulty="medium",
            success_criteria=[
                "Add 'API Test Item' via the form",
                "Call GET /api/todos",
                "New item appears in API response with correct text",
            ],
            reference_url=f"{base_url}/todos",
            tags=["api", "ui-api-sync"],
        ),
        WebArenaTask(
            task_id="data_3",
            intent="Add a todo via the API and verify it appears in the UI",
            category="data_validation",
            difficulty="medium",
            success_criteria=[
                "POST to /api/todos with text 'API Created'",
                "Response returns 201 with the new todo",
                "Navigate to /todos and verify 'API Created' is visible",
            ],
            reference_url=f"{base_url}/api/todos",
            tags=["api", "ui-api-sync"],
        ),

        # --- State Management (medium-hard) ---
        WebArenaTask(
            task_id="state_1",
            intent="Add a todo, then delete it and verify it's gone",
            category="state_management",
            difficulty="medium",
            success_criteria=[
                "Add 'Temporary Item'",
                "Verify it appears in the list",
                "Click the Delete button for that item",
                "Verify it no longer appears in the list",
            ],
            reference_url=f"{base_url}/todos",
            tags=["crud", "delete"],
        ),
        WebArenaTask(
            task_id="state_2",
            intent="Add a todo, toggle it as done, and verify the checkbox state",
            category="state_management",
            difficulty="medium",
            success_criteria=[
                "Add 'Toggle Test'",
                "Click the checkbox to mark as done",
                "Verify checkbox is checked",
            ],
            reference_url=f"{base_url}/todos",
            tags=["crud", "toggle"],
        ),
        WebArenaTask(
            task_id="state_3",
            intent="Verify the todo list is empty when no todos exist",
            category="state_management",
            difficulty="easy",
            success_criteria=[
                "Navigate to /todos on a fresh app",
                "Todo list container is present but empty",
                "No todo items displayed",
            ],
            reference_url=f"{base_url}/todos",
            tags=["empty-state"],
        ),
        WebArenaTask(
            task_id="state_4",
            intent="Add multiple todos, delete all of them one by one, verify empty state",
            category="state_management",
            difficulty="hard",
            success_criteria=[
                "Add 'Item 1', 'Item 2', 'Item 3'",
                "Delete 'Item 1' and verify it disappears",
                "Delete 'Item 2' and verify it disappears",
                "Delete 'Item 3' and verify it disappears",
                "Verify the todo list is empty",
            ],
            reference_url=f"{base_url}/todos",
            tags=["crud", "delete", "comprehensive"],
        ),

        # --- API Testing (medium-hard) ---
        WebArenaTask(
            task_id="api_1",
            intent="Create a todo via POST /api/todos and verify the response",
            category="api_testing",
            difficulty="medium",
            success_criteria=[
                "POST with JSON body {\"text\": \"API Todo\"}",
                "Response status is 201",
                "Response body has 'id', 'text', 'done' fields",
                "'done' is false",
            ],
            reference_url=f"{base_url}/api/todos",
            tags=["api", "crud"],
        ),
        WebArenaTask(
            task_id="api_2",
            intent="Try to create a todo with empty text via the API",
            category="api_testing",
            difficulty="medium",
            success_criteria=[
                "POST with JSON body {\"text\": \"\"}",
                "Response status is 400",
                "Response contains error message about text being required",
            ],
            reference_url=f"{base_url}/api/todos",
            tags=["api", "validation"],
        ),
        WebArenaTask(
            task_id="api_3",
            intent="Retrieve all todos via GET /api/todos and verify the list format",
            category="api_testing",
            difficulty="easy",
            success_criteria=[
                "GET /api/todos returns 200",
                "Response is a JSON array",
                "Each item has 'id', 'text', 'done' fields",
            ],
            reference_url=f"{base_url}/api/todos",
            tags=["api", "read"],
        ),
        WebArenaTask(
            task_id="api_4",
            intent="Delete a todo via the API and verify it is removed",
            category="api_testing",
            difficulty="hard",
            success_criteria=[
                "POST to create a new todo, capture its id",
                "DELETE /api/todos/{id}",
                "Response status is 200 or 204",
                "GET /api/todos no longer includes the deleted item",
            ],
            reference_url=f"{base_url}/api/todos",
            tags=["api", "crud", "delete"],
        ),
    ]
