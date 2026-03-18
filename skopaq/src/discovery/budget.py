"""Budget tracking for discovery passes."""
from __future__ import annotations

from dataclasses import dataclass, field

PASS_ALLOCATION = {
    "breadth_scan": 0.20,
    "deep_exploration": 0.50,
    "workflow_synthesis": 0.15,
    "execution": 0.15,
    "feedback": 0.0,
}


@dataclass
class BudgetTracker:
    total_budget: float = 15.0
    spent: float = 0.0
    _pass_spend: dict[str, float] = field(default_factory=dict)
    _finished_passes: set[str] = field(default_factory=set)

    @property
    def remaining(self) -> float:
        return max(0.0, self.total_budget - self.spent)

    @property
    def is_exhausted(self) -> bool:
        return self.remaining <= 0.0

    def get_pass_budget(self, pass_name: str) -> float:
        base = self.total_budget * PASS_ALLOCATION.get(pass_name, 0.0)
        rollover = 0.0
        for finished in self._finished_passes:
            allocated = self.total_budget * PASS_ALLOCATION.get(finished, 0.0)
            actual = self._pass_spend.get(finished, 0.0)
            rollover += max(0.0, allocated - actual)
        return base + rollover

    def spend(self, amount: float, phase: str = "") -> None:
        self.spent += amount
        if phase:
            self._pass_spend[phase] = self._pass_spend.get(phase, 0.0) + amount

    def finish_pass(self, pass_name: str) -> None:
        self._finished_passes.add(pass_name)
