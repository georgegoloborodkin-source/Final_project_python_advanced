"""Generate demand with NumPy and run the daily inventory model."""

from dataclasses import dataclass
from typing import Iterable, Sequence

import numpy as np
from numpy.typing import NDArray

from .policies import ReplenishmentPolicy
from .validation import Product


@dataclass(frozen=True, slots=True)
class DailyResult:
    """Stock movements and financial results for one product on one day."""

    day: int
    product_id: str
    stock_before_arrival: int
    units_received: int
    demand: int
    units_sold: int
    ending_stock: int
    units_ordered: int
    revenue_cents: int
    cost_of_goods_sold_cents: int
    holding_cost_cents: int
    ordering_cost_cents: int

    @property
    def units_lost(self) -> int:
        """Demand that could not be served that day."""
        return self.demand - self.units_sold

    @property
    def gross_profit_cents(self) -> int:
        """Revenue minus the purchase cost of units sold."""
        return self.revenue_cents - self.cost_of_goods_sold_cents

    @property
    def operating_result_cents(self) -> int:
        """Gross profit after holding and fixed ordering charges."""
        return self.gross_profit_cents - self.holding_cost_cents - self.ordering_cost_cents


@dataclass(frozen=True, slots=True)
class Measures:
    """Additive stock and financial totals for a product, shop or run group."""

    demand: int
    units_sold: int
    revenue_cents: int
    cost_of_goods_sold_cents: int
    holding_cost_cents: int
    ordering_cost_cents: int
    final_stock: int
    final_inventory_value_cents: int
    outstanding_units: int
    outstanding_product_orders: int

    @property
    def units_lost(self) -> int:
        """Unmet demand in units."""
        return self.demand - self.units_sold

    @property
    def gross_profit_cents(self) -> int:
        """Revenue minus cost of goods sold."""
        return self.revenue_cents - self.cost_of_goods_sold_cents

    @property
    def operating_result_cents(self) -> int:
        """Gross profit minus holding and ordering costs."""
        return self.gross_profit_cents - self.holding_cost_cents - self.ordering_cost_cents

    @classmethod
    def from_days(cls, days: list[DailyResult], unit_cost: int) -> "Measures":
        """Summarise one product and take inventory from the final day only."""
        last_day = days[-1]
        return cls(
            sum(row.demand for row in days),
            sum(row.units_sold for row in days),
            sum(row.revenue_cents for row in days),
            sum(row.cost_of_goods_sold_cents for row in days),
            sum(row.holding_cost_cents for row in days),
            sum(row.ordering_cost_cents for row in days),
            last_day.ending_stock,
            last_day.ending_stock * unit_cost,
            last_day.units_ordered,
            int(last_day.units_ordered > 0),
        )

    @classmethod
    def combine(cls, measures: Iterable["Measures"]) -> "Measures":
        """Sum additive fields across products or replications."""
        rows = tuple(measures)
        return cls(
            sum(row.demand for row in rows),
            sum(row.units_sold for row in rows),
            sum(row.revenue_cents for row in rows),
            sum(row.cost_of_goods_sold_cents for row in rows),
            sum(row.holding_cost_cents for row in rows),
            sum(row.ordering_cost_cents for row in rows),
            sum(row.final_stock for row in rows),
            sum(row.final_inventory_value_cents for row in rows),
            sum(row.outstanding_units for row in rows),
            sum(row.outstanding_product_orders for row in rows),
        )


@dataclass(frozen=True, slots=True)
class Simulation:
    """Daily results and final summaries from one policy run."""

    daily: list[DailyResult]
    by_product: dict[str, Measures]
    shop: Measures


def generate_demand(
    means: Sequence[float], days: int, seed: int | np.random.SeedSequence
) -> NDArray[np.int64]:
    """Draw a read-only day-by-product array from independent Poisson distributions."""
    rng = np.random.default_rng(seed)
    daily_means = np.asarray(means, dtype=np.float64)
    demand = rng.poisson(lam=daily_means, size=(days, len(daily_means)))
    # Every policy in a replication receives this exact array.
    demand.setflags(write=False)
    return demand


def simulate(
    products: Sequence[Product],
    demand: NDArray[np.int64],
    policy: ReplenishmentPolicy,
    holding_cents: int,
    order_cents: int,
) -> Simulation:
    """Apply the same daily event order to every product and policy."""
    if not products or demand.ndim != 2 or demand.shape[1] != len(products) or len(demand) == 0:
        raise ValueError("demand must have at least one day and exactly one column per product")
    if demand.dtype.kind not in ("i", "u") or np.any(demand < 0):
        raise ValueError("demand must contain non-negative integer counts")

    on_hand = [product.initial_stock for product in products]
    pending = [0] * len(products)
    daily: list[DailyResult] = []
    product_days: dict[str, list[DailyResult]] = {product.product_id: [] for product in products}
    for day, daily_demand in enumerate(demand, start=1):
        for column, (product, count) in enumerate(zip(products, daily_demand)):
            # A new order is written only after today's demand and holding charge.
            available = on_hand[column] + pending[column]
            requested = int(count)
            sold = min(available, requested)
            closing = available - sold
            holding_cost = closing * holding_cents
            ordered = policy.order(closing)
            row = DailyResult(
                day, product.product_id, on_hand[column], pending[column], requested, sold,
                closing, ordered, sold * product.selling_price_cents,
                sold * product.purchase_cost_cents, holding_cost, order_cents if ordered else 0,
            )
            daily.append(row)
            product_days[product.product_id].append(row)
            on_hand[column] = closing
            pending[column] = ordered
    summaries = {
        product.product_id: Measures.from_days(product_days[product.product_id], product.purchase_cost_cents)
        for product in products
    }
    return Simulation(daily, summaries, Measures.combine(summaries.values()))
