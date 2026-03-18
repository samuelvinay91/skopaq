"""Tests for budget tracking."""
import pytest
from src.discovery.budget import BudgetTracker


class TestBudgetTracker:
    def test_default_budget(self):
        bt = BudgetTracker()
        assert bt.total_budget == 15.0
        assert bt.remaining == 15.0

    def test_custom_budget(self):
        bt = BudgetTracker(total_budget=25.0)
        assert bt.total_budget == 25.0

    def test_pass_allocation(self):
        bt = BudgetTracker(total_budget=20.0)
        assert bt.get_pass_budget("breadth_scan") == pytest.approx(4.0)
        assert bt.get_pass_budget("deep_exploration") == pytest.approx(10.0)
        assert bt.get_pass_budget("workflow_synthesis") == pytest.approx(3.0)
        assert bt.get_pass_budget("execution") == pytest.approx(3.0)

    def test_spend_and_remaining(self):
        bt = BudgetTracker(total_budget=10.0)
        bt.spend(2.5, phase="breadth_scan")
        assert bt.remaining == pytest.approx(7.5)
        assert bt.spent == pytest.approx(2.5)

    def test_is_exhausted(self):
        bt = BudgetTracker(total_budget=1.0)
        assert bt.is_exhausted is False
        bt.spend(1.0, phase="breadth_scan")
        assert bt.is_exhausted is True

    def test_underspend_rolls_forward(self):
        bt = BudgetTracker(total_budget=10.0)
        bt.spend(1.0, phase="breadth_scan")
        bt.finish_pass("breadth_scan")
        assert bt.get_pass_budget("deep_exploration") == pytest.approx(6.0)
