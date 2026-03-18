"""Tests for ExplorationGraph data models."""
import pytest
from src.discovery.models import (
    PageNode, Element, Transition, Action, Workflow,
    LearnedPattern,
)


class TestPageNode:
    def test_create_default(self):
        node = PageNode(url="https://example.com", title="Home")
        assert node.url == "https://example.com"
        assert node.title == "Home"
        assert node.page_type == "unknown"
        assert node.exploration_coverage == 0.0
        assert node.priority == 0.5
        assert node.depth == 0
        assert node.requires_auth is False
        assert node.status == "discovered"
        assert node.elements == []
        assert node.id  # auto-generated

    def test_to_dict_roundtrip(self):
        node = PageNode(
            url="https://example.com/login",
            title="Login",
            page_type="auth",
            priority=0.9,
            requires_auth=False,
            elements=[Element(selector="#email", element_type="input", label="Email")],
        )
        d = node.to_dict()
        assert d["url"] == "https://example.com/login"
        assert d["page_type"] == "auth"
        assert len(d["elements"]) == 1
        restored = PageNode.from_dict(d)
        assert restored.url == node.url
        assert restored.page_type == node.page_type
        assert len(restored.elements) == 1


class TestElement:
    def test_create(self):
        el = Element(selector="button.submit", element_type="button", label="Submit")
        assert el.explored is False
        assert el.state_changing is False

    def test_to_dict(self):
        el = Element(selector="#name", element_type="input", label="Name", explored=True)
        d = el.to_dict()
        assert d["selector"] == "#name"
        assert d["explored"] is True


class TestTransition:
    def test_create_edge(self):
        action = Action(type="click", element_selector="a.nav", element_label="Products")
        edge = Transition(
            source_node_id="node-1",
            target_node_id="node-2",
            action=action,
        )
        assert edge.reliability_score == 0.0
        assert edge.execution_count == 0
        assert edge.last_status == "untested"
        assert edge.is_destructive is False
        assert edge.id  # auto-generated

    def test_to_dict_roundtrip(self):
        action = Action(type="click", element_selector="a.nav", element_label="Products")
        edge = Transition(
            source_node_id="n1", target_node_id="n2", action=action,
        )
        d = edge.to_dict()
        restored = Transition.from_dict(d)
        assert restored.source_node_id == "n1"
        assert restored.action.type == "click"


class TestWorkflow:
    def test_create(self):
        wf = Workflow(name="Login flow", description="User logs in")
        assert wf.steps == []
        assert wf.priority == 0.5
        assert wf.assertions == []


class TestLearnedPattern:
    def test_create(self):
        lp = LearnedPattern(
            trigger="cookie-consent-modal",
            classification="dismissable_overlay",
            action="dismiss",
            confidence=0.8,
            source_run_id="run-1",
        )
        assert lp.confidence == 0.8

    def test_locked_after_three(self):
        lp = LearnedPattern(
            trigger="captcha",
            classification="captcha_barrier",
            action="skip",
            confidence=1.0,
            source_run_id="run-1",
        )
        assert lp.is_locked  # confidence >= 1.0 means 3+ encounters
