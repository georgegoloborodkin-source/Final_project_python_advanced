"""Strategies share the same interface so the simulator can swap players."""

from abc import ABC, abstractmethod

from solver import ComputedPolicy, solve_best_response, solve_optimal


class Strategy(ABC):
    name: str

    @abstractmethod
    def should_hold(self, score: int, opponent: int, turn_total: int) -> bool:
        """Choose whether to bank a positive turn total."""


class FixedThreshold(Strategy):
    def __init__(self, threshold: int = 20) -> None:
        if threshold < 1:
            raise ValueError("the threshold must be positive")
        self.threshold = threshold
        self.name = f"Hold at {threshold}"

    def should_hold(self, score: int, opponent: int, turn_total: int) -> bool:
        return turn_total >= self.threshold


class ScoreAware(Strategy):
    name = "Score-aware"

    def should_hold(self, score: int, opponent: int, turn_total: int) -> bool:
        if opponent >= 80:
            return turn_total >= 30
        if score - opponent >= 20:
            return turn_total >= 15
        return turn_total >= 20


class ComputedStrategy(Strategy):
    def __init__(self, name: str, policy: ComputedPolicy) -> None:
        self.name = name
        self.policy = policy

    def should_hold(self, score: int, opponent: int, turn_total: int) -> bool:
        return self.policy.should_hold(score, opponent, turn_total)


DEFAULT_MATCHUPS = (
    ("score-aware", "hold-20"),
    ("minimax", "hold-20"),
    ("minimax", "score-aware"),
    ("best-response", "hold-20"),
    ("best-response", "minimax"),
)
STRATEGY_NAMES = ("hold-20", "score-aware", "minimax", "best-response")


def build_strategies(goal: int, names: set[str]) -> dict[str, Strategy]:
    """Build the computed policies needed for the requested matchups."""
    hold_at_20 = FixedThreshold()
    strategies: dict[str, Strategy] = {"hold-20": hold_at_20, "score-aware": ScoreAware()}
    if "minimax" in names:
        strategies["minimax"] = ComputedStrategy("Minimax", solve_optimal(goal))
    if "best-response" in names:
        policy = solve_best_response(goal, hold_at_20.should_hold)
        strategies["best-response"] = ComputedStrategy("Best response to 20", policy)
    return strategies
