"""Command-line entry points for configuration, import, analysis and experiments."""

import argparse
from datetime import date
from pathlib import Path
import sqlite3
import sys
from typing import Sequence

from .config import Config, ConfigError, SQLITE_MAX_INTEGER, default_validation_directory, load_config
from .database import (
    ImportCounts, connect, historical_summaries, import_dataset, initialise, record_experiment, saved_runs,
)
from .experiment import run_experiment
from .reporting import ranking_table, saved_run_table, write_history, write_results, write_validation
from .validation import Dataset, ValidationError, iso_date, read_dataset


def _date_argument(value: str) -> date:
    try:
        return iso_date(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _positive_integer(value: str) -> int:
    try:
        count = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a positive integer") from exc
    if not 1 <= count <= SQLITE_MAX_INTEGER:
        raise argparse.ArgumentTypeError("expected a positive integer in SQLite's integer range")
    return count


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m inventory", description="Small Business Inventory and Profitability Simulator"
    )
    parser.add_argument("--config", type=Path, default=Path("config/project.toml"), help="path to a TOML configuration")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create the SQLite schema")
    commands.add_parser("import", help="validate and import both configured CSV files")
    history = commands.add_parser("history", help="export product, category and best-seller summaries")
    run = commands.add_parser("run", help="validate, import, simulate, save and export the comparison")
    for command in (history, run):
        command.add_argument("--start", type=_date_argument, help="first date for best-seller ranking")
        command.add_argument("--end", type=_date_argument, help="last date for best-seller ranking")
        command.add_argument("--top", type=_positive_integer, default=5, help="number of ranked products (default 5)")
    runs = commands.add_parser("runs", help="list saved simulation runs and their outcomes")
    runs.add_argument("--experiment", type=_positive_integer, help="filter by experiment ID")
    runs.add_argument("--limit", type=_positive_integer, default=20, help="number of recent runs (default 20)")
    return parser


def _passed(dataset: Dataset, counts: ImportCounts) -> list[str]:
    days = (dataset.end_date - dataset.start_date).days + 1
    return [
        f"Catalogue  {len(dataset.products)} products",
        f"History    {dataset.start_date} to {dataset.end_date} ({days} consecutive days per product)",
        f"Sales      {len(dataset.sales)} product-date rows, including explicit zeros",
        "",
        f"Products inserted    {counts.products_added}",
        f"Products unchanged   {counts.products_unchanged}",
        f"Sales inserted       {counts.sales_added}",
        f"Sales unchanged      {counts.sales_unchanged}",
    ]


def _failure(directory: Path, issues: list[str], fallback_directory: Path | None = None) -> int:
    for issue in issues:
        print(issue, file=sys.stderr)
    try:
        write_validation(directory, False, [*issues, "", "Simulation skipped."])
    except OSError as exc:
        if fallback_directory is None or fallback_directory == directory:
            print(f"Could not write validation report at {directory}: {exc}", file=sys.stderr)
            return 2
        return _failure(fallback_directory, [f"Could not write validation report at {directory}: {exc}", *issues])
    print(f"Validation report  {directory / 'validation_report.txt'}", file=sys.stderr)
    return 2


def _execute(config: Config, args: argparse.Namespace) -> None:
    files = config.files
    dataset = read_dataset(files.products, files.historical_sales) if args.command in ("import", "run") else None
    with connect(files.database) as connection:
        initialise(connection)
        if args.command == "init":
            print(f"Database ready  {files.database}")
            return
        if args.command == "runs":
            rows = saved_runs(connection, args.experiment, args.limit)
            print("\n".join(saved_run_table(rows)) if rows else "No saved runs match the request.")
            return
        if args.command == "history":
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                history = historical_summaries(connection, args.start, args.end, args.top)
                write_history(files.output_directory, history)
            print("\n".join(ranking_table(history)))
            print(f"Historical summaries  {files.output_directory / 'historical_summary.csv'}")
            return

        assert dataset is not None
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            counts = import_dataset(connection, dataset)
            if args.command == "run":
                history = historical_summaries(connection, args.start, args.end, args.top)
        write_validation(files.output_directory, True, _passed(dataset, counts))
        if args.command == "import":
            print(f"Imported {counts.sales_added} sales rows. {counts.sales_unchanged} already present.")
            print(f"Validation report  {files.output_directory / 'validation_report.txt'}")
            return

        means_by_product = {row["product_id"]: row["mean_daily_units"] for row in history.by_product}
        means = [means_by_product[product.product_id] for product in dataset.products]
        experiment = run_experiment(config, dataset.products, means)
        saved = record_experiment(connection, config, dataset, experiment)
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            write_results(config, history, experiment, saved)
        print(f"Saved experiment {saved.experiment_id} with {len(experiment.runs)} policy runs.")
        if experiment.selected_policy is not None:
            policy = experiment.selected_policy
            print(f"Selected fixed quantity  threshold {policy.threshold}, order {policy.quantity}")
        print(f"Results  {files.output_directory}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run a command and return 0 for success, 2 for validation, or 1 for operational failure."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command in ("history", "run") and args.start and args.end and args.start > args.end:
        parser.error("--start must be on or before --end")
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        return _failure(exc.report_directory, [str(exc)], exc.fallback_directory)
    try:
        _execute(config, args)
    except ValidationError as exc:
        fallback = default_validation_directory(
            config.source, config.files.products, config.files.historical_sales, config.files.database
        )
        return _failure(config.files.output_directory, exc.issues, fallback)
    except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
        print(f"Could not complete {args.command}: {exc}", file=sys.stderr)
        return 1
    return 0
