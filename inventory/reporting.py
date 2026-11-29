"""Write human-readable reports and machine-readable CSV exports."""

from contextlib import contextmanager
import csv
from dataclasses import asdict
from decimal import Decimal
from itertools import chain
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from typing import Iterable, Iterator

import numpy as np

from .config import Config
from .database import History, SavedExperiment
from .experiment import CANDIDATE, DEFAULT_FIXED, DEFAULT_UP_TO, TUNED_FIXED, Experiment, RunGroup
from .money import euros, rounded
from .policies import FixedQuantity, ReplenishmentPolicy
from .simulation import Measures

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
RUN_LABELS = {
    DEFAULT_FIXED: "Default fixed quantity",
    DEFAULT_UP_TO: "Default order up to",
    TUNED_FIXED: "Tuned fixed quantity",
}


@contextmanager
def _stage(directory: Path, filenames: tuple[str, ...]) -> Iterator[Path]:
    """Finish writing every file before replacing the corresponding previous exports."""
    directory.mkdir(parents=True, exist_ok=True)
    for filename in filenames:
        if (directory / filename).is_dir():
            raise IsADirectoryError(f"expected an output file at {directory / filename}")
    with TemporaryDirectory(prefix=".inventory-", dir=directory) as temporary:
        staging = Path(temporary)
        yield staging
        for filename in filenames:
            (staging / filename).replace(directory / filename)


def write_validation(directory: Path, passed: bool, lines: Iterable[str]) -> None:
    """Replace the input validation report with the latest outcome."""
    filename = "validation_report.txt"
    heading = "PASSED" if passed else "FAILED"
    content = ["INPUT VALIDATION", f"Status  {heading}", "", *lines]
    with _stage(directory, (filename,)) as stage:
        (stage / filename).write_text("\n".join(content) + "\n", encoding="utf-8")


