import csv
from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import sqlite3
import tempfile
import unittest

from inventory.config import load_config
from inventory.database import connect, historical_summaries, import_dataset, initialise, record_experiment, saved_runs
from inventory.experiment import run_experiment
from inventory.money import euros
from inventory.validation import ValidationError, read_dataset
from tests.fixtures import PROJECT, write_sample


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "db.sqlite"

    def test_supplied_historical_answers_and_category_join(self):
        dataset = read_dataset(PROJECT / "data" / "products.csv", PROJECT / "data" / "historical_sales.csv")
        with closing(connect(self.db)) as connection:
            initialise(connection)
            with connection:
                import_dataset(connection, dataset)
                history = historical_summaries(connection)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM historical_sales").fetchone()[0], 720)
        with (PROJECT / "tests" / "expected_historical_by_product.csv").open(encoding="utf-8", newline="") as handle:
            expected = list(csv.DictReader(handle))
        self.assertEqual(len(expected), len(history.by_product))
        for check, row in zip(expected, history.by_product, strict=True):
            self.assertEqual(row["product_id"], check["product_id"])
            self.assertEqual(row["days"], int(check["days"]))
            self.assertEqual(row["units_sold"], int(check["units_sold"]))
            self.assertAlmostEqual(row["mean_daily_units"], float(check["mean_daily_units"]), delta=1e-8)
            self.assertEqual(Decimal(euros(row["revenue_cents"])), Decimal(check["revenue"]))
            self.assertEqual(Decimal(euros(row["cost_of_goods_sold_cents"])), Decimal(check["cost_of_goods_sold"]))
            self.assertEqual(
                Decimal(euros(row["revenue_cents"] - row["cost_of_goods_sold_cents"])),
                Decimal(check["gross_profit"]),
            )
        self.assertEqual(
            {row["category"]: row["revenue_cents"] for row in history.by_category},
            {"Stationery": 345250, "Office": 199610, "Accessories": 269700},
        )
        self.assertEqual(history.best_sellers[0]["product_id"], "P002")

    def test_ranking_filters_range_and_allows_empty_result(self):
        dataset = read_dataset(*write_sample(self.root))
        with closing(connect(self.db)) as connection:
            initialise(connection)
            with connection:
                import_dataset(connection, dataset)
            history = historical_summaries(connection, date(2026, 1, 3), date(2026, 1, 3), 1)
            self.assertEqual(len(history.best_sellers), 1)
            self.assertEqual(history.best_sellers[0]["product_id"], "A")  # Tied on units.
            self.assertEqual(history.best_sellers[0]["units_sold"], 2)
            self.assertEqual(history.best_sellers[0]["days"], 1)
            self.assertEqual(history.by_product[0]["units_sold"], 60)
            self.assertEqual(historical_summaries(connection, date(2027, 1, 1), date(2027, 1, 2)).best_sellers, [])

    def test_repeat_imports_keep_row_count_and_totals(self):
        dataset = read_dataset(*write_sample(self.root))
        with closing(connect(self.db)) as connection:
            initialise(connection)
            with connection:
                first = import_dataset(connection, dataset)
            self.assertEqual(first.sales_added, 60)
            first_totals = historical_summaries(connection).by_product
            with connection:
                repeat = import_dataset(connection, dataset)
            self.assertEqual((repeat.products_added, repeat.products_unchanged), (0, 2))
            self.assertEqual((repeat.sales_added, repeat.sales_unchanged), (0, 60))
            self.assertEqual(historical_summaries(connection).by_product, first_totals)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM historical_sales").fetchone()[0], 60)

    def test_rejects_changed_records_and_allows_valid_extension(self):
        products, sales = write_sample(self.root)
        dataset = read_dataset(products, sales)
        with closing(connect(self.db)) as connection:
            initialise(connection)
            with connection:
                import_dataset(connection, dataset)
            original = sales.read_text(encoding="utf-8")
            sales.write_text(original.replace("2026-01-01,A,2", "2026-01-01,A,99"), encoding="utf-8")
            with self.assertRaisesRegex(ValidationError, "2026-01-01 has 2 units"):
                with connection:
                    import_dataset(connection, read_dataset(products, sales))
            self.assertEqual(connection.execute("SELECT SUM(units_sold) FROM historical_sales").fetchone()[0], 90)
            sales.write_text(original + "2026-01-31,A,0\n2026-01-31,B,0\n", encoding="utf-8")
            with connection:
                counts = import_dataset(connection, read_dataset(products, sales))
            self.assertEqual(counts.sales_added, 2)
            self.assertEqual(historical_summaries(connection).end, date(2026, 1, 31))
            sales.write_text(original, encoding="utf-8")
            with self.assertRaisesRegex(ValidationError, "is missing"):
                with connection:
                    import_dataset(connection, read_dataset(products, sales))

    def test_record_experiment_is_atomic_and_summary_is_sql(self):
        dataset = read_dataset(*write_sample(self.root))
        config = load_config(PROJECT / "config" / "project.toml")._replace(days=4, extension="", tuning=None)
        experiment = run_experiment(config, dataset.products, [2.0, 1.0])
        first, second = experiment.runs
        daily = [second.results.daily[0]._replace(units_sold=-1), *second.results.daily[1:]]
        bad_run = second._replace(results=second.results._replace(daily=daily))
        broken = experiment._replace(runs=[first, bad_run])
        with closing(connect(self.db)) as connection:
            initialise(connection)
            with connection:
                import_dataset(connection, dataset)
            with self.assertRaises(sqlite3.IntegrityError):
                record_experiment(connection, config, dataset, broken)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM experiments").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM daily_simulation_results").fetchone()[0], 0)
            saved = record_experiment(connection, config, dataset, experiment)
            newer = record_experiment(connection, config, dataset, experiment)
            self.assertNotEqual(newer.experiment_id, saved.experiment_id)
            rows = saved_runs(connection, saved.experiment_id, 2)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["run_id"], saved.run_ids[-1])
            self.assertEqual(rows[0]["operating_result_cents"], second.results.shop["operating_result_cents"])
            self.assertEqual(rows[0]["outstanding_units"], second.results.shop["outstanding_units"])
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
