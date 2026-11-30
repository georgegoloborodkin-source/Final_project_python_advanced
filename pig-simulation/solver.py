"""Compute policies and matchup win probabilities for Pig."""

from collections.abc import Callable
from dataclasses import dataclass

Strategy = Callable[[int, int, int], bool]
SCORING_FACES = range(2, 7)


@dataclass
class ComputedPolicy:
    starts: list[list[float]]
    holds: list[list[bytearray]]

    def should_hold(self, score: int, opponent: int, turn_total: int) -> bool:
        decisions = self.holds[score][opponent]
        return turn_total >= len(decisions) or bool(decisions[turn_total])


def roll_value(values: list[float], total: int, bust_value: float) -> float:
    scoring_values = values[total + 2 : total + 7]
    return (bust_value + sum(scoring_values)) / 6


def optimal_turn(
    score: int,
    opponent_starts: list[float],
    bust_value: float,
    decisions: bytearray | None = None,
) -> float:
    """Compute the chance to win from a fresh turn given the value of a bust."""
    needed = len(opponent_starts) - score
    values = [1.0] * (needed + 6)
    for total in range(needed - 1, 0, -1):
        holding = 1 - opponent_starts[score + total]
        rolling = roll_value(values, total, bust_value)
        if holding >= rolling:
            values[total] = holding
            if decisions is not None:
                decisions[total] = 1
        else:
            values[total] = rolling
    return roll_value(values, 0, bust_value)


def solve_start(
    score: int,
    opponent_starts: list[float],
    opponent_win: Callable[[float], float],
) -> float:
    """Find the fresh-turn win probability that agrees with both turns."""
    low, high = 0.0, 1.0
    for _ in range(40):
        trial = (low + high) / 2
        estimate = optimal_turn(score, opponent_starts, 1 - opponent_win(trial))
        if estimate > trial:
            low = trial
        else:
            high = trial
    return (low + high) / 2


def solve_optimal(goal: int) -> ComputedPolicy:
    """Solve optimal self-play and store a decision for each live state."""
    starts = [[0.0] * goal for _ in range(goal)]
    holds = [[bytearray(goal - score) for _ in range(goal)] for score in range(goal)]

    # A scoring hold leads to a pair with a higher score. A bust swaps players.
    # Solve both orientations together so every scoring hold is already known.
    for score in range(goal - 1, -1, -1):
        for opponent in range(goal - 1, score - 1, -1):
            def opponent_win(current: float) -> float:
                if score == opponent:
                    return current
                return optimal_turn(opponent, starts[score], 1 - current)

            current = solve_start(score, starts[opponent], opponent_win)
            other = current
            if score != opponent:
                other = optimal_turn(opponent, starts[score], 1 - current, holds[opponent][score])
            optimal_turn(score, starts[opponent], 1 - other, holds[score][opponent])
            starts[score][opponent] = current
            starts[opponent][score] = other
    return ComputedPolicy(starts, holds)


def fixed_turn(
    score: int,
    opponent: int,
    opponent_starts: list[float],
    should_hold: Strategy,
) -> tuple[float, float]:
    """Return the bust probability and win contribution of scoring outcomes."""
    needed = len(opponent_starts) - score
    reach = [0.0] * (needed + 6)
    reach[0] = 1.0
    bust_probability = 0.0
    scoring_value = 0.0
    for total, probability in enumerate(reach):
        if probability == 0:
            continue
        if total >= needed:
            scoring_value += probability
        elif total > 0 and should_hold(score, opponent, total):
            scoring_value += probability * (1 - opponent_starts[score + total])
        else:
            next_roll = probability / 6
            bust_probability += next_roll
            for face in SCORING_FACES:
                reach[total + face] += next_roll
    return bust_probability, scoring_value


def solve_best_response(goal: int, opponent_policy: Strategy) -> ComputedPolicy:
    """Optimize one player's decisions against a known opponent policy."""
    starts = [[0.0] * goal for _ in range(goal)]
    opponent_starts = [[0.0] * goal for _ in range(goal)]
    holds = [[bytearray(goal - score) for _ in range(goal)] for score in range(goal)]
    for score in range(goal - 1, -1, -1):
        for opponent in range(goal - 1, -1, -1):
            bust, scoring_value = fixed_turn(opponent, score, starts[score], opponent_policy)

            def opponent_win(current: float) -> float:
                return scoring_value + bust * (1 - current)

            current = solve_start(score, opponent_starts[opponent], opponent_win)
            other = opponent_win(current)
            optimal_turn(score, opponent_starts[opponent], 1 - other, holds[score][opponent])
            starts[score][opponent] = current
            opponent_starts[opponent][score] = other
    return ComputedPolicy(starts, holds)


def matchup_odds(goal: int, first: Strategy, second: Strategy) -> tuple[float, float]:
    """Return the first strategy's win probability when starting and replying."""
    first_starts = [[0.0] * goal for _ in range(goal)]
    second_starts = [[0.0] * goal for _ in range(goal)]
    for score_a in range(goal - 1, -1, -1):
        for score_b in range(goal - 1, -1, -1):
            bust_a, points_a = fixed_turn(score_a, score_b, second_starts[score_b], first)
            bust_b, points_b = fixed_turn(score_b, score_a, first_starts[score_a], second)

            # A = points_a + bust_a * (1 - B), and similarly for B.
            win_a = (points_a + bust_a * (1 - points_b - bust_b)) / (1 - bust_a * bust_b)
            first_starts[score_a][score_b] = win_a
            second_starts[score_b][score_a] = points_b + bust_b * (1 - win_a)
    return first_starts[0][0], 1 - second_starts[0][0]
