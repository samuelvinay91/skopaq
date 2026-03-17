"""Integration tests — verify the full pipeline against TodoMVC.

These tests exercise the discover -> plan -> export pipeline using realistic
data structures modelled after the TodoMVC React app.  AI calls are mocked so
the suite runs without an API key and without network access.

Run:
    cd skopaq && python -m pytest tests/integration/test_todomvc.py -v

To run with a real API key (slow, costs money):
    ANTHROPIC_API_KEY=sk-ant-... python -m pytest tests/integration/test_todomvc.py -v -m integration
"""

from __future__ import annotations

import json
import os
from unittest.mock import AsyncMock, patch

import pytest

from src.agents.auto_discovery import AutoDiscoveryAgent
from src.agents.test_planner import TestPlannerAgent
from src.export.engine import ExportEngine
from src.export.models import ExportConfig, SupportedFramework, SupportedLanguage
from src.storage.models import (
    DiscoveredPage,
    DiscoveryResult,
    TestAssertion,
    TestSpec,
    TestStep,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TODOMVC_URL = "https://todomvc.com/examples/react/dist/"

# ---------------------------------------------------------------------------
# Helpers — realistic mock responses shaped like TodoMVC
# ---------------------------------------------------------------------------


def _todomvc_vision_response() -> str:
    """Fake Claude Vision analysis of the TodoMVC React page."""
    return json.dumps({
        "description": "A TodoMVC application built with React for managing a todo list",
        "page_type": "form",
        "key_actions": [
            "Add new todo item",
            "Toggle todo completion",
            "Delete todo item",
            "Filter by all/active/completed",
            "Clear completed",
            "Toggle all",
        ],
        "possible_flows": [
            "Create a todo item",
            "Complete and clear a todo item",
            "Filter between active and completed items",
            "Edit an existing todo item",
        ],
        "element_purposes": {
            "What needs to be done?": "Input field to create a new todo item",
            "All": "Show all todo items",
            "Active": "Show only active (incomplete) items",
            "Completed": "Show only completed items",
            "Clear completed": "Remove completed items from the list",
        },
        "test_priority": "critical",
    })


def _todomvc_flows_response() -> str:
    """Fake flow-analysis response for TodoMVC."""
    return json.dumps({
        "flows": [
            {
                "name": "Add and complete a todo",
                "description": "User adds a todo, marks it complete, then clears completed",
                "category": "navigation",
                "priority": "critical",
                "start_url": "/",
                "steps": [
                    {"page": "/", "action": "type todo text and press Enter"},
                    {"page": "/", "action": "click checkbox to complete"},
                    {"page": "/", "action": "click Clear completed"},
                ],
            },
            {
                "name": "Filter todos",
                "description": "User filters between All, Active, Completed views",
                "category": "navigation",
                "priority": "high",
                "start_url": "/",
                "steps": [
                    {"page": "/", "action": "add multiple todos"},
                    {"page": "/", "action": "complete one todo"},
                    {"page": "/", "action": "click Active filter"},
                    {"page": "/", "action": "click Completed filter"},
                    {"page": "/", "action": "click All filter"},
                ],
            },
        ],
    })


def _todomvc_test_suggestions_response() -> str:
    """Fake test-suggestion response for TodoMVC."""
    return json.dumps({
        "tests": [
            {
                "name": "Add a new todo item",
                "description": "Verify that typing text and pressing Enter creates a todo",
                "priority": "critical",
                "steps": [
                    {"action": "goto", "target": TODOMVC_URL},
                    {
                        "action": "fill",
                        "target": ".new-todo",
                        "value": "Buy groceries",
                    },
                    {"action": "press_key", "target": ".new-todo", "value": "Enter"},
                ],
                "assertions": [
                    {
                        "type": "element_visible",
                        "target": ".todo-list li",
                        "expected": "Buy groceries",
                    },
                    {"type": "text_content", "target": ".todo-count", "expected": "1 item left"},
                ],
            },
            {
                "name": "Complete a todo item",
                "description": "Verify that clicking the checkbox marks a todo as completed",
                "priority": "critical",
                "steps": [
                    {"action": "goto", "target": TODOMVC_URL},
                    {
                        "action": "fill",
                        "target": ".new-todo",
                        "value": "Walk the dog",
                    },
                    {"action": "press_key", "target": ".new-todo", "value": "Enter"},
                    {"action": "click", "target": ".todo-list li .toggle"},
                ],
                "assertions": [
                    {
                        "type": "element_has_class",
                        "target": ".todo-list li",
                        "expected": "completed",
                    },
                    {"type": "text_content", "target": ".todo-count", "expected": "0 items left"},
                ],
            },
            {
                "name": "Delete a todo item",
                "description": "Verify that clicking the destroy button removes a todo",
                "priority": "high",
                "steps": [
                    {"action": "goto", "target": TODOMVC_URL},
                    {
                        "action": "fill",
                        "target": ".new-todo",
                        "value": "Temporary task",
                    },
                    {"action": "press_key", "target": ".new-todo", "value": "Enter"},
                    {"action": "hover", "target": ".todo-list li"},
                    {"action": "click", "target": ".todo-list li .destroy"},
                ],
                "assertions": [
                    {"type": "element_count", "target": ".todo-list li", "expected": "0"},
                ],
            },
        ],
    })


def _todomvc_planner_response() -> str:
    """Fake planner AI response — a JSON array of test specs."""
    return json.dumps([
        {
            "id": "todo-add-item",
            "name": "Add a new todo item",
            "description": "Type text and press Enter to add a todo to the list",
            "priority": "critical",
            "steps": [
                {"action": "goto", "target": TODOMVC_URL},
                {"action": "fill", "target": ".new-todo", "value": "Buy milk"},
                {"action": "press_key", "target": ".new-todo", "value": "Enter"},
            ],
            "assertions": [
                {
                    "type": "element_visible",
                    "target": ".todo-list li label",
                    "expected": "Buy milk",
                },
                {"type": "text_content", "target": ".todo-count", "expected": "1 item left"},
            ],
            "tags": ["critical", "crud", "smoke"],
        },
        {
            "id": "todo-complete-item",
            "name": "Complete a todo item",
            "description": "Click the toggle checkbox to mark a todo as done",
            "priority": "high",
            "steps": [
                {"action": "goto", "target": TODOMVC_URL},
                {"action": "fill", "target": ".new-todo", "value": "Exercise"},
                {"action": "press_key", "target": ".new-todo", "value": "Enter"},
                {"action": "click", "target": ".toggle"},
            ],
            "assertions": [
                {
                    "type": "element_has_class",
                    "target": ".todo-list li",
                    "expected": "completed",
                },
            ],
            "tags": ["high", "crud"],
        },
        {
            "id": "todo-filter-active",
            "name": "Filter active todos",
            "description": "Click the Active filter link to show only incomplete items",
            "priority": "medium",
            "steps": [
                {"action": "goto", "target": TODOMVC_URL},
                {"action": "fill", "target": ".new-todo", "value": "Task A"},
                {"action": "press_key", "target": ".new-todo", "value": "Enter"},
                {"action": "fill", "target": ".new-todo", "value": "Task B"},
                {"action": "press_key", "target": ".new-todo", "value": "Enter"},
                {"action": "click", "target": ".todo-list li:first-child .toggle"},
                {"action": "click", "target": "a[href='#/active']"},
            ],
            "assertions": [
                {"type": "element_count", "target": ".todo-list li", "expected": "1"},
                {
                    "type": "element_visible",
                    "target": ".todo-list li label",
                    "expected": "Task B",
                },
            ],
            "tags": ["medium", "filter"],
        },
    ])


def _make_todomvc_mock_page() -> AsyncMock:
    """Build an AsyncMock Playwright page shaped like TodoMVC."""
    page = AsyncMock()
    page.goto = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.title = AsyncMock(return_value="TodoMVC: React")
    page.screenshot = AsyncMock(return_value=b"fake-todomvc-screenshot")

    elements = [
        {
            "type": "input",
            "inputType": "text",
            "placeholder": "What needs to be done?",
            "name": "new-todo",
            "selector": ".new-todo",
        },
        {"type": "button", "text": "All", "selector": None, "tag": "a"},
        {"type": "button", "text": "Active", "selector": None, "tag": "a"},
        {"type": "button", "text": "Completed", "selector": None, "tag": "a"},
    ]
    links = ["#/", "#/active", "#/completed"]

    page.evaluate = AsyncMock(side_effect=[elements, links])
    return page


def _build_todomvc_discovery() -> DiscoveryResult:
    """Build a realistic DiscoveryResult for TodoMVC without calling any agent."""
    page = DiscoveredPage(
        url=TODOMVC_URL,
        title="TodoMVC: React",
        elements=[
            {
                "type": "input",
                "text": "What needs to be done?",
                "selector": ".new-todo",
                "action": "fill",
                "purpose": "Input field to create a new todo item",
            },
            {
                "type": "button",
                "text": "All",
                "selector": "a[href='#/']",
                "action": "click",
                "purpose": "Show all todo items",
            },
            {
                "type": "button",
                "text": "Active",
                "selector": "a[href='#/active']",
                "action": "click",
                "purpose": "Show only active items",
            },
            {
                "type": "button",
                "text": "Completed",
                "selector": "a[href='#/completed']",
                "action": "click",
                "purpose": "Show only completed items",
            },
        ],
        forms=[],
        links=["#/", "#/active", "#/completed"],
    )

    return DiscoveryResult(
        pages=[page],
        flows=[
            {
                "id": "add-complete-clear",
                "name": "Add and complete a todo",
                "description": "User adds a todo, marks it complete, then clears completed",
                "start_url": "/",
                "steps": [
                    {"page": "/", "action": "type todo text and press Enter"},
                    {"page": "/", "action": "click checkbox to complete"},
                    {"page": "/", "action": "click Clear completed"},
                ],
                "priority": "critical",
                "category": "navigation",
            },
        ],
        test_suggestions=json.loads(_todomvc_test_suggestions_response())["tests"],
        app_url=TODOMVC_URL,
        total_pages_crawled=1,
    )


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def todomvc_discovery() -> DiscoveryResult:
    """Pre-built DiscoveryResult for TodoMVC."""
    return _build_todomvc_discovery()


# ---------------------------------------------------------------------------
# Test: Discovery
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestDiscoverTodoMVC:
    """Verify AutoDiscoveryAgent finds pages, elements, and forms on TodoMVC."""

    @patch("src.core.config.get_settings")
    async def test_discover_todomvc(self, mock_settings):
        """AutoDiscoveryAgent returns a DiscoveryResult with pages and flows for TodoMVC."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        agent = AutoDiscoveryAgent()

        # Mock AI responses: vision + flows use ai.complete
        agent.ai.complete = AsyncMock(
            side_effect=[
                _todomvc_vision_response(),
                _todomvc_flows_response(),
            ]
        )
        # _generate_test_suggestions now uses _plan_and_execute internally.
        # Mock it to return the parsed test suggestions directly.
        test_data = json.loads(_todomvc_test_suggestions_response())["tests"]
        agent._generate_test_suggestions = AsyncMock(return_value=test_data)

        # Mock Playwright
        mock_page = _make_todomvc_mock_page()
        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)

        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            result = await agent.discover(TODOMVC_URL, max_pages=5, max_depth=0)

        # Structural assertions
        assert isinstance(result, DiscoveryResult)
        assert result.app_url == TODOMVC_URL
        assert result.total_pages_crawled >= 1

        # Page content
        assert len(result.pages) >= 1
        main_page = result.pages[0]
        assert main_page.title == "TodoMVC: React"
        assert main_page.url == TODOMVC_URL

        # Should have found interactive elements (input, filter links)
        assert len(main_page.elements) > 0
        element_types = {e["type"] for e in main_page.elements}
        assert "input" in element_types

        # Flows should have been identified
        assert len(result.flows) >= 1
        flow_names = [f["name"] for f in result.flows]
        assert any("todo" in name.lower() for name in flow_names)

        # Test suggestions generated
        assert len(result.test_suggestions) >= 1

    @patch("src.core.config.get_settings")
    async def test_discover_returns_links(self, mock_settings):
        """Discovery extracts links from the TodoMVC page."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        agent = AutoDiscoveryAgent()
        agent.ai.complete = AsyncMock(
            side_effect=[
                _todomvc_vision_response(),
                json.dumps({"flows": []}),
                json.dumps({"tests": []}),
            ]
        )

        mock_page = _make_todomvc_mock_page()
        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)

        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            result = await agent.discover(TODOMVC_URL, max_pages=1, max_depth=0)

        assert len(result.pages[0].links) > 0
        # TodoMVC hash-based routing links
        assert "#/active" in result.pages[0].links
        assert "#/completed" in result.pages[0].links

    @patch("src.core.config.get_settings")
    async def test_discovery_to_dict_round_trips(self, mock_settings):
        """DiscoveryResult.to_dict() produces a dict that is JSON-serializable."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        result = _build_todomvc_discovery()
        d = result.to_dict()

        # Must be JSON-serializable
        serialized = json.dumps(d)
        deserialized = json.loads(serialized)

        assert deserialized["app_url"] == TODOMVC_URL
        assert deserialized["total_pages_crawled"] == 1
        assert len(deserialized["pages"]) == 1
        assert deserialized["pages"][0]["title"] == "TodoMVC: React"


# ---------------------------------------------------------------------------
# Test: Planning
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestPlanFromDiscovery:
    """Verify TestPlannerAgent produces TestSpec objects from discovery results."""

    @patch("src.core.config.get_settings")
    async def test_plan_from_discovery(self, mock_settings, todomvc_discovery):
        """TestPlannerAgent.plan() returns a list of TestSpec from discovery data."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        planner = TestPlannerAgent()

        # Mock the AI to return our pre-built planner response
        planner.ai.complete = AsyncMock(return_value=_todomvc_planner_response())

        specs = await planner.plan(todomvc_discovery.to_dict())

        # Should return TestSpec objects
        assert len(specs) >= 1
        for spec in specs:
            assert isinstance(spec, TestSpec)

        # Each spec should have steps and assertions
        for spec in specs:
            assert spec.name, f"Spec {spec.id} has no name"
            assert len(spec.steps) > 0, f"Spec '{spec.name}' has no steps"
            assert len(spec.assertions) > 0, f"Spec '{spec.name}' has no assertions"

        # Steps should be TestStep instances
        for spec in specs:
            for step in spec.steps:
                assert isinstance(step, TestStep)
                assert step.action, f"Step in '{spec.name}' has no action"
                assert step.target, f"Step in '{spec.name}' has no target"

        # Assertions should be TestAssertion instances
        for spec in specs:
            for assertion in spec.assertions:
                assert isinstance(assertion, TestAssertion)
                assert assertion.type, f"Assertion in '{spec.name}' has no type"

    @patch("src.core.config.get_settings")
    async def test_plan_sorted_by_priority(self, mock_settings, todomvc_discovery):
        """Specs are sorted by priority: critical before high before medium."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        planner = TestPlannerAgent()
        planner.ai.complete = AsyncMock(return_value=_todomvc_planner_response())

        specs = await planner.plan(todomvc_discovery.to_dict())

        # The mock response has: critical, high, medium
        assert len(specs) == 3
        # First spec should be critical (tags[0])
        assert specs[0].tags[0] == "critical"
        # Last spec should be medium
        assert specs[-1].tags[0] == "medium"

    @patch("src.core.config.get_settings")
    async def test_plan_specs_have_tags(self, mock_settings, todomvc_discovery):
        """Each generated spec carries meaningful tags."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        planner = TestPlannerAgent()
        planner.ai.complete = AsyncMock(return_value=_todomvc_planner_response())

        specs = await planner.plan(todomvc_discovery.to_dict())

        for spec in specs:
            assert len(spec.tags) > 0, f"Spec '{spec.name}' has no tags"

    @patch("src.core.config.get_settings")
    async def test_plan_execute_writes_state(self, mock_settings, todomvc_discovery):
        """TestPlannerAgent.execute() populates state['test_specs'] with dicts."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        planner = TestPlannerAgent()
        planner.ai.complete = AsyncMock(return_value=_todomvc_planner_response())

        state = {"discovery": todomvc_discovery.to_dict()}
        updated = await planner.execute(state)

        assert "test_specs" in updated
        assert isinstance(updated["test_specs"], list)
        assert len(updated["test_specs"]) >= 1

        # Each entry should be a serialized dict (not a TestSpec object)
        for spec_dict in updated["test_specs"]:
            assert isinstance(spec_dict, dict)
            assert "name" in spec_dict
            assert "steps" in spec_dict
            assert "assertions" in spec_dict

    @patch("src.core.config.get_settings")
    async def test_plan_without_discovery_sets_error(self, mock_settings):
        """execute() sets an error when discovery data is missing."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        planner = TestPlannerAgent()
        state = await planner.execute({})

        assert "error" in state


