import tempfile
from pathlib import Path
import unittest

from inventory.config import ConfigError, effective_settings, load_config
from tests.fixtures import SAMPLE_CONFIG, write_config


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_resolves_paths_and_round_trips_effective_settings(self):
        config = load_config(write_config(self.root))
        self.assertEqual(config.files.products, self.root / "data" / "products.csv")
        self.assertEqual(config.files.database, self.root / "working" / "inventory.sqlite")
        self.assertEqual(config.holding_cents, 2)
        self.assertEqual(config.order_cents, 100)
        self.assertEqual(effective_settings(config)["seed"], 2026)
        self.assertEqual(effective_settings(config)["tuning"]["evaluation_seed"], 41001)

    def test_rejects_invalid_config_keys_and_values(self):
        cases = [
            ("days = 60", "days = 0", "simulation.days"),
            ("days = 60", "days = true", "simulation.days"),
            ("days = 60", "duration = 60", "missing key"),
            ("days = 60", "days = 60\nignored = 1", "unknown key"),
            ("seed = 2026", "seed = -1", "simulation.seed"),
            ('model = "poisson"', 'model = "normal"', "demand.model"),
            ("= 0.02", "= -0.02", "holding_per_unit_per_day"),
            ("= 0.02", "= 0.002", "whole cents"),
            ("= 0.02", "= nan", "finite"),
            ("quantity = 40", "quantity = 0", "fixed_quantity.quantity"),
            ("target = 60", "target = 19", "order_up_to.target"),
            ('selected = "policy_tuning"', 'selected = "storage"', "extension.selected"),
            ("thresholds = [10, 20, 30]", "thresholds = [10, 10]", "distinct"),
            ("quantities = [20, 40, 60]", "quantities = []", "non-empty"),
            ("selection_runs = 20", "selection_runs = 51", "selection_runs"),
            ("evaluation_runs = 20", "evaluation_runs = 0", "evaluation_runs"),
            ("evaluation_seed = 41001", "evaluation_seed = 31001", "must differ"),
        ]
        for before, after, error in cases:
            with self.subTest(after=after), self.assertRaisesRegex(ConfigError, error):
                load_config(write_config(self.root, SAMPLE_CONFIG.replace(before, after)))

    def test_enforces_grid_limit_and_accepts_boundary(self):
        quantities = ", ".join(map(str, range(1, 13)))
        at_limit = SAMPLE_CONFIG.replace("[20, 40, 60]", f"[{quantities}]").replace(
            "evaluation_runs = 20", "evaluation_runs = 50"
        )
        tuning = load_config(write_config(self.root, at_limit)).tuning
        self.assertEqual(len(tuning.thresholds) * len(tuning.quantities), 36)
        self.assertEqual(tuning.evaluation_runs, 50)
        with self.assertRaisesRegex(ConfigError, "at most 36"):
            load_config(write_config(self.root, at_limit.replace(f"[{quantities}]", f"[{quantities}, 13]")))

    def test_invalid_output_path_preserves_input(self):
        source = SAMPLE_CONFIG.replace("../data/products.csv", "validation_report.txt").replace(
            "../results/policy_tuning", "."
        )
        with self.assertRaisesRegex(ConfigError, "overlaps") as outcome:
            load_config(write_config(self.root, source))
        self.assertEqual(outcome.exception.report_directory, self.root / "config" / "validation")
