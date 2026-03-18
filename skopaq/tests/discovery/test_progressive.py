"""Tests for progressive interaction."""
import pytest
from src.discovery.progressive import ProgressiveInteraction


class TestProgressiveInteraction:
    def test_autonomous_returns_default(self):
        pi = ProgressiveInteraction(mode="autonomous")
        result = pi.prompt_sync("Question?", options=["a", "b"], default="b")
        assert result == "b"

    def test_interactive_without_callback_returns_default(self):
        pi = ProgressiveInteraction(mode="interactive")
        result = pi.prompt_sync("Question?", options=["a", "b"], default="a")
        assert result == "a"

    def test_interactive_with_callback(self):
        responses = iter(["b"])
        pi = ProgressiveInteraction(mode="interactive", callback=lambda q, o, d: next(responses))
        result = pi.prompt_sync("Question?", options=["a", "b"], default="a")
        assert result == "b"
