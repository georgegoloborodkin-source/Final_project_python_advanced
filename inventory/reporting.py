"""Write the CSV files and the readable report."""

import csv
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import Config
from .database import History, SavedExperiment
from .experiment import Experiment, Run, RunGroup, group_runs, is_selected
from .money import euros, rounded

HISTORY_FIELDS = (
    "summary", "start_date", "end_date", "rank", "product_id", "name", "category",
    "days", "units_sold", "mean_daily_units", "revenue", "cost_of_goods_sold", "gross_profit",
)
RUN_FIELDS = (
    "experiment_id", "run_id", "scenario", "replicate", "role", "policy",
    "threshold", "fixed_quantity", "order_up_to_target", "seed",
)
DAILY_FIELDS = (
    *RUN_FIELDS, "day", "product_id", "stock_before_arrival", "units_received", "demand",
    "units_sold", "units_lost", "ending_stock", "units_ordered", "revenue", "cost_of_goods_sold",
    "gross_profit", "holding_cost", "ordering_cost", "operating_result", "outstanding_units",
)
COMPARISON_FIELDS = (
    *RUN_FIELDS, "aggregation", "scope", "product_id", "replications", "selected",
    "demand", "units_sold", "units_lost", "fulfilment_rate", "revenue", "cost_of_goods_sold",
    "gross_profit", "holding_cost", "ordering_cost", "operating_result", "final_stock",
    "final_inventory_value", "outstanding_units", "outstanding_product_orders",
)


def write_validation(directory: Path, passed: bool, lines: list) -> None:
    """Save the outcome of the latest validation."""
    directory.mkdir(parents=True, exist_ok=True)
    status = "PASSED" if passed else "FAILED"
    text = "\n".join(["INPUT VALIDATION", f"Status  {status}", "", *lines]) + "\n"
    with TemporaryDirectory(dir=directory) as temp:
        path = Path(temp) / "validation_report.txt"
        path.write_text(text, encoding="utf-8", newline="\n")
        path.replace(directory / path.name)


def _write_history_csv(path: Path, history: History) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(HISTORY_FIELDS)
        sections = [
            ("product", history.start, history.end, history.by_product),
            ("category", history.start, history.end, history.by_category),
            ("best_seller", history.ranking_start, history.ranking_end, history.best_sellers),
        ]
        for summary, start, end, rows in sections:
            for rank, record in enumerate(rows, start=1):
                row = dict(record)
                revenue = row["revenue_cents"]
                cost = row["cost_of_goods_sold_cents"]
                mean = ""
                if summary == "product":
                    mean = rounded(Decimal(str(row["mean_daily_units"])), 8)
                writer.writerow([
                    summary, start, end, rank if summary == "best_seller" else "",
                    row.get("product_id", ""), row.get("name", ""), row["category"], row.get("days", ""),
                    row["units_sold"], mean, euros(revenue), euros(cost), euros(revenue - cost),
                ])


def write_history(directory: Path, history: History) -> None:
    """Export the product, category, and ranking queries."""
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        path = Path(temp) / "historical_summary.csv"
        _write_history_csv(path, history)
        path.replace(directory / path.name)


def _run_columns(experiment_id: int, run: Run, run_id="", replicate="") -> list:
    quantity = run.amount if run.policy == "fixed_quantity" else ""
    target = run.amount if run.policy == "order_up_to" else ""
    return [
        experiment_id, run_id, run.scenario, replicate, run.role, run.policy,
        run.threshold, quantity, target, run.seed,
    ]


def _write_daily_csv(path: Path, experiment: Experiment, saved: SavedExperiment, last_day: int) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(DAILY_FIELDS)
        for run_id, run in zip(saved.run_ids, experiment.runs):
            prefix = _run_columns(saved.experiment_id, run, run_id, run.replicate)
            for day in run.results.daily:
                gross = day.revenue_cents - day.cost_of_goods_sold_cents
                operating = gross - day.holding_cost_cents - day.ordering_cost_cents
                writer.writerow([
                    *prefix, day.day, day.product_id, day.stock_before_arrival, day.units_received,
                    day.demand, day.units_sold, day.demand - day.units_sold, day.ending_stock, day.units_ordered,
                    euros(day.revenue_cents), euros(day.cost_of_goods_sold_cents), euros(gross),
                    euros(day.holding_cost_cents), euros(day.ordering_cost_cents), euros(operating),
                    day.units_ordered if day.day == last_day else 0,
                ])


def _count(value: int, runs: int):
    if runs == 1:
        return value
    return rounded(Decimal(value) / runs, 2)


def _fulfilment(totals: dict, percent: bool = False) -> str:
    if totals["demand"] == 0:
        return "N/A" if percent else ""
    rate = Decimal(totals["units_sold"]) / totals["demand"]
    if percent:
        return rounded(rate * 100, 2) + "%"
    return rounded(rate, 6)


