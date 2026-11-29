from contextlib import closing, redirect_stderr, redirect_stdout
import csv
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from inventory.cli import main
from inventory.config import load_config
from inventory.database import connect
from tests.fixtures import SAMPLE_CONFIG, write_config, write_sample


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def command(self, config: Path, *args: str) -> tuple[int, str]:
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            status = main(["--config", str(config), *args])
        return status, output.getvalue()

    def test_runs_full_cli_workflow_and_exports_product_and_shop_rows(self):
        write_sample(self.root)
        text = SAMPLE_CONFIG.replace("days = 60", "days = 3").replace(
            "selection_runs = 20", "selection_runs = 2"
        ).replace("evaluation_runs = 20", "evaluation_runs = 2")
        file = write_config(self.root, text)
        for command in (("init",), ("import",), ("history", "--start", "2026-01-01", "--end", "2026-01-03"),
                        ("run", "--top", "2"), ("runs", "--experiment", "1", "--limit", "3")):
            with self.subTest(command=command):
                status, output = self.command(file, *command)
                self.assertEqual(status, 0, output)
        config = load_config(file)
        output = config.files.output_directory
        with (output / "historical_summary.csv").open(encoding="utf-8", newline="") as handle:
            ranking = [row for row in csv.DictReader(handle) if row["summary"] == "best_seller"]
        self.assertEqual([row["product_id"] for row in ranking], ["A", "B"])
        self.assertIn("PASSED", (output / "validation_report.txt").read_text(encoding="utf-8"))
        self.assertIn("fresh demand replications", (output / "report.txt").read_text(encoding="utf-8"))
        with (output / "policy_comparison.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        evaluation = [row for row in rows if row["scenario"] == "evaluation" and row["aggregation"] == "mean"]
        self.assertEqual({row["scope"] for row in evaluation}, {"shop", "product"})
        self.assertEqual({row["replications"] for row in evaluation}, {"2"})
        self.assertEqual(sum(row["selected"] == "1" for row in evaluation), 3)
        with (output / "daily_simulation.csv").open(encoding="utf-8", newline="") as handle:
            daily = list(csv.DictReader(handle))
        self.assertEqual(len(daily), (2 + 9 * 2 + 3 * 2) * 3 * 2)
        self.assertTrue(all(row["outstanding_units"] == "0" for row in daily if row["day"] != "3"))
        with closing(connect(config.files.database)) as connection:
            settings = json.loads(connection.execute("SELECT effective_config_json FROM experiments").fetchone()[0])
            self.assertEqual(settings["days"], 3)
            self.assertEqual(settings["tuning"]["evaluation_seed"], 41001)

    def test_invalid_configuration_writes_report_and_prevents_simulation(self):
        file = write_config(self.root, SAMPLE_CONFIG.replace("days = 60", "days = 0"))
        status, output = self.command(file, "run")
        self.assertEqual(status, 2)
        self.assertIn("simulation.days", output)
        report = self.root / "results" / "policy_tuning" / "validation_report.txt"
        self.assertIn("FAILED", report.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "working" / "inventory.sqlite").exists())

    def test_incomplete_history_writes_file_and_line_details_before_simulation(self):
        _, sales = write_sample(self.root)
        original = sales.read_text(encoding="utf-8")
        sales.write_text(original.replace("2026-01-01,A,2", "2026-01-01,A,-1"), encoding="utf-8")
        file = write_config(self.root)
        status, _ = self.command(file, "run")
        self.assertEqual(status, 2)
        config = load_config(file)
        report = (config.files.output_directory / "validation_report.txt").read_text(encoding="utf-8")
        self.assertIn("historical_sales.csv:2", report)
        self.assertIn("first missing 2026-01-01", report)
        self.assertFalse(config.files.database.exists())
        self.assertFalse((config.files.output_directory / "daily_simulation.csv").exists())

    def test_zero_activity_exports_blank_fulfilment_rate(self):
        write_sample(self.root, all_zero=True)
        text = SAMPLE_CONFIG.partition("[policy_tuning]")[0]
        text = text.replace('selected = "policy_tuning"', 'selected = ""').replace("days = 60", "days = 1")
        file = write_config(self.root, text.replace("threshold = 20", "threshold = 0"))
        status, output = self.command(file, "run")
        self.assertEqual(status, 0, output)
        directory = load_config(file).files.output_directory
        with (directory / "policy_comparison.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual((row["demand"], row["units_sold"], row["fulfilment_rate"]), ("0", "0", ""))
        self.assertIn("N/A", (directory / "report.txt").read_text(encoding="utf-8"))
