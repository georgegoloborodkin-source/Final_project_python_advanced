import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from game import MatchResult, play_game, play_turn, run_tournament
from results import read_run, save_run, summarize
from solver import matchup_odds, solve_best_response, solve_optimal
from strategies import FixedThreshold, ScoreAware


class PigTests(unittest.TestCase):
    def test_bust_discards_turn_points(self):
        die = iter((5, 2, 1)).__next__
        self.assertEqual(play_turn(100, 40, 25, FixedThreshold(), die), 0)

    def test_winning_hold_below_threshold(self):
        die = iter((5,)).__next__
        self.assertEqual(play_turn(100, 98, 25, FixedThreshold(), die), 5)

    def test_bust_preserves_banked_points_and_hands_over_turn(self):
        rolls = (6, 6, 6, 6, 1) * 4 + (2, 1, 1, 6)
        strategies = (FixedThreshold(), FixedThreshold())
        for starter in (0, 1):
            with self.subTest(starter=starter):
                die = iter(rolls).__next__
                self.assertEqual(play_game(100, strategies, starter, die), starter)

    def test_tournament_balances_starters_and_repeats_with_seed(self):
        matchup = (ScoreAware(), FixedThreshold())
        first = list(run_tournament(matchup, games_per_starter=30, seed=7))
        second = list(run_tournament(matchup, games_per_starter=30, seed=7))
        self.assertEqual(first, second)
        self.assertEqual([(row.starter, row.games) for row in first], [(0, 30), (1, 30)])

    def test_goal_of_two_has_closed_form(self):
        hold = FixedThreshold().should_hold
        first, second = matchup_odds(2, hold, hold)
        self.assertAlmostEqual(first, 6 / 7, places=10)
        self.assertAlmostEqual(second, 1 / 7, places=10)
        self.assertAlmostEqual(solve_optimal(2).starts[0][0], first, places=10)

    def test_self_play_matches_published_benchmark(self):
        policy = solve_optimal(100)
        first, second = matchup_odds(100, policy.should_hold, policy.should_hold)
        self.assertEqual(round(first * 100, 2), 53.06)
        self.assertAlmostEqual(first, policy.starts[0][0], places=9)
        self.assertAlmostEqual(first + second, 1, places=9)

    def test_best_response_cannot_do_worse_against_its_target(self):
        goal = 40
        hold = FixedThreshold().should_hold
        optimal = solve_optimal(goal)
        response = solve_best_response(goal, hold)
        general = matchup_odds(goal, optimal.should_hold, hold)
        targeted = matchup_odds(goal, response.should_hold, hold)
        self.assertAlmostEqual(targeted[0], response.starts[0][0], places=9)
        for best, baseline in zip(targeted, general):
            self.assertGreaterEqual(best + 1e-10, baseline)


class ResultsTests(unittest.TestCase):
    def test_saved_round_trip_and_balanced_rates(self):
        outcomes = (
            MatchResult("A", "B", 0, 100, 60, 0.57),
            MatchResult("A", "B", 1, 100, 40, 0.49),
        )
        with TemporaryDirectory() as directory:
            database = Path(directory) / "pig.sqlite3"
            run = save_run(database, 2026, outcomes)
            data = read_run(database, run)
            self.assertEqual(data["seed"].tolist(), ["2026", "2026"])
            summary = summarize(data).iloc[0]
            self.assertEqual(summary["games"], 200)
            self.assertAlmostEqual(summary["simulated"], 0.50)
            self.assertAlmostEqual(summary["predicted"], 0.53)
            self.assertAlmostEqual(summary["margin"], 1.96 * (0.0048 ** 0.5) / 2)

    def test_invalid_outcomes_roll_back_the_run(self):
        duplicate = MatchResult("A", "B", 0, 100, 60, 0.57)
        second = MatchResult("A", "B", 1, 100, 40, 0.49)
        with TemporaryDirectory() as directory:
            database = Path(directory) / "pig.sqlite3"
            with self.assertRaises(sqlite3.IntegrityError):
                save_run(database, 2026, (duplicate, duplicate))
            with self.assertRaisesRegex(ValueError, "no results"):
                read_run(database, 1)
            self.assertEqual(save_run(database, 2026, (duplicate, second)), 1)


if __name__ == "__main__":
    unittest.main()
