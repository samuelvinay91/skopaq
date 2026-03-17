"""Tests for benchmarks.ground_truth and benchmarks.apps.todo_app."""

from __future__ import annotations

import pytest

from benchmarks.ground_truth import (
    GroundTruth,
    GroundTruthElement,
    GroundTruthEndpoint,
    GroundTruthFlow,
    GroundTruthPage,
    GroundTruthRule,
)
from benchmarks.apps.todo_app import get_ground_truth


# ---------------------------------------------------------------------------
# GroundTruth dataclass tests
# ---------------------------------------------------------------------------


class TestGroundTruthDataclasses:

    def test_element_to_dict(self):
        e = GroundTruthElement(
            type="button",
            text="Click",
            selector="#btn",
            page="/",
            action="click",
            purpose="Submit form",
        )
        d = e.to_dict()
        assert d["type"] == "button"
        assert d["selector"] == "#btn"
        assert d["purpose"] == "Submit form"

    def test_flow_to_dict(self):
        f = GroundTruthFlow(
            name="Login",
            description="User logs in",
            category="auth",
            priority="critical",
            steps=[{"page": "/login", "action": "fill form"}],
        )
        d = f.to_dict()
        assert d["name"] == "Login"
        assert len(d["steps"]) == 1

    def test_page_to_dict(self):
        p = GroundTruthPage(
            path="/about",
            title="About",
            page_type="about",
            description="Info page",
        )
        d = p.to_dict()
        assert d["path"] == "/about"

    def test_endpoint_to_dict(self):
        ep = GroundTruthEndpoint(
            method="POST",
            path="/api/items",
            description="Create item",
            request_body={"name": "test"},
            response_status=201,
        )
        d = ep.to_dict()
        assert d["method"] == "POST"
        assert d["response_status"] == 201

    def test_rule_to_dict(self):
        r = GroundTruthRule(
            name="Required field",
            description="Name is required",
            rule_type="validation",
        )
        d = r.to_dict()
        assert d["rule_type"] == "validation"

    def test_ground_truth_to_dict_roundtrip(self):
        gt = GroundTruth(
            app_name="Test",
            pages=[GroundTruthPage(path="/", title="Home")],
            interactive_elements=[
                GroundTruthElement(type="button", text="OK", selector="#ok", page="/")
            ],
            user_flows=[GroundTruthFlow(name="Flow", description="A flow")],
            api_endpoints=[GroundTruthEndpoint(method="GET", path="/api/items")],
            business_rules=[GroundTruthRule(name="Rule", description="A rule")],
        )
        d = gt.to_dict()
        gt2 = GroundTruth.from_dict(d)

        assert gt2.app_name == "Test"
        assert len(gt2.pages) == 1
        assert gt2.pages[0].path == "/"
        assert len(gt2.interactive_elements) == 1
        assert gt2.interactive_elements[0].selector == "#ok"
        assert len(gt2.user_flows) == 1
        assert len(gt2.api_endpoints) == 1
        assert len(gt2.business_rules) == 1

    def test_elements_on_page(self):
        gt = GroundTruth(
            app_name="Test",
            interactive_elements=[
                GroundTruthElement(type="button", text="A", selector="#a", page="/"),
                GroundTruthElement(type="button", text="B", selector="#b", page="/about"),
                GroundTruthElement(type="link", text="C", selector="#c", page="/"),
            ],
        )
        home_elements = gt.elements_on_page("/")
        assert len(home_elements) == 2
        assert all(e.page == "/" for e in home_elements)

    def test_flows_by_priority(self):
        gt = GroundTruth(
            app_name="Test",
            user_flows=[
                GroundTruthFlow(name="A", description="", priority="critical"),
                GroundTruthFlow(name="B", description="", priority="low"),
                GroundTruthFlow(name="C", description="", priority="critical"),
            ],
        )
        critical = gt.flows_by_priority("critical")
        assert len(critical) == 2

    def test_from_dict_empty(self):
        gt = GroundTruth.from_dict({})
        assert gt.app_name == ""
        assert gt.pages == []


# ---------------------------------------------------------------------------
# Todo app ground truth tests
# ---------------------------------------------------------------------------


class TestTodoAppGroundTruth:

    def test_loads_successfully(self):
        gt = get_ground_truth()
        assert gt.app_name == "Todo App"

    def test_has_four_pages(self):
        gt = get_ground_truth()
        assert len(gt.pages) == 4
        paths = {p.path for p in gt.pages}
        assert paths == {"/", "/todos", "/about", "/health"}

    def test_has_interactive_elements(self):
        gt = get_ground_truth()
        assert len(gt.interactive_elements) >= 9

    def test_has_user_flows(self):
        gt = get_ground_truth()
        assert len(gt.user_flows) >= 7

    def test_has_critical_flows(self):
        gt = get_ground_truth()
        critical = gt.flows_by_priority("critical")
        assert len(critical) >= 2

    def test_has_api_endpoints(self):
        gt = get_ground_truth()
        assert len(gt.api_endpoints) >= 5
        methods = {ep.method for ep in gt.api_endpoints}
        assert methods == {"GET", "POST", "DELETE", "PATCH"}

    def test_has_business_rules(self):
        gt = get_ground_truth()
        assert len(gt.business_rules) >= 6

    def test_todos_page_has_form_elements(self):
        gt = get_ground_truth()
        todos_elements = gt.elements_on_page("/todos")
        types = {e.type for e in todos_elements}
        assert "input" in types
        assert "button" in types

    def test_navbar_elements_on_all_pages(self):
        gt = get_ground_truth()
        nav_elements = [e for e in gt.interactive_elements if e.page == "*"]
        assert len(nav_elements) == 3  # Home, Todos, About

    def test_serialization_roundtrip(self):
        gt = get_ground_truth()
        d = gt.to_dict()
        gt2 = GroundTruth.from_dict(d)
        assert gt2.app_name == gt.app_name
        assert len(gt2.pages) == len(gt.pages)
        assert len(gt2.interactive_elements) == len(gt.interactive_elements)
        assert len(gt2.user_flows) == len(gt.user_flows)
