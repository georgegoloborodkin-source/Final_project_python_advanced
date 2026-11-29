"""SQLite schema, transactional imports and parameterised analysis queries."""

from contextlib import closing, contextmanager
from dataclasses import astuple, dataclass
from datetime import date
import json
from pathlib import Path
import sqlite3
from typing import Iterator

import numpy as np

from .config import Config, SQLITE_MAX_INTEGER
from .experiment import Experiment
from .policies import FixedQuantity, OrderUpTo, ReplenishmentPolicy
from .validation import Dataset, Product, ValidationError


@dataclass(frozen=True, slots=True)
class ImportCounts:
    """Rows inserted on this import and rows previously present unchanged."""

    products_added: int
    products_unchanged: int
    sales_added: int
    sales_unchanged: int


@dataclass(frozen=True, slots=True)
class History:
    """SQL summaries and the windows used for each one."""

    start: date
    end: date
    ranking_start: date
    ranking_end: date
    by_product: list[sqlite3.Row]
    by_category: list[sqlite3.Row]
    best_sellers: list[sqlite3.Row]


@dataclass(frozen=True, slots=True)
class SavedExperiment:
    """Database identifiers corresponding to the experiment and its runs."""

    experiment_id: int
    run_ids: tuple[int, ...]


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """Open and close SQLite with foreign-key enforcement enabled."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        yield connection


def initialise(connection: sqlite3.Connection) -> None:
    """Create the related tables inside the transaction in schema.sql."""
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    connection.executescript(schema)


def import_dataset(connection: sqlite3.Connection, dataset: Dataset) -> ImportCounts:
    """Import a complete snapshot inside the caller's write transaction.

    Existing products and sales must appear unchanged. A validated snapshot
    can extend the history or catalogue by supplying the required new rows.
    """
    existing_products = {
        row["product_id"]: Product(*tuple(row))
        for row in connection.execute(
            """
            SELECT product_id, name, category, purchase_cost_cents, selling_price_cents, initial_stock
            FROM products
            ORDER BY product_id
            """
        )
    }
    incoming_products = {product.product_id: product for product in dataset.products}
    for product_id, old in existing_products.items():
        new = incoming_products.get(product_id)
        if new != old:
            problem = "is missing from" if new is None else "conflicts with"
            raise ValidationError([f"Database product {product_id!r} {problem} the submitted catalogue. "
                                   "Use a new database for a changed snapshot."])

    existing_sales = set()
    for row in connection.execute(
        "SELECT sale_date, product_id, units_sold FROM historical_sales ORDER BY sale_date, product_id"
    ):
        day, product_id, count = tuple(row)
        key = (date.fromisoformat(day), product_id)
        new_count = dataset.sales.get(key)
        if new_count != count:
            problem = "is missing" if new_count is None else f"has {new_count} units in the input"
            raise ValidationError([
                f"Database sale for {product_id} on {day} has {count} units but {problem}. "
                "Use a new database for a changed snapshot."
            ])
        existing_sales.add(key)

    new_products = [astuple(product) for product in dataset.products if product.product_id not in existing_products]
    new_sales = [
        (product_id, sold_on.isoformat(), count)
        for (sold_on, product_id), count in dataset.sales.items()
        if (sold_on, product_id) not in existing_sales
    ]
    connection.executemany(
        """
        INSERT INTO products
            (product_id, name, category, purchase_cost_cents, selling_price_cents, initial_stock)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        new_products,
    )
    connection.executemany(
        "INSERT INTO historical_sales (product_id, sale_date, units_sold) VALUES (?, ?, ?)", new_sales
    )
    return ImportCounts(len(new_products), len(existing_products), len(new_sales), len(existing_sales))


def historical_summaries(
    connection: sqlite3.Connection, start: date | None = None, end: date | None = None, top: int = 5
) -> History:
    """Use SQL for product/category totals and best sellers in an inclusive range."""
    first, last = connection.execute("SELECT min(sale_date), max(sale_date) FROM historical_sales").fetchone()
    if first is None:
        raise ValueError("The database has no historical sales. Run the import command first.")
    first_day, last_day = date.fromisoformat(first), date.fromisoformat(last)
    ranking_start, ranking_end = start or first_day, end or last_day
    if ranking_start > ranking_end:
        raise ValueError("the ranking start date must be on or before the end date")

    by_product = connection.execute(
        """
        SELECT p.product_id, p.name, p.category, COUNT(*) AS days,
               SUM(s.units_sold) AS units_sold, AVG(s.units_sold) AS mean_daily_units,
               SUM(s.units_sold * p.selling_price_cents) AS revenue_cents,
               SUM(s.units_sold * p.purchase_cost_cents) AS cost_of_goods_sold_cents
        FROM historical_sales AS s
        JOIN products AS p ON p.product_id = s.product_id
        GROUP BY p.product_id
        ORDER BY p.product_id
        """
    ).fetchall()
    by_category = connection.execute(
        """
        SELECT p.category, SUM(s.units_sold) AS units_sold,
               SUM(s.units_sold * p.selling_price_cents) AS revenue_cents,
               SUM(s.units_sold * p.purchase_cost_cents) AS cost_of_goods_sold_cents
        FROM historical_sales AS s
        JOIN products AS p ON p.product_id = s.product_id
        GROUP BY p.category
        ORDER BY p.category
        """
    ).fetchall()
    best_sellers = connection.execute(
        """
        SELECT p.product_id, p.name, p.category, COUNT(*) AS days,
               SUM(s.units_sold) AS units_sold,
               SUM(s.units_sold * p.selling_price_cents) AS revenue_cents,
               SUM(s.units_sold * p.purchase_cost_cents) AS cost_of_goods_sold_cents
        FROM historical_sales AS s
        JOIN products AS p ON p.product_id = s.product_id
        WHERE s.sale_date BETWEEN ? AND ?
        GROUP BY p.product_id
        ORDER BY units_sold DESC, p.product_id ASC
        LIMIT ?
        """,
        (ranking_start.isoformat(), ranking_end.isoformat(), top),
    ).fetchall()
    return History(first_day, last_day, ranking_start, ranking_end, by_product, by_category, best_sellers)


