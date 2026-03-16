"""Tests for PatternStore — in-memory healing pattern cache."""
from __future__ import annotations

import pytest

from src.healing.pattern_store import PatternStore


class TestPatternStore:

    def test_add_and_find_pattern(self):
        """Add a pattern, then find it by type + substring match."""
        store = PatternStore()
        store.add_pattern("selector_changed", "#login-btn not found", "update to #sign-in-btn")

        matches = store.find_patterns("selector_changed", "Element #login-btn not found on page")
        assert len(matches) == 1
        assert matches[0]["fix"] == "update to #sign-in-btn"

    def test_find_no_match(self):
        """Wrong failure type returns no matches even if error pattern overlaps."""
        store = PatternStore()
        store.add_pattern("selector_changed", "#login-btn not found", "fix selector")

        # Same error pattern but wrong type
        matches = store.find_patterns("timing_issue", "#login-btn not found")
        assert matches == []

    def test_limit_results(self):
        """find_patterns respects the limit parameter."""
        store = PatternStore()
        for i in range(10):
            store.add_pattern("selector_changed", "element not found", f"fix-{i}")

        matches = store.find_patterns("selector_changed", "element not found", limit=3)
        assert len(matches) == 3

    def test_find_reverse_substring(self):
        """error_msg is a substring of error_pattern (reverse direction)."""
        store = PatternStore()
        store.add_pattern(
            "timing_issue",
            "Timeout waiting for #dashboard-widget to become visible after 5000ms",
            "increase timeout to 10000ms",
        )

        # Short error is substring of the stored pattern
        matches = store.find_patterns("timing_issue", "Timeout waiting for #dashboard-widget")
        assert len(matches) == 1

    def test_empty_store_returns_empty(self):
        """An empty store returns no matches."""
        store = PatternStore()
        matches = store.find_patterns("selector_changed", "something broke")
        assert matches == []

    def test_multiple_types(self):
        """Patterns of different types are correctly isolated."""
        store = PatternStore()
        store.add_pattern("selector_changed", "btn not found", "fix-sel")
        store.add_pattern("timing_issue", "timeout expired", "fix-time")

        sel_matches = store.find_patterns("selector_changed", "btn not found")
        time_matches = store.find_patterns("timing_issue", "timeout expired")

        assert len(sel_matches) == 1
        assert sel_matches[0]["fix"] == "fix-sel"
        assert len(time_matches) == 1
        assert time_matches[0]["fix"] == "fix-time"
