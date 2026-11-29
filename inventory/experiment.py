"""Run the compulsory comparison and the optional policy-tuning experiment."""

from dataclasses import dataclass
from itertools import product
from typing import Sequence

import numpy as np
from numpy.typing import NDArray

from .config import Config
from .policies import FixedQuantity, OrderUpTo, ReplenishmentPolicy
from .simulation import Measures, Simulation, generate_demand, simulate
from .validation import Product

DEFAULT_FIXED = "default_fixed_quantity"
DEFAULT_UP_TO = "default_order_up_to"
CANDIDATE = "candidate"
TUNED_FIXED = "tuned_fixed_quantity"


@dataclass(frozen=True, slots=True)
class Run:
    """One policy applied to one demand replication with a known root seed."""

    scenario: str
    replicate: int
    role: str
    policy: ReplenishmentPolicy
    seed: int
    results: Simulation


@dataclass(frozen=True, slots=True)
class RunGroup:
    """Results pooled across replications with the same policy and scenario."""

    scenario: str
    role: str
    policy: ReplenishmentPolicy
    seed: int
    count: int
    by_product: dict[str, Measures]
    shop: Measures


@dataclass(frozen=True, slots=True)
class Experiment:
    """All core, selection and evaluation runs and the candidate selected."""

    runs: list[Run]
    selected_policy: FixedQuantity | None

    def groups(self, scenario: str) -> list[RunGroup]:
        """Pool additive measures across replications for an extension phase."""
        groups: dict[tuple[str, ReplenishmentPolicy], list[Run]] = {}
        for run in self.runs:
            if run.scenario == scenario:
                groups.setdefault((run.role, run.policy), []).append(run)
        return [
            RunGroup(
                scenario, role, policy, runs[0].seed, len(runs),
                {
                    product_id: Measures.combine(run.results.by_product[product_id] for run in runs)
                    for product_id in runs[0].results.by_product
                },
                Measures.combine(run.results.shop for run in runs),
            )
            for (role, policy), runs in groups.items()
        ]


def _compare(
    config: Config,
    products: Sequence[Product],
    demand: NDArray[np.int64],
    policies: Sequence[tuple[str, ReplenishmentPolicy]],
    scenario: str,
    replicate: int,
    seed: int,
) -> list[Run]:
    return [
        Run(
            scenario, replicate, role, policy, seed,
            simulate(products, demand, policy, config.holding_cents, config.order_cents),
        )
        for role, policy in policies
    ]


def run_experiment(config: Config, products: Sequence[Product], means: Sequence[float]) -> Experiment:
    """Share one demand array per replication and reserve fresh streams for evaluation."""
    defaults = (
        (DEFAULT_FIXED, FixedQuantity(config.fixed_threshold, config.fixed_quantity)),
        (DEFAULT_UP_TO, OrderUpTo(config.up_to_threshold, config.up_to_target)),
    )
    core_demand = generate_demand(means, config.days, config.seed)
    runs = _compare(config, products, core_demand, defaults, "core", 1, config.seed)
    tuning = config.tuning
    if tuning is None:
        return Experiment(runs, None)

    candidates = [FixedQuantity(t, q) for t, q in product(tuning.thresholds, tuning.quantities)]
    scores = dict.fromkeys(candidates, 0)
    candidate_policies = [(CANDIDATE, policy) for policy in candidates]
    selection_streams = np.random.SeedSequence(tuning.selection_seed).spawn(tuning.selection_runs)
    for replicate, stream in enumerate(selection_streams, start=1):
        demand = generate_demand(means, config.days, stream)
        selection = _compare(config, products, demand, candidate_policies, "selection", replicate, tuning.selection_seed)
        for policy, run in zip(candidates, selection):
            scores[policy] += run.results.shop.operating_result_cents
        runs.extend(selection)

    # All candidates have the same number of runs, so comparing sums is exact.
    selected = min(candidates, key=lambda policy: (-scores[policy], policy.threshold, policy.quantity))
    evaluation_policies = [(TUNED_FIXED, selected), *defaults]
    evaluation_streams = np.random.SeedSequence(tuning.evaluation_seed).spawn(tuning.evaluation_runs)
    for replicate, stream in enumerate(evaluation_streams, start=1):
        demand = generate_demand(means, config.days, stream)
        runs.extend(
            _compare(config, products, demand, evaluation_policies, "evaluation", replicate, tuning.evaluation_seed)
        )
    return Experiment(runs, selected)