def record_experiment(
    connection: sqlite3.Connection, config: Config, dataset: Dataset, experiment: Experiment
) -> SavedExperiment:
    """Save all simulation runs and daily rows together, rolling back on error."""
    run_ids: list[int] = []
    with connection:
        experiment_id = connection.execute(
            """
            INSERT INTO experiments
                (days, history_start, history_end, history_rows, seed, numpy_version, rng, effective_config_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                config.days, dataset.start_date.isoformat(), dataset.end_date.isoformat(), len(dataset.sales),
                config.seed, np.__version__, "NumPy default_rng / PCG64",
                json.dumps(config.effective_settings(), sort_keys=True),
            ),
        ).lastrowid
        for run in experiment.runs:
            shop = run.results.shop
            total_costs = shop.cost_of_goods_sold_cents + shop.holding_cost_cents + shop.ordering_cost_cents
            if max(shop.demand, shop.revenue_cents, total_costs, shop.final_stock, shop.outstanding_units) > SQLITE_MAX_INTEGER:
                raise ValueError("simulated totals exceed SQLite's integer range")
            run_id = connection.execute(
                """
                INSERT INTO simulation_runs
                    (experiment_id, scenario, replicate, role, policy, threshold,
                     order_quantity_or_target, seed, selected)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    experiment_id, run.scenario, run.replicate, run.role, run.policy.name,
                    run.policy.threshold, order_parameter(run.policy), run.seed,
                    int(run.policy == experiment.selected_policy and run.scenario != "core"
                        and run.role in ("candidate", "tuned_fixed_quantity")),
                ),
            ).lastrowid
            connection.executemany(
                """
                INSERT INTO daily_simulation_results
                    (run_id, day, product_id, stock_before_arrival, units_received, demand,
                     units_sold, ending_stock, units_ordered, revenue_cents, cost_of_goods_sold_cents,
                     holding_cost_cents, ordering_cost_cents)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                ((run_id, *astuple(row)) for row in run.results.daily),
            )
            run_ids.append(run_id)
    return SavedExperiment(experiment_id, tuple(run_ids))


def order_parameter(policy: ReplenishmentPolicy) -> int:
    """Return the quantity or target for the policy's stored settings."""
    if isinstance(policy, FixedQuantity):
        return policy.quantity
    if isinstance(policy, OrderUpTo):
        return policy.target
    raise TypeError(f"unrecognised policy {type(policy).__name__}")


def saved_runs(
    connection: sqlite3.Connection, experiment_id: int | None = None, limit: int = 20
) -> list[sqlite3.Row]:
    """Summarise saved runs in SQL, optionally filtering by experiment ID."""
    return connection.execute(
        """
        WITH recent_runs AS (
            SELECT *
            FROM simulation_runs
            WHERE (? IS NULL OR experiment_id = ?)
            ORDER BY run_id DESC
            LIMIT ?
        )
        SELECT r.run_id, r.experiment_id, r.scenario, r.replicate, r.role, r.policy,
               r.threshold, r.order_quantity_or_target, r.seed,
               SUM(d.demand) AS demand, SUM(d.units_sold) AS units_sold,
               SUM(d.demand - d.units_sold) AS units_lost,
               SUM(d.revenue_cents) AS revenue_cents,
               SUM(d.revenue_cents - d.cost_of_goods_sold_cents
                   - d.holding_cost_cents - d.ordering_cost_cents) AS operating_result_cents,
               SUM(CASE WHEN d.day = e.days THEN d.ending_stock ELSE 0 END) AS final_stock,
               SUM(CASE WHEN d.day = e.days THEN d.units_ordered ELSE 0 END) AS outstanding_units
        FROM recent_runs AS r
        JOIN experiments AS e ON e.experiment_id = r.experiment_id
        JOIN daily_simulation_results AS d ON d.run_id = r.run_id
        GROUP BY r.run_id
        ORDER BY r.run_id DESC
        """,
        (experiment_id, experiment_id, limit),
    ).fetchall()
