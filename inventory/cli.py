"""Run the application commands and show errors in the terminal."""

import argparse
from contextlib import closing
from datetime import date
from pathlib import Path
import sqlite3
import sys

from .config import Config, ConfigError, SQLITE_MAX_INTEGER, default_validation_directory, load_config
from .database import connect, historical_summaries, import_dataset, initialise, record_experiment, saved_runs
from .experiment import run_experiment
from .reporting import ranking_table, saved_run_table, write_history, write_results, write_validation
from .validation import ValidationError, iso_date, read_dataset


def _date_argument(value: str) -> date:
    try:
        return iso_date(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _positive_integer(value: str) -> int:
    message = "expected a positive integer in SQLite's integer range"
    try:
        number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(message) from error
    if not 1 <= number <= SQLITE_MAX_INTEGER:
        raise argparse.ArgumentTypeError(message)
    return number


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m inventory", description="Small Business Inventory and Profitability Simulator"
    )
    parser.add_argument("--config", type=Path, default=Path("config/project.toml"), help="choose a TOML file")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create the SQLite tables")
    commands.add_parser("import", help="validate and import the two CSV files")
    history = commands.add_parser("history", help="show historical sales summaries")
    run = commands.add_parser("run", help="import the inputs, simulate, and save the results")
    for command in (history, run):
        command.add_argument("--start", type=_date_argument, help="first date for the best-seller ranking")
        command.add_argument("--end", type=_date_argument, help="last date for the best-seller ranking")
        command.add_argument("--top", type=_positive_integer, default=5, help="how many products to rank")
    runs = commands.add_parser("runs", help="show saved simulation runs")
    runs.add_argument("--experiment", type=_positive_integer, help="filter by experiment ID")
    runs.add_argument("--limit", type=_positive_integer, default=20, help="how many recent runs to show")
    return parser


def _validation_failed(directory: Path, issues: list, fallback: Path) -> int:
    for issue in issues:
        print(issue, file=sys.stderr)
    folders = [directory]
    if fallback != directory:
        folders.append(fallback)
    for folder in folders:
        try:
            write_validation(folder, False, issues + ["", "Simulation skipped."])
            print(f"Validation report  {folder / 'validation_report.txt'}", file=sys.stderr)
            break
        except OSError as error:
            print(f"Could not write validation report at {folder}: {error}", file=sys.stderr)
    return 2


def _execute(config: Config, args: argparse.Namespace) -> None:
    files = config.files
    output = files.output_directory
    command = args.command
    if command in ("import", "run"):
        dataset = read_dataset(files.products, files.historical_sales)

    with closing(connect(files.database)) as db:
        initialise(db)
        if command == "init":
            print(f"Database ready  {files.database}")
        elif command == "runs":
            rows = saved_runs(db, args.experiment, args.limit)
            print("\n".join(saved_run_table(rows)) if rows else "No saved runs match the request.")
        elif command == "history":
            with db:
                db.execute("BEGIN IMMEDIATE")
                history = historical_summaries(db, args.start, args.end, args.top)
                write_history(output, history)
            print("\n".join(ranking_table(history)))
            print(f"Historical summaries  {output / 'historical_summary.csv'}")
        else:
            with db:
                db.execute("BEGIN IMMEDIATE")
                counts = import_dataset(db, dataset)
                if command == "run":
                    history = historical_summaries(db, args.start, args.end, args.top)
            days = (dataset.end_date - dataset.start_date).days + 1
            write_validation(output, True, [
                f"Catalogue  {len(dataset.products)} products",
                f"History    {dataset.start_date} to {dataset.end_date} ({days} consecutive days per product)",
                f"Sales      {len(dataset.sales)} product-date rows, including explicit zeros",
                "",
                f"Products inserted    {counts.products_added}",
                f"Products unchanged   {counts.products_unchanged}",
                f"Sales inserted       {counts.sales_added}",
                f"Sales unchanged      {counts.sales_unchanged}",
            ])
            if command == "import":
                print(f"Imported {counts.sales_added} sales rows. {counts.sales_unchanged} already present.")
                print(f"Validation report  {output / 'validation_report.txt'}")
                return

            means_by_product = {row["product_id"]: row["mean_daily_units"] for row in history.by_product}
            means = [means_by_product[product.product_id] for product in dataset.products]
            experiment = run_experiment(config, dataset.products, means)
            saved = record_experiment(db, config, dataset, experiment)
            with db:
                db.execute("BEGIN IMMEDIATE")
                write_results(config, history, experiment, saved)
            print(f"Saved experiment {saved.experiment_id} with {len(experiment.runs)} policy runs.")
            if experiment.selected_policy is not None:
                threshold, quantity = experiment.selected_policy
                print(f"Selected fixed quantity  threshold {threshold}, order {quantity}")
            print(f"Results  {output}")


def main(argv: list | None = None) -> int:
    """Run a command and return an exit code for success or error."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command in ("history", "run") and args.start and args.end and args.start > args.end:
        parser.error("--start must be on or before --end")
    try:
        config = load_config(args.config)
    except ConfigError as error:
        return _validation_failed(error.report_directory, [str(error)], error.fallback_directory)

    try:
        _execute(config, args)
    except ValidationError as error:
        files = config.files
        fallback = default_validation_directory(config.source, files.products, files.historical_sales, files.database)
        return _validation_failed(files.output_directory, error.issues, fallback)
    except (OSError, sqlite3.Error, ValueError, OverflowError) as error:
        print(f"Could not complete {args.command}: {error}", file=sys.stderr)
        return 1
    return 0