# ---------------------------------------------------------------------------
# Test: Export
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestExportSpecs:
    """Verify ExportEngine converts TestSpec objects to framework code."""

    def _make_todomvc_spec(self) -> TestSpec:
        """Build a single TodoMVC test spec for export."""
        return TestSpec(
            id="todo-add-item",
            name="Add a new todo item",
            description="Type text and press Enter to create a new todo",
            steps=[
                TestStep(action="goto", target=TODOMVC_URL),
                TestStep(action="fill", target=".new-todo", value="Buy milk"),
                TestStep(action="press_key", target=".new-todo", value="Enter"),
            ],
            assertions=[
                TestAssertion(
                    type="element_visible",
                    target=".todo-list li label",
                    expected="Buy milk",
                ),
                TestAssertion(
                    type="text_content",
                    target=".todo-count",
                    expected="1 item left",
                ),
            ],
            tags=["critical", "crud", "smoke"],
        )

    def test_export_to_playwright_python(self):
        """Export a TodoMVC spec to Python Playwright code."""
        engine = ExportEngine()
        spec = self._make_todomvc_spec()

        config = ExportConfig(
            language=SupportedLanguage.PYTHON,
            framework=SupportedFramework.PLAYWRIGHT_PYTHON,
        )
        result = engine.export(spec.to_dict(), config)

        assert result.success, f"Export failed: {result.error}"
        assert result.code, "Generated code is empty"
        assert result.language == SupportedLanguage.PYTHON
        assert result.framework == SupportedFramework.PLAYWRIGHT_PYTHON
        assert result.file_extension == ".py"

        # Generated code should reference the test name and actions
        assert "todo" in result.code.lower() or "add" in result.code.lower()
        # Should contain Playwright imports or async patterns
        assert "playwright" in result.code.lower() or "async" in result.code.lower()

    def test_export_to_playwright_typescript(self):
        """Export a TodoMVC spec to TypeScript Playwright code."""
        engine = ExportEngine()
        spec = self._make_todomvc_spec()

        config = ExportConfig(
            language=SupportedLanguage.TYPESCRIPT,
            framework=SupportedFramework.PLAYWRIGHT_TS,
        )
        result = engine.export(spec.to_dict(), config)

        assert result.success, f"Export failed: {result.error}"
        assert result.code, "Generated code is empty"
        assert result.language == SupportedLanguage.TYPESCRIPT
        assert result.file_extension == ".ts"

    def test_export_to_selenium_python(self):
        """Export a TodoMVC spec to Python Selenium code."""
        engine = ExportEngine()
        spec = self._make_todomvc_spec()

        config = ExportConfig(
            language=SupportedLanguage.PYTHON,
            framework=SupportedFramework.SELENIUM_PYTHON,
        )
        result = engine.export(spec.to_dict(), config)

        assert result.success, f"Export failed: {result.error}"
        assert result.code, "Generated code is empty"
        assert "selenium" in result.code.lower()

    def test_export_batch(self):
        """ExportEngine.export_batch() handles multiple specs."""
        engine = ExportEngine()

        spec1 = self._make_todomvc_spec()
        spec2 = TestSpec(
            id="todo-complete",
            name="Complete a todo item",
            description="Click toggle to complete",
            steps=[
                TestStep(action="goto", target=TODOMVC_URL),
                TestStep(action="fill", target=".new-todo", value="Task"),
                TestStep(action="press_key", target=".new-todo", value="Enter"),
                TestStep(action="click", target=".toggle"),
            ],
            assertions=[
                TestAssertion(
                    type="element_has_class",
                    target=".todo-list li",
                    expected="completed",
                ),
            ],
            tags=["high", "crud"],
        )

        config = ExportConfig(
            language=SupportedLanguage.PYTHON,
            framework=SupportedFramework.PLAYWRIGHT_PYTHON,
        )
        results = engine.export_batch(
            [spec1.to_dict(), spec2.to_dict()],
            config,
        )

        assert len(results) == 2
        for r in results:
            assert r.success, f"Export failed: {r.error}"
            assert r.code

    def test_export_result_metadata(self):
        """ExportResult includes metadata about the spec."""
        engine = ExportEngine()
        spec = self._make_todomvc_spec()

        result = engine.export(spec.to_dict())

        assert result.success
        assert result.metadata["test_id"] == "todo-add-item"
        assert result.metadata["test_name"] == "Add a new todo item"
        assert result.metadata["steps_count"] == 3
        assert result.metadata["assertions_count"] == 2

    def test_export_dependencies_listed(self):
        """ExportResult lists framework dependencies."""
        engine = ExportEngine()
        spec = self._make_todomvc_spec()

        config = ExportConfig(
            language=SupportedLanguage.PYTHON,
            framework=SupportedFramework.PLAYWRIGHT_PYTHON,
        )
        result = engine.export(spec.to_dict(), config)

        assert result.success
        assert "playwright" in result.dependencies

    def test_export_invalid_framework_returns_error(self):
        """ExportEngine returns an error for invalid language/framework combo."""
        engine = ExportEngine()
        spec = self._make_todomvc_spec()

        config = ExportConfig.__new__(ExportConfig)
        config.language = SupportedLanguage.PYTHON
        config.framework = SupportedFramework.CYPRESS  # Cypress is JS only
        config.include_comments = True
        config.include_assertions = True
        config.base_url_variable = "base_url"
        config.test_class_name = None
        config.async_style = True
        config.page_object_pattern = False
        config.data_driven = False
        config.custom_imports = []
        config.custom_fixtures = {}

        result = engine.export(spec.to_dict(), config)

        assert not result.success
        assert result.error