def _write_totals(writer, prefix: list, aggregation: str, selected: bool,
                  count: int, shop: dict, by_product: dict) -> None:
    for product_id, totals in [("", shop), *by_product.items()]:
        scope = "product" if product_id else "shop"
        writer.writerow([
            *prefix, aggregation, scope, product_id, count, int(selected),
            _count(totals["demand"], count), _count(totals["units_sold"], count),
            _count(totals["units_lost"], count), _fulfilment(totals),
            euros(totals["revenue_cents"], count), euros(totals["cost_of_goods_sold_cents"], count),
            euros(totals["gross_profit_cents"], count), euros(totals["holding_cost_cents"], count),
            euros(totals["ordering_cost_cents"], count), euros(totals["operating_result_cents"], count),
            _count(totals["final_stock"], count), euros(totals["final_inventory_value_cents"], count),
            _count(totals["outstanding_units"], count), _count(totals["outstanding_product_orders"], count),
        ])


def _write_comparison_csv(path: Path, experiment: Experiment, saved: SavedExperiment, groups: list) -> None:
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(COMPARISON_FIELDS)
        for run_id, run in zip(saved.run_ids, experiment.runs):
            prefix = _run_columns(saved.experiment_id, run, run_id, run.replicate)
            _write_totals(writer, prefix, "run", is_selected(run, experiment.selected_policy),
                          1, run.results.shop, run.results.by_product)
        for group in groups:
            prefix = _run_columns(saved.experiment_id, group.run)
            _write_totals(writer, prefix, "mean", is_selected(group.run, experiment.selected_policy),
                          group.count, group.shop, group.by_product)


def _table(headers: tuple, rows: list) -> list:
    values = [headers] + [tuple(str(value) for value in row) for row in rows]
    widths = [max(len(value) for value in column) for column in zip(*values)]
    lines = ["  ".join(value.ljust(width) for value, width in zip(row, widths)).rstrip() for row in values]
    lines.insert(1, "  ".join("-" * width for width in widths))
    return lines


def ranking_table(history: History) -> list:
    """Present the requested date range and its best sellers."""
    heading = f"Best sellers by units  |  {history.ranking_start} to {history.ranking_end}"
    if not history.best_sellers:
        return [heading, "No historical rows in the requested range."]
    rows = []
    for rank, row in enumerate(history.best_sellers, start=1):
        rows.append((rank, row["product_id"], row["name"], row["units_sold"], euros(row["revenue_cents"])))
    return [heading] + _table(("Rank", "Product", "Name", "Units sold", "Revenue (EUR)"), rows)


def _label(run: Run) -> str:
    return run.role.replace("_", " ").capitalize()


def _shop_table(groups: list) -> list:
    rows = []
    for run, count, totals in groups:
        rows.append((
            _label(run), euros(totals["revenue_cents"], count), euros(totals["holding_cost_cents"], count),
            euros(totals["ordering_cost_cents"], count), euros(totals["operating_result_cents"], count),
            _count(totals["units_lost"], count), _fulfilment(totals, percent=True),
        ))
    return _table(("Policy", "Revenue", "Holding", "Ordering", "Operating", "Lost units", "Filled"), rows)


def _selection_order(group: RunGroup) -> tuple:
    return -group.shop["operating_result_cents"], group.run.threshold, group.run.amount


def _evaluation_order(group: RunGroup) -> tuple:
    return -group.shop["operating_result_cents"], group.shop["units_lost"], group.run.role


def _tuning_lines(selected: tuple, selection: list, evaluation: list) -> list:
    rows = []
    for group in sorted(selection, key=_selection_order):
        run = group.run
        rows.append((
            run.threshold, run.amount, euros(group.shop["operating_result_cents"], group.count),
            _count(group.shop["units_lost"], group.count), "yes" if is_selected(run, selected) else "",
        ))
    threshold, quantity = selected
    lines = [
        "POLICY TUNING / SELECTION",
        f"Compared {len(selection)} settings on {selection[0].count} demand replications per setting.",
        f"Selected threshold {threshold} and order quantity {quantity} by mean operating result.",
        "Ties favour the lower threshold, then the smaller order quantity.",
        *_table(("Threshold", "Quantity", "Mean operating (EUR)", "Mean lost units", "Selected"), rows),
        "",
        "POLICY TUNING / EVALUATION",
        f"{evaluation[0].count} fresh demand replications per policy. Values are means per run in units or EUR.",
        *_shop_table([(group.run, group.count, group.shop) for group in evaluation]),
        "",
        "RECOMMENDATION",
    ]
    ranked = sorted(evaluation, key=_evaluation_order)
    best = ranked[0]
    service = best
    lines.append(f"Use {_label(best.run).lower()} to maximise the evaluation mean operating result.")
    for other in ranked[1:]:
        profit_gap = best.shop["operating_result_cents"] - other.shop["operating_result_cents"]
        lost_gap = best.shop["units_lost"] - other.shop["units_lost"]
        lines.append(
            f"Compared with {_label(other.run).lower()}, the difference per run was "
            f"{euros(profit_gap, best.count)} EUR in operating result and "
            f"{_count(lost_gap, best.count)} lost units."
        )
        if other.shop["units_lost"] < service.shop["units_lost"]:
            service = other
    if service != best:
        lines.append(f"If fulfilment is the priority, {_label(service.run).lower()} served "
                     f"{_fulfilment(service.shop, percent=True)} of demand.")
    lines.extend([
        "Differences use unrounded run averages.",
        "Selecting the highest of several noisy scores can reward a setting that got lucky.",
        "Fresh evaluation demand measures performance after selection.",
        f"Selection seed {selection[0].run.seed}. Evaluation seed {evaluation[0].run.seed}.",
    ])
    return lines


