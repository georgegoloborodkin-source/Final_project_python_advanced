"""Run Pig strategy simulations or read a recorded run."""

import argparse
import sqlite3
from pathlib import Path

import pandas as pd

from game import run_tournament
from results import read_run, save_run, summarize
from strategies import DEFAULT_MATCHUPS, STRATEGY_NAMES, build_strategies


def print_report(database: Path, run_id: int) -> None:
    data = read_run(database, run_id)
    print(f"Run {run_id} · seed {data['seed'].iloc[0]} · {database}")
    detail = data.assign(
        starter=data["starter"].map({0: "First", 1: "Second"}),
        simulated=data["wins"] / data["games"],
    )
    columns = ["strategy_a", "strategy_b", "starter", "wins", "games", "simulated", "predicted"]
    percent = "{:.3%}".format
    print(
        detail[columns].to_string(
            index=False, formatters={"simulated": percent, "predicted": percent}
        )
    )
    print("\nBalanced win rates for the first-listed strategy")
    print(
        summarize(data).to_string(
            formatters={
                "simulated": percent,
                "predicted": percent,
                "margin": lambda rate: f"{100 * rate:.3f} pp",
            },
            na_rep="—",
        )
    )
    print("Margin = approximate 95% sampling margin in percentage points")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games-per-starter", type=int, default=50_000)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--database", type=Path, default=Path("pig_results.sqlite3"))
    parser.add_argument("--report-run", type=int, help="read a saved run by ID")
    parser.add_argument(
        "--matchup", nargs=2, action="append", choices=STRATEGY_NAMES,
        metavar="STRATEGY", help="choose two strategies, or repeat for several matchups",
    )
    args = parser.parse_args()

    try:
        run_id = args.report_run
        if run_id is None:
            pairings = tuple(map(tuple, args.matchup)) if args.matchup else DEFAULT_MATCHUPS
            if len(set(pairings)) != len(pairings):
                raise ValueError("each ordered matchup can appear only once per run")
            if args.games_per_starter < 1:
                raise ValueError("games per starter must be positive")
            names = {name for pairing in pairings for name in pairing}
            strategies = build_strategies(100, names)
            matchups = tuple((strategies[a], strategies[b]) for a, b in pairings)
            outcomes = list(
                run_tournament(*matchups, games_per_starter=args.games_per_starter, seed=args.seed)
            )
            run_id = save_run(args.database, args.seed, outcomes)
        print_report(args.database, run_id)
    except (ValueError, sqlite3.Error, pd.errors.DatabaseError, OverflowError) as error:
        parser.exit(2, f"Error: {error}\n")


if __name__ == "__main__":
    main()