# ---------------------------------------------------------------------------
# Test: Full pipeline (discover -> plan -> export)
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestFullPipeline:
    """Verify the three stages chain together correctly."""

    @patch("src.core.config.get_settings")
    async def test_discover_plan_export_pipeline(self, mock_settings):
        """Run discover -> plan -> export and verify each stage feeds the next."""
        mock_settings.return_value.anthropic_api_key = "sk-ant-test"
        mock_settings.return_value.model = "claude-sonnet-4-5"

        # --- Stage 1: Discovery ---
        discovery_agent = AutoDiscoveryAgent()
        discovery_agent.ai.complete = AsyncMock(
            side_effect=[
                _todomvc_vision_response(),
                _todomvc_flows_response(),
            ]
        )
        test_data = json.loads(_todomvc_test_suggestions_response())["tests"]
        discovery_agent._generate_test_suggestions = AsyncMock(return_value=test_data)

        mock_page = _make_todomvc_mock_page()
        mock_context = AsyncMock()
        mock_context.new_page = AsyncMock(return_value=mock_page)

        mock_browser = AsyncMock()
        mock_browser.new_context = AsyncMock(return_value=mock_context)
        mock_browser.close = AsyncMock()

        mock_pw = AsyncMock()
        mock_pw.chromium.launch = AsyncMock(return_value=mock_browser)

        mock_async_pw = AsyncMock()
        mock_async_pw.__aenter__ = AsyncMock(return_value=mock_pw)
        mock_async_pw.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "src.agents.auto_discovery.async_playwright",
            return_value=mock_async_pw,
        ):
            discovery = await discovery_agent.discover(TODOMVC_URL, max_pages=1, max_depth=0)

        assert isinstance(discovery, DiscoveryResult)
        assert discovery.total_pages_crawled >= 1

        # --- Stage 2: Planning ---
        planner = TestPlannerAgent()
        planner.ai.complete = AsyncMock(return_value=_todomvc_planner_response())

        specs = await planner.plan(discovery.to_dict())

        assert len(specs) >= 1
        for spec in specs:
            assert isinstance(spec, TestSpec)
            assert len(spec.steps) > 0

        # --- Stage 3: Export ---
        engine = ExportEngine()
        config = ExportConfig(
            language=SupportedLanguage.PYTHON,
            framework=SupportedFramework.PLAYWRIGHT_PYTHON,
        )

        results = engine.export_batch([s.to_dict() for s in specs], config)

        assert len(results) == len(specs)
        for i, result in enumerate(results):
            assert result.success, (
                f"Export failed for spec '{specs[i].name}': {result.error}"
            )
            assert result.code
            assert result.file_extension == ".py"
