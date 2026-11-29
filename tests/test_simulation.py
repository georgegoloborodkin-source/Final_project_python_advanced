import unittest

import numpy as np

from inventory.config import Tuning, load_config
from inventory.experiment import DEFAULT_FIXED, DEFAULT_UP_TO, TUNED_FIXED, group_runs, run_experiment
from inventory.policies import FixedQuantity, OrderUpTo
from inventory.simulation import generate_demand, simulate
from inventory.validation import Product
from tests.fixtures import PROJECT


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.product = Product("A", "Notebook", "Stationery", 100, 250, 3)

    def test_hand_calculated_stock_and_profit(self):
        demand = np.array([[2], [7], [0], [3], [4]])
        result = simulate([self.product], demand, FixedQuantity(2, 4), holding_cents=10, order_cents=50)
        days = result.daily
        self.assertEqual([row.stock_before_arrival for row in days], [3, 1, 0, 4, 1])
        self.assertEqual([row.units_received for row in days], [0, 4, 4, 0, 4])
        self.assertEqual([row.units_sold for row in days], [2, 5, 0, 3, 4])
        self.assertEqual([row.demand - row.units_sold for row in days], [0, 2, 0, 0, 0])
        self.assertEqual([row.ending_stock for row in days], [1, 0, 4, 1, 1])
        self.assertEqual([row.units_ordered for row in days], [4, 4, 0, 4, 4])
        for row in days:
            self.assertGreaterEqual(row.ending_stock, 0)
            self.assertEqual(row.stock_before_arrival + row.units_received, row.units_sold + row.ending_stock)
        totals = result.shop
        self.assertEqual(totals["demand"], 16)
        self.assertEqual(totals["units_sold"], 14)
        self.assertEqual(totals["units_lost"], 2)
        self.assertEqual(totals["units_sold"] / totals["demand"], 0.875)
        self.assertEqual(totals["revenue_cents"], 3500)
        self.assertEqual(totals["cost_of_goods_sold_cents"], 1400)
        self.assertEqual(totals["gross_profit_cents"], 2100)
        self.assertEqual(totals["holding_cost_cents"], 70)
        self.assertEqual(totals["ordering_cost_cents"], 200)
        self.assertEqual(totals["operating_result_cents"], 1830)
        self.assertEqual(totals["final_stock"], 1)
        self.assertEqual(totals["final_inventory_value_cents"], 100)
        self.assertEqual(totals["outstanding_units"], 4)
        self.assertEqual(totals["outstanding_product_orders"], 1)
        self.assertEqual(result.by_product["A"], totals)

    def test_threshold_is_strict_and_target_is_respected(self):
        for policy in (FixedQuantity(2, 4), OrderUpTo(2, 5)):
            self.assertEqual(policy.order(2), 0)
            self.assertEqual(policy.order(1), 4)
        self.assertEqual(OrderUpTo(2, 5).order(0), 5)

    def test_fixed_charge_per_product_and_final_day_pending(self):
        second = self.product._replace(product_id="B")
        result = simulate([self.product, second], np.array([[3, 3]]), OrderUpTo(1, 2), 0, 25)
        self.assertEqual(result.shop["ordering_cost_cents"], 50)
        self.assertEqual(result.shop["outstanding_product_orders"], 2)
        self.assertEqual(result.shop["outstanding_units"], 4)
        self.assertEqual(result.shop["final_stock"], 0)

    def test_zero_demand_and_zero_orders_are_valid(self):
        product = self.product._replace(initial_stock=0)
        result = simulate([product], np.zeros((3, 1), dtype=int), OrderUpTo(0, 0), 10, 50)
        self.assertEqual(result.shop["demand"], 0)
        self.assertEqual(result.shop["units_sold"], 0)
        self.assertEqual(result.shop["operating_result_cents"], 0)
        self.assertEqual(result.shop["outstanding_units"], 0)

    def test_poisson_array_matches_seed_and_product_order(self):
        demand = generate_demand([0.0, 10.0], 20, 2026)
        self.assertEqual(demand.shape, (20, 2))
        self.assertTrue(np.issubdtype(demand.dtype, np.integer))
        self.assertFalse(demand.flags.writeable)
        self.assertTrue(np.all(demand[:, 0] == 0))
        self.assertTrue(np.all(demand >= 0))
        np.testing.assert_array_equal(demand, generate_demand([0.0, 10.0], 20, 2026))

    def test_tuning_uses_paired_nonidentical_replications_and_fresh_evaluation(self):
        config = load_config(PROJECT / "config" / "project.toml")._replace(
            days=12, tuning=Tuning((0, 4), (3, 6), 2, 2, 31001, 41001),
        )
        experiment = run_experiment(config, [self.product], [5.0])
        self.assertEqual(len(experiment.runs), 2 + 4 * 2 + 3 * 2)
        streams = {}
        for run in experiment.runs:
            series = tuple(row.demand for row in run.results.daily)
            self.assertEqual(series, streams.setdefault((run.scenario, run.replicate), series))
        self.assertEqual(len(set(streams.values())), 5)
        self.assertEqual(experiment, run_experiment(config, [self.product], [5.0]))
        self.assertEqual(
            {group.run.role for group in group_runs(experiment.runs, "evaluation")}, {DEFAULT_FIXED, DEFAULT_UP_TO, TUNED_FIXED}
        )
        scores = group_runs(experiment.runs, "selection")
        self.assertEqual(
            next(group.shop["operating_result_cents"] for group in scores
                 if (group.run.threshold, group.run.amount) == experiment.selected_policy),
            max(group.shop["operating_result_cents"] for group in scores),
        )

    def test_tuning_tie_break_and_one_replication_boundary(self):
        config = load_config(PROJECT / "config" / "project.toml")._replace(
            days=1, tuning=Tuning((0, 1), (1, 2), 1, 1, 31001, 41001),
        )
        experiment = run_experiment(config, [self.product], [0.0])
        self.assertEqual(experiment.selected_policy, (0, 1))
        self.assertEqual(len(experiment.runs), 9)
