from pathlib import Path
import tempfile
import unittest

from inventory.validation import ValidationError, read_dataset
from tests.fixtures import write_sample


class DataValidationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.products, self.sales = write_sample(Path(temp.name))

    def test_accepts_exactly_thirty_days_including_zeros(self):
        dataset = read_dataset(self.products, self.sales)
        self.assertEqual(len(dataset.sales), 60)
        self.assertEqual((dataset.end_date - dataset.start_date).days, 29)
        self.assertIn(0, dataset.sales.values())

    def test_rejects_malformed_and_inconsistent_sales_with_locations(self):
        original = self.sales.read_text(encoding="utf-8")
        first = "2026-01-01,A,2\n"
        cases = [
            (first, "2026-01-01,A,-1\n", "historical_sales.csv:2: units_sold"),
            (first, "2026-01-01,A,1.25\n", "non-negative integer"),
            (first, "2026-02-30,A,2\n", "invalid calendar date"),
            (first, "20260101,A,2\n", "expected YYYY-MM-DD"),
            (first, "2026-01-01,Z,2\n", "unknown product_id"),
            (first, "2026-01-01,A,2,extra\n", "expected 3 fields"),
            (first, "", "first missing 2026-01-01"),
        ]
        for before, after, error in cases:
            with self.subTest(after=after):
                self.sales.write_text(original.replace(before, after, 1), encoding="utf-8")
                with self.assertRaisesRegex(ValidationError, error):
                    read_dataset(self.products, self.sales)
        self.sales.write_text(original + first, encoding="utf-8")
        with self.assertRaisesRegex(ValidationError, "duplicate product-date pair A on 2026-01-01"):
            read_dataset(self.products, self.sales)

    def test_requires_a_consecutive_shared_window(self):
        rows = self.sales.read_text(encoding="utf-8").splitlines()
        expected = [
            ([line for line in rows if not line.startswith("2026-01-10")], "first missing 2026-01-10"),
            ([line for line in rows if not line.startswith("2026-01-30")], "at least 30 consecutive days"),
            ([line for line in rows if ",B," not in line], "B is missing 30"),
            (rows[:1], "no valid historical sales rows"),
        ]
        for subset, error in expected:
            with self.subTest(error=error):
                self.sales.write_text("\n".join(subset) + "\n", encoding="utf-8")
                with self.assertRaisesRegex(ValidationError, error):
                    read_dataset(self.products, self.sales)

    def test_rejects_invalid_catalogue(self):
        original = self.products.read_text(encoding="utf-8")
        for changed, message in [
            (original.replace("1.25", "0"), "products.csv:2: purchase_cost must be positive"),
            (original.replace("2.50", "2.555"), "at most two decimals"),
            (original.replace("B,Folder", "A,Folder"), "duplicate product_id"),
            (original.replace(",3\n", ",-3\n"), "initial_stock"),
            (original.replace("product_id,name", "id,name"), "expected CSV header"),
        ]:
            with self.subTest(message=message):
                self.products.write_text(changed, encoding="utf-8")
                with self.assertRaisesRegex(ValidationError, message):
                    read_dataset(self.products, self.sales)
