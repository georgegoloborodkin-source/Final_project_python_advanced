"""Play individual games and simulate matchups with balanced starting turns."""

from collections.abc import Callable, Iterator
from random import Random
from typing import NamedTuple

from solver import matchup_odds
from strategies import Strategy


class MatchResult(NamedTuple):
    strategy_a: str
    strategy_b: str
    starter: int
    games: int
    wins: int
    predicted: float


def play_turn(
    goal: int,
    score: int,
    opponent: int,
    strategy: Strategy,
    roll_die: Callable[[], int],
) -> int:
    """Return the number of points banked this turn."""
    turn_total = 0
    while True:
        roll = roll_die()
        if roll == 1:
            return 0
        turn_total += roll
        if score + turn_total >= goal or strategy.should_hold(score, opponent, turn_total):
            return turn_total


def play_game(
    goal: int,
    strategies: tuple[Strategy, Strategy],
    starter: int,
    roll_die: Callable[[], int],
) -> int:
    """Return the winner's index in the strategy tuple."""
    scores = [0, 0]
    current = starter
    while True:
        opponent = 1 - current
        scores[current] += play_turn(
            goal, scores[current], scores[opponent], strategies[current], roll_die
        )
        if scores[current] >= goal:
            return current
        current = opponent


def run_tournament(
    *matchups: tuple[Strategy, Strategy],
    games_per_starter: int = 50_000,
    seed: int = 2026,
    goal: int = 100,
) -> Iterator[MatchResult]:
    """Yield the first strategy's results for each starting position."""
    if games_per_starter < 1 or goal < 1:
        raise ValueError("games per starter and goal must be positive")
    rng = Random(seed)

    def roll_die() -> int:
        return rng.randint(1, 6)

    for matchup in matchups:
        first, second = matchup
        predicted = matchup_odds(goal, first.should_hold, second.should_hold)
        wins = [0, 0]
        for _ in range(games_per_starter):
            for starter in (0, 1):
                if play_game(goal, matchup, starter, roll_die) == 0:
                    wins[starter] += 1
        for starter, count in enumerate(wins):
            yield MatchResult(
                first.name, second.name, starter, games_per_starter, count, predicted[starter]
            )