def _report(config: Config, history: History, experiment: Experiment, saved: SavedExperiment,
            selection: list, evaluation: list) -> str:
    core = [run for run in experiment.runs if run.scenario == "core"]
    historical_units = sum(row["units_sold"] for row in history.by_product)
    historical_revenue = sum(row["revenue_cents"] for row in history.by_product)
    lines = [
        "SMALL BUSINESS INVENTORY AND PROFITABILITY SIMULATOR",
        f"Experiment {saved.experiment_id} | {config.days} days | {len(experiment.runs)} policy runs",
        "",
        "HISTORICAL SALES",
        f"{len(history.by_product)} products from {history.start} to {history.end}.",
        f"{historical_units} units sold for {euros(historical_revenue)} EUR.",
        *ranking_table(history),
        "",
        "CORE COMPARISON / ONE SHARED DEMAND ARRAY",
        "Money is in EUR.",
        *_shop_table([(run, 1, run.results.shop) for run in core]),
        "",
    ]
    if experiment.selected_policy is not None:
        lines.extend(_tuning_lines(experiment.selected_policy, selection, evaluation))
    else:
        best = core[0]
        for run in core[1:]:
            if run.results.shop["operating_result_cents"] > best.results.shop["operating_result_cents"]:
                best = run
        lines.append(f"{_label(best)} achieved the highest operating result on this demand path.")

    lines.extend([
        "",
        "ASSUMPTIONS",
        "- Historical sales equal demand because the fictional shop had no historical stock shortages.",
        "- Poisson draws give whole-number demand counts that vary around each product's historical daily mean.",
        "- Day 1 starts with the catalogue stock. Orders arrive the next morning and unmet demand is lost.",
        f"- Holding costs {euros(config.holding_cents)} EUR per closing unit per day. "
        f"Each positive product order costs {euros(config.order_cents)} EUR.",
        "- Final-day orders incur their fee and appear as outstanding. Final stock is valued at purchase cost.",
        "- Cost of goods sold covers units sold. Fulfilment is units sold divided by demand across the runs.",
        "",
        "LIMITATIONS",
        "- Constant, independent daily means omit seasonality, weekday effects and relationships between products.",
        "- The one-day lead time omits supplier delays and order minimums.",
        "- The operating result omits overheads and cash-flow effects.",
        "",
        f"Base seed {config.seed}. NumPy uses default_rng (PCG64). The database stores the NumPy version and settings.",
        "See policy_comparison.csv for all shop and product measures, including closing stock and outstanding orders.",
        "See daily_simulation.csv for stock movements by run, day and product.",
    ])
    return "\n".join(lines) + "\n"


def write_results(config: Config, history: History, experiment: Experiment, saved: SavedExperiment) -> None:
    """Write all four exports before replacing the previous result files."""
    directory = config.files.output_directory
    directory.mkdir(parents=True, exist_ok=True)
    names = ("historical_summary.csv", "daily_simulation.csv", "policy_comparison.csv", "report.txt")
    for name in names:
        if (directory / name).is_dir():
            raise IsADirectoryError(f"expected an output file at {directory / name}")
    selection = group_runs(experiment.runs, "selection")
    evaluation = group_runs(experiment.runs, "evaluation")
    with TemporaryDirectory(dir=directory) as temp:
        stage = Path(temp)
        _write_history_csv(stage / names[0], history)
        _write_daily_csv(stage / names[1], experiment, saved, config.days)
        _write_comparison_csv(stage / names[2], experiment, saved, selection + evaluation)
        report = _report(config, history, experiment, saved, selection, evaluation)
        (stage / names[3]).write_text(report, encoding="utf-8", newline="\n")
        for name in names:
            (stage / name).replace(directory / name)


def saved_run_table(rows: list) -> list:
    """Display the saved-run totals supplied by SQLite."""
    data = []
    for row in rows:
        data.append((
            row["experiment_id"], row["run_id"], row["scenario"], row["replicate"], row["role"],
            row["threshold"], row["order_quantity_or_target"], row["seed"], row["units_sold"],
            row["units_lost"], euros(row["revenue_cents"]), euros(row["operating_result_cents"]),
            row["final_stock"], row["outstanding_units"],
        ))
    return _table(
        ("Experiment", "Run", "Scenario", "Rep", "Role", "Threshold", "Qty/target",
         "Seed", "Sold", "Lost", "Revenue (EUR)", "Operating (EUR)", "On hand", "Pending"),
        data,
    )
