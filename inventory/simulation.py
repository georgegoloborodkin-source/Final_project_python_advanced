"""Generate demand and simulate stock, orders, and profit one day at a time."""

from collections import namedtuple

import numpy as np

from .policies import ReplenishmentPolicy

DailyResult = namedtuple(
    "DailyResult",
    "day product_id stock_before_arrival units_received demand units_sold ending_stock "
    "units_ordered revenue_cents cost_of_goods_sold_cents holding_cost_cents ordering_cost_cents",
)
Simulation = namedtuple("Simulation", "daily by_product shop")

# The keys are the same for a product, the whole shop, or a group of runs.
TOTAL_FIELDS = (
    "demand", "units_sold", "units_lost", "revenue_cents", "cost_of_goods_sold_cents",
    "gross_profit_cents", "holding_cost_cents", "ordering_cost_cents", "operating_result_cents",
    "final_stock", "final_inventory_value_cents", "outstanding_units", "outstanding_product_orders",
)


def zero_totals() -> dict:
    """Make a fresh dictionary for stock and financial totals."""
    return dict.fromkeys(TOTAL_FIELDS, 0)


def add_totals(total: dict, amounts: dict) -> None:
    """Add one product's or run's totals into a larger total."""
    for field in TOTAL_FIELDS:
        total[field] += amounts[field]


def generate_demand(means: list | tuple, days: int, seed: int | np.random.SeedSequence) -> np.ndarray:
    """Draw Poisson counts with one row per day and one column per product."""
    generator = np.random.default_rng(seed)
    demand = generator.poisson(means, size=(days, len(means)))
    demand.setflags(write=False)
    return demand


def simulate(
    products: list | tuple, demand: np.ndarray, policy: ReplenishmentPolicy,
    holding_cents: int, order_cents: int,
) -> Simulation:
    """Apply the policy to the given demand and return daily and total results."""
    if not products or demand.ndim != 2 or demand.shape[1] != len(products) or len(demand) == 0:
        raise ValueError("demand needs at least one day and one column per product")
    if demand.dtype.kind not in ("i", "u") or np.any(demand < 0):
        raise ValueError("demand must contain non-negative integers")

    stock = [product.initial_stock for product in products]
    pending = [0] * len(products)
    daily = []
    by_product = {product.product_id: zero_totals() for product in products}

    for day, counts in enumerate(demand, start=1):
        for index, product in enumerate(products):
            # An order from yesterday is available before today's sales.
            before = stock[index]
            received = pending[index]
            available = before + received
            requested = int(counts[index])
            sold = min(requested, available)
            closing = available - sold

            revenue = sold * product.selling_price_cents
            cost = sold * product.purchase_cost_cents
            holding = closing * holding_cents
            ordered = policy.order(closing)
            ordering = order_cents if ordered > 0 else 0

            daily.append(DailyResult(
                day, product.product_id, before, received, requested, sold, closing,
                ordered, revenue, cost, holding, ordering,
            ))
            totals = by_product[product.product_id]
            totals["demand"] += requested
            totals["units_sold"] += sold
            totals["units_lost"] += requested - sold
            totals["revenue_cents"] += revenue
            totals["cost_of_goods_sold_cents"] += cost
            totals["gross_profit_cents"] += revenue - cost
            totals["holding_cost_cents"] += holding
            totals["ordering_cost_cents"] += ordering
            totals["operating_result_cents"] += revenue - cost - holding - ordering

            stock[index] = closing
            pending[index] = ordered

    shop = zero_totals()
    for index, product in enumerate(products):
        totals = by_product[product.product_id]
        totals["final_stock"] = stock[index]
        totals["final_inventory_value_cents"] = stock[index] * product.purchase_cost_cents
        totals["outstanding_units"] = pending[index]
        totals["outstanding_product_orders"] = int(pending[index] > 0)
        add_totals(shop, totals)
    return Simulation(daily, by_product, shop)
