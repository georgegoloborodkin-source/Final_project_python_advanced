"""Compare default policies and choose a fixed-quantity setting to evaluate."""

from collections import namedtuple

import numpy as np

from .config import Config
from .policies import FixedQuantity, OrderUpTo
from .simulation import add_totals, generate_demand, simulate, zero_totals

DEFAULT_FIXED = "default_fixed_quantity"
DEFAULT_UP_TO = "default_order_up_to"
CANDIDATE = "candidate"
TUNED_FIXED = "tuned_fixed_quantity"

Run = namedtuple("Run", "scenario replicate role policy threshold amount seed results")
Experiment = namedtuple("Experiment", "runs selected_policy")
RunGroup = namedtuple("RunGroup", "run count by_product shop")


def _compare(config, products, demand, policies, scenario, replicate, seed):
    runs = []
    for role, policy in policies:
        result = simulate(products, demand, policy, config.holding_cents, config.order_cents)
        runs.append(Run(scenario, replicate, role, policy.name, policy.threshold, policy.amount, seed, result))
    return runs


def _run_phase(config, products, means, policies, scenario, seed, count):
    runs = []
    # Each child seed gives one new demand array, shared by the policies in that run.
    streams = np.random.SeedSequence(seed).spawn(count)
    for replicate, stream in enumerate(streams, start=1):
        demand = generate_demand(means, config.days, stream)
        runs.extend(_compare(config, products, demand, policies, scenario, replicate, seed))
    return runs


def run_experiment(config: Config, products: list | tuple, means: list | tuple) -> Experiment:
    """Test the defaults, pick a candidate on selection demand, then evaluate it."""
    defaults = [
        (DEFAULT_FIXED, FixedQuantity(config.fixed_threshold, config.fixed_quantity)),
        (DEFAULT_UP_TO, OrderUpTo(config.up_to_threshold, config.up_to_target)),
    ]
    demand = generate_demand(means, config.days, config.seed)
    runs = _compare(config, products, demand, defaults, "core", 1, config.seed)
    tuning = config.tuning
    if tuning is None:
        return Experiment(runs, None)

    candidates = []
    for threshold in tuning.thresholds:
        for quantity in tuning.quantities:
            candidates.append((CANDIDATE, FixedQuantity(threshold, quantity)))

    selection = _run_phase(
        config, products, means, candidates, "selection", tuning.selection_seed, tuning.selection_runs
    )
    scores = {}
    for run in selection:
        setting = (run.threshold, run.amount)
        scores[setting] = scores.get(setting, 0) + run.results.shop["operating_result_cents"]
    # Every setting has the same run count. The largest sum also has the largest mean.
    # Visit settings in order so a tie keeps the lower threshold and then quantity.
    selected = min(scores)
    for setting in sorted(scores):
        if scores[setting] > scores[selected]:
            selected = setting

    threshold, quantity = selected
    evaluation_policies = [(TUNED_FIXED, FixedQuantity(threshold, quantity))] + defaults
    evaluation = _run_phase(
        config, products, means, evaluation_policies, "evaluation", tuning.evaluation_seed, tuning.evaluation_runs
    )
    return Experiment(runs + selection + evaluation, selected)


def group_runs(runs: list, scenario: str) -> list:
    """Add up replications for each policy setting in one phase."""
    groups = {}
    for run in runs:
        if run.scenario == scenario:
            key = (run.role, run.threshold, run.amount)
            if key not in groups:
                groups[key] = []
            groups[key].append(run)

    summaries = []
    for group in groups.values():
        first = group[0]
        by_product = {product_id: zero_totals() for product_id in first.results.by_product}
        shop = zero_totals()
        for run in group:
            for product_id, totals in run.results.by_product.items():
                add_totals(by_product[product_id], totals)
            add_totals(shop, run.results.shop)
        summaries.append(RunGroup(first, len(group), by_product, shop))
    return summaries


def is_selected(run: Run, selected: tuple | None) -> bool:
    """Identify the winning candidate and its evaluation runs."""
    return run.role in (CANDIDATE, TUNED_FIXED) and (run.threshold, run.amount) == selected