def _write_csv(path: Path, fields: tuple[str, ...], rows: Iterable[tuple]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def _history_rows(history: History) -> Iterator[tuple]:
    categories = (
        ("product", history.start, history.end, history.by_product),
        ("category", history.start, history.end, history.by_category),
        ("best_seller", history.ranking_start, history.ranking_end, history.best_sellers),
    )
    for summary, start, end, rows in categories:
        for rank, row in enumerate(rows, start=1):
            values = dict(row)
            revenue = values["revenue_cents"]
            cogs = values["cost_of_goods_sold_cents"]
            mean = rounded(Decimal(str(values["mean_daily_units"])), 8) if summary == "product" else ""
            yield (
                summary, start.isoformat(), end.isoformat(), rank if summary == "best_seller" else "",
                values.get("product_id", ""), values.get("name", ""), values["category"],
                values.get("days", ""), values["units_sold"], mean, euros(revenue), euros(cogs), euros(revenue - cogs),
            )


def write_history(directory: Path, history: History) -> None:
    """Export the SQL historical summaries as a single CSV."""
    filename = "historical_summary.csv"
    with _stage(directory, (filename,)) as stage:
        _write_csv(stage / filename, HISTORY_FIELDS, _history_rows(history))


def _run_fields(
    experiment_id: int, run_id: int | str, scenario: str, replicate: int | str, role: str,
    policy: ReplenishmentPolicy, seed: int,
) -> tuple:
    settings = asdict(policy)
    return (
        experiment_id, run_id, scenario, replicate, role, policy.name, policy.threshold,
        settings.get("quantity", ""), settings.get("target", ""), seed,
    )


def _daily_rows(config: Config, experiment: Experiment, saved: SavedExperiment) -> Iterator[tuple]:
    for run_id, run in zip(saved.run_ids, experiment.runs, strict=True):
        fields = _run_fields(saved.experiment_id, run_id, run.scenario, run.replicate, run.role, run.policy, run.seed)
        for row in run.results.daily:
            yield (
                *fields, row.day, row.product_id, row.stock_before_arrival, row.units_received,
                row.demand, row.units_sold, row.units_lost, row.ending_stock, row.units_ordered,
                euros(row.revenue_cents), euros(row.cost_of_goods_sold_cents), euros(row.gross_profit_cents),
                euros(row.holding_cost_cents), euros(row.ordering_cost_cents), euros(row.operating_result_cents),
                row.units_ordered if row.day == config.days else 0,
            )


def _rate(measures: Measures, percent: bool = False) -> str:
    if measures.demand == 0:
        return "N/A" if percent else ""
    ratio = Decimal(measures.units_sold) / measures.demand
    if percent:
        return f"{rounded(ratio * 100, 2)}%"
    return rounded(ratio, 6)


def _count(total: int, replications: int) -> int | str:
    return total if replications == 1 else rounded(Decimal(total) / replications, 2)


def _measure_fields(measures: Measures, replications: int) -> tuple:
    return (
        _count(measures.demand, replications), _count(measures.units_sold, replications),
        _count(measures.units_lost, replications), _rate(measures),
        euros(measures.revenue_cents, replications), euros(measures.cost_of_goods_sold_cents, replications),
        euros(measures.gross_profit_cents, replications), euros(measures.holding_cost_cents, replications),
        euros(measures.ordering_cost_cents, replications), euros(measures.operating_result_cents, replications),
        _count(measures.final_stock, replications), euros(measures.final_inventory_value_cents, replications),
        _count(measures.outstanding_units, replications), _count(measures.outstanding_product_orders, replications),
    )


def _scoped_rows(
    prefix: tuple, aggregation: str, replications: int, selected: bool,
    shop: Measures, by_product: dict[str, Measures],
) -> Iterator[tuple]:
    yield (*prefix, aggregation, "shop", "", replications, int(selected), *_measure_fields(shop, replications))
    for product_id, measures in by_product.items():
        yield (
            *prefix, aggregation, "product", product_id, replications, int(selected),
            *_measure_fields(measures, replications),
        )


def _comparison_rows(
    experiment: Experiment, saved: SavedExperiment, groups: list[RunGroup]
) -> Iterator[tuple]:
    for run_id, run in zip(saved.run_ids, experiment.runs, strict=True):
        prefix = _run_fields(saved.experiment_id, run_id, run.scenario, run.replicate, run.role, run.policy, run.seed)
        selected = run.role in (CANDIDATE, TUNED_FIXED) and run.policy == experiment.selected_policy
        yield from _scoped_rows(prefix, "run", 1, selected, run.results.shop, run.results.by_product)
    for group in groups:
        prefix = _run_fields(saved.experiment_id, "", group.scenario, "", group.role, group.policy, group.seed)
        selected = group.role in (CANDIDATE, TUNED_FIXED) and group.policy == experiment.selected_policy
        yield from _scoped_rows(prefix, "mean", group.count, selected, group.shop, group.by_product)


def table(headers: tuple[str, ...], rows: Iterable[tuple]) -> list[str]:
    """Make a left-aligned plain-text table with column widths set by its content."""
    values = [headers, *(tuple(str(value) for value in row) for row in rows)]
    widths = [max(map(len, column)) for column in zip(*values, strict=True)]
    aligned = [
        "  ".join(value.ljust(width) for value, width in zip(row, widths, strict=True)).rstrip()
        for row in values
    ]
    aligned.insert(1, "  ".join("-" * width for width in widths))
    return aligned


def ranking_table(history: History) -> list[str]:
    """Format the saved ranking or explain why the requested window is empty."""
    lines = [f"Best sellers by units  |  {history.ranking_start} to {history.ranking_end}"]
    if not history.best_sellers:
        return [*lines, "No historical rows in the requested range."]
    return [
        *lines,
        *table(
            ("Rank", "Product", "Name", "Units sold", "Revenue (EUR)"),
            ((rank, row["product_id"], row["name"], row["units_sold"], euros(row["revenue_cents"]))
             for rank, row in enumerate(history.best_sellers, start=1)),
        ),
    ]


def _shop_tables(rows: list[tuple[str, int, Measures]]) -> list[str]:
    financials = table(
        ("Policy", "Revenue", "COGS", "Gross profit", "Holding", "Ordering", "Operating"),
        ((name, euros(m.revenue_cents, n), euros(m.cost_of_goods_sold_cents, n),
          euros(m.gross_profit_cents, n), euros(m.holding_cost_cents, n), euros(m.ordering_cost_cents, n),
          euros(m.operating_result_cents, n)) for name, n, m in rows),
    )
    inventory = table(
        ("Policy", "Demand", "Sold", "Lost", "Filled", "On hand", "Stock value", "Pending units", "Pending orders"),
        ((name, _count(m.demand, n), _count(m.units_sold, n), _count(m.units_lost, n), _rate(m, True),
          _count(m.final_stock, n), euros(m.final_inventory_value_cents, n), _count(m.outstanding_units, n),
          _count(m.outstanding_product_orders, n)) for name, n, m in rows),
    )
    return [*financials, "", *inventory]


def _recommendation(groups: list[RunGroup]) -> list[str]:
    ordered = sorted(groups, key=lambda group: (-group.shop.operating_result_cents, group.shop.units_lost, group.role))
    best = ordered[0]
    lines = [f"Use {RUN_LABELS[best.role].lower()} for this simulated shop and cost model."]
    for other in ordered[1:]:
        operating_delta = best.shop.operating_result_cents - other.shop.operating_result_cents
        lost_delta = best.shop.units_lost - other.shop.units_lost
        profit_change = f"{euros(operating_delta, best.count)} EUR higher" if operating_delta else "the same"
        if lost_delta:
            direction = "higher" if lost_delta > 0 else "lower"
            lost_change = f"{_count(abs(lost_delta), best.count)} units {direction}"
        else:
            lost_change = "the same"
        lines.append(
            f"Compared with {RUN_LABELS[other.role].lower()}, its mean operating result was {profit_change} "
            f"and mean lost sales were {lost_change} per run."
        )
    service_best = min(ordered, key=lambda group: group.shop.units_lost)
    if service_best.shop.units_lost < best.shop.units_lost:
        lines.append(
            f"If fulfilment is the priority, {RUN_LABELS[service_best.role].lower()} served "
            f"{_rate(service_best.shop, True)} of demand compared with {_rate(best.shop, True)} for the profit leader."
        )
    lines.extend([
        "Recommendation uses the highest evaluation mean operating result.",
        "Ties favour fewer lost units, then ascending role name.",
        "Differences use unrounded run averages.",
    ])
    return lines


def _tuning_report(
    config: Config, selected: FixedQuantity, selection: list[RunGroup], evaluation: list[RunGroup]
) -> list[str]:
    tuning = config.tuning
    assert tuning is not None
    ranked = sorted(selection, key=lambda group: (
        -group.shop.operating_result_cents, group.policy.threshold, asdict(group.policy)["quantity"]
    ))
    return [
        "POLICY TUNING  /  SELECTION",
        f"Compared {len(selection)} fixed-quantity settings on {tuning.selection_runs} demand replications per setting.",
        "The objective is the mean shop operating result. Ties favour lower threshold, then smaller order quantity.",
        f"Selected threshold {selected.threshold} and order quantity {selected.quantity}.",
        "",
        *table(
            ("Threshold", "Quantity", "Mean operating (EUR)", "Mean units lost", "Selected"),
            ((group.policy.threshold, asdict(group.policy)["quantity"],
              euros(group.shop.operating_result_cents, group.count),
              _count(group.shop.units_lost, group.count), "yes" if group.policy == selected else "")
             for group in ranked),
        ),
        "",
        "POLICY TUNING  /  EVALUATION",
        f"{tuning.evaluation_runs} fresh demand replications per policy. Money is in EUR and counts are per-run means.",
        "The fulfilment percentage divides all units sold by all demand for that policy.",
        "",
        *_shop_tables([(RUN_LABELS[group.role], group.count, group.shop) for group in evaluation]),
        "",
        "RECOMMENDATION",
        *_recommendation(evaluation),
        "",
        "Choosing the highest of several noisy scores can reward a candidate that got lucky.",
        "Fresh evaluation streams measure performance after the candidate selection is fixed.",
        f"Selection root seed {tuning.selection_seed}. Evaluation root seed {tuning.evaluation_seed}.",
    ]


def _report(
    config: Config, history: History, experiment: Experiment, saved: SavedExperiment,
    selection: list[RunGroup], evaluation: list[RunGroup],
) -> str:
    core = [run for run in experiment.runs if run.scenario == "core"]
    core_best = max(core, key=lambda run: run.results.shop.operating_result_cents)
    history_units = sum(row["units_sold"] for row in history.by_product)
    history_revenue = sum(row["revenue_cents"] for row in history.by_product)
    lines = [
        "SMALL BUSINESS INVENTORY AND PROFITABILITY SIMULATOR",
        "=" * 53,
        f"Experiment {saved.experiment_id}  |  {config.days} simulation days  |  {len(experiment.runs)} policy runs",
        "",
        "HISTORICAL SALES",
        f"{len(history.by_product)} products  |  {history.start} to {history.end}  |  {history_units} units sold",
        f"Historical revenue {euros(history_revenue)} EUR.",
        "",
        *ranking_table(history),
        "",
        "CORE COMPARISON  /  ONE SHARED DEMAND ARRAY",
        f"Fixed quantity orders {config.fixed_quantity} units below {config.fixed_threshold} units.",
        f"Order up to restores stock to {config.up_to_target} units below {config.up_to_threshold} units.",
        "All money values are in EUR.",
        "",
        *_shop_tables([(RUN_LABELS[run.role], 1, run.results.shop) for run in core]),
        "",
    ]
    if experiment.selected_policy is not None:
        lines.extend(_tuning_report(config, experiment.selected_policy, selection, evaluation))
    else:
        lines.extend([
            "RECOMMENDATION",
            f"{RUN_LABELS[core_best.role]} achieved the highest operating result in this core replication.",
            "Check additional demand streams before using the setting outside this experiment.",
        ])
    lines.extend([
        "",
        "MODELLING ASSUMPTIONS",
        "- Historical sales equal demand because the fictional shop had no historical stock shortages.",
        "- Each product uses its historical daily mean. Poisson draws produce integer counts that vary around that mean.",
        "- Day 1 starts with the catalogue stock and zero pending orders. A new order arrives the next morning.",
        "- Unmet demand is lost on the day. Holding cost applies to closing on-hand stock.",
        f"- Holding costs {euros(config.holding_cents)} EUR per unit per day. "
        f"Each positive product order costs {euros(config.order_cents)} EUR.",
        "- Final-day orders incur their fee and appear as outstanding orders. They arrive after the simulation horizon.",
        "- Cost of goods sold (COGS) covers units sold. Closing stock is valued at purchase cost and listed separately.",
        "",
        "LIMITATIONS",
        "- Constant, independent daily means omit seasonality, weekday effects and demand relationships between products.",
        "- A guaranteed one-day lead time omits supplier delays and order minimums.",
        "- The operating result omits overheads, purchase timing and other cash-flow effects.",
    ])
    if experiment.selected_policy is not None:
        lines.append(
            "- The tuned setting is the best of the tested grid on the selection streams. "
            "Evaluation remains subject to sampling variation."
        )
    lines.extend([
        "",
        "REPRODUCIBILITY",
        f"Base seed {config.seed}. NumPy {np.__version__} with default_rng (PCG64).",
        "Demand columns follow ascending product ID. Extension replications use SeedSequence child streams.",
        "The database stores the effective configuration and identifies each policy run and replication.",
        "See policy_comparison.csv for shop and product measures and daily_simulation.csv for stock movements.",
    ])
    return "\n".join(lines) + "\n"


def write_results(config: Config, history: History, experiment: Experiment, saved: SavedExperiment) -> None:
    """Write the history, daily, comparison and text reports for a completed experiment."""
    selection = experiment.groups("selection")
    evaluation = experiment.groups("evaluation")
    filenames = ("historical_summary.csv", "daily_simulation.csv", "policy_comparison.csv", "report.txt")
    with _stage(config.files.output_directory, filenames) as stage:
        _write_csv(stage / filenames[0], HISTORY_FIELDS, _history_rows(history))
        _write_csv(stage / filenames[1], DAILY_FIELDS, _daily_rows(config, experiment, saved))
        _write_csv(stage / filenames[2], COMPARISON_FIELDS, _comparison_rows(experiment, saved, selection + evaluation))
        (stage / filenames[3]).write_text(
            _report(config, history, experiment, saved, selection, evaluation), encoding="utf-8"
        )


def saved_run_table(rows: list[sqlite3.Row]) -> list[str]:
    """Show financial and stock outcomes of runs saved in SQLite."""
    return table(
        ("Experiment", "Run", "Scenario", "Rep", "Role", "Threshold", "Qty/target",
         "Seed", "Sold", "Lost", "Revenue (EUR)", "Operating (EUR)", "On hand", "Pending"),
        (
            (row["experiment_id"], row["run_id"], row["scenario"], row["replicate"], row["role"],
             row["threshold"], row["order_quantity_or_target"], row["seed"], row["units_sold"], row["units_lost"],
             euros(row["revenue_cents"]), euros(row["operating_result_cents"]), row["final_stock"],
             row["outstanding_units"])
            for row in rows
        ),
    )
