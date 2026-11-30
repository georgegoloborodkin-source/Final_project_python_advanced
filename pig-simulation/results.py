"""Store runs in SQLite and summarize their outcomes with pandas and NumPy."""

import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

import numpy as np
import pandas as pd

from game import MatchResult


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY,
    seed TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outcomes (
    run_id INTEGER NOT NULL REFERENCES runs(id),
    strategy_a TEXT NOT NULL,
    strategy_b TEXT NOT NULL,
    starter INTEGER NOT NULL CHECK (starter IN (0, 1)),
    games INTEGER NOT NULL CHECK (games > 0),
    wins INTEGER NOT NULL CHECK (wins BETWEEN 0 AND games),
    predicted REAL NOT NULL CHECK (predicted BETWEEN 0 AND 1),
    PRIMARY KEY (run_id, strategy_a, strategy_b, starter)
);
"""

REPORT_QUERY = """
SELECT r.seed, o.strategy_a, o.strategy_b, o.starter, o.games, o.wins, o.predicted
FROM runs AS r
JOIN outcomes AS o ON o.run_id = r.id
WHERE r.id = ?
ORDER BY o.rowid
"""


def save_run(database: Path, seed: int, outcomes: Iterable[MatchResult]) -> int:
    """Write all outcomes from one simulation in a single transaction."""
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
        with connection:
            cursor = connection.execute("INSERT INTO runs (seed) VALUES (?)", (str(seed),))
            run_id = cursor.lastrowid
            connection.executemany(
                """
                INSERT INTO outcomes
                    (run_id, strategy_a, strategy_b, starter, games, wins, predicted)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ((run_id, *outcome) for outcome in outcomes),
            )
    return run_id


def read_run(database: Path, run_id: int) -> pd.DataFrame:
    """Load a run's per-starter records from both tables."""
    if not database.is_file():
        raise ValueError(f"database does not exist at {database}")
    with closing(sqlite3.connect(database)) as connection:
        data = pd.read_sql_query(REPORT_QUERY, connection, params=(run_id,))
    if data.empty:
        raise ValueError(f"run {run_id} has no results in {database}")
    return data


def summarize(data: pd.DataFrame) -> pd.DataFrame:
    """Compute balanced win rates and approximate sampling margins."""
    rates = data["wins"].to_numpy(dtype=float) / data["games"].to_numpy(dtype=float)
    variance = rates * (1 - rates) / data["games"].to_numpy(dtype=float)
    smallest_count = np.minimum(data["wins"], data["games"] - data["wins"])
    rows = data.assign(simulated=rates, variance=variance, smallest_count=smallest_count)
    summary = rows.groupby(["strategy_a", "strategy_b"], sort=False).agg(
        games=("games", "sum"),
        simulated=("simulated", "mean"),
        predicted=("predicted", "mean"),
        variance=("variance", "sum"),
        smallest_count=("smallest_count", "min"),
    )
    # Each starter contributes half the estimate. Small counts give poor normal intervals.
    margin = (1.96 * np.sqrt(summary["variance"]) / 2).where(summary["smallest_count"] >= 10)
    return summary[["games", "simulated", "predicted"]].assign(margin=margin)
