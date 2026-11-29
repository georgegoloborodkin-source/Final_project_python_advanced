"""Validate the two source CSVs before any rows are imported."""

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from typing import Iterator

from .config import SQLITE_MAX_INTEGER
from .money import to_cents

PRODUCT_HEADER = ("product_id", "name", "category", "purchase_cost", "selling_price", "initial_stock")
SALES_HEADER = ("date", "product_id", "units_sold")
MIN_HISTORY_DAYS = 30


@dataclass(frozen=True, slots=True)
class Product:
    """Catalogue entry with prices in cents and starting stock in units."""

    product_id: str
    name: str
    category: str
    purchase_cost_cents: int
    selling_price_cents: int
    initial_stock: int


@dataclass(frozen=True, slots=True)
class Dataset:
    """Validated products and one sale count per date and product."""

    products: tuple[Product, ...]
    sales: dict[tuple[date, str], int]
    start_date: date
    end_date: date


class ValidationError(ValueError):
    """One or more source-data problems with their locations."""

    def __init__(self, issues: list[str]):
        super().__init__("\n".join(issues))
        self.issues = issues


def iso_date(value: str) -> date:
    """Parse an exact YYYY-MM-DD calendar date."""
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid calendar date {value!r}, expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"invalid calendar date {value!r}, expected YYYY-MM-DD")
    return parsed


def _rows(path: Path, header: tuple[str, ...], issues: list[str]) -> Iterator[tuple[int, list[str]]]:
    line = 1
    try:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, strict=True)
            if tuple(next(reader, ())) != header:
                issues.append(f"{path.name}:1: expected CSV header {','.join(header)}")
                return
            while True:
                line = reader.line_num + 1
                fields = next(reader, None)
                if fields is None:
                    return
                if len(fields) != len(header):
                    issues.append(f"{path.name}:{line}: expected {len(header)} fields, found {len(fields)}")
                    continue
                yield line, [field.strip() for field in fields]
    except (OSError, UnicodeError, csv.Error) as exc:
        issues.append(f"{path.name}:{line}: unable to read CSV: {exc}")


def _units(value: str, label: str) -> int:
    if not re.fullmatch(r"[0-9]+", value):
        raise ValueError(f"{label} must be a non-negative integer, got {value!r}")
    units = int(value)
    if units > SQLITE_MAX_INTEGER:
        raise ValueError(f"{label} is outside SQLite's integer range")
    return units


def _positive_price(value: str, label: str) -> int:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]{1,2})?", value):
        raise ValueError(f"{label} must use euros with at most two decimals, got {value!r}")
    try:
        cents = to_cents(Decimal(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{label} is outside the supported euro range") from exc
    if cents == 0:
        raise ValueError(f"{label} must be positive")
    return cents


def _read_products(path: Path, issues: list[str]) -> dict[str, Product]:
    products: dict[str, Product] = {}
    for line, fields in _rows(path, PRODUCT_HEADER, issues):
        product_id, name, category, cost, price, stock = fields
        try:
            if not product_id or not name or not category:
                raise ValueError("product_id, name and category must be non-empty")
            if product_id in products:
                raise ValueError(f"duplicate product_id {product_id!r}")
            products[product_id] = Product(
                product_id, name, category,
                _positive_price(cost, "purchase_cost"),
                _positive_price(price, "selling_price"),
                _units(stock, "initial_stock"),
            )
        except ValueError as exc:
            issues.append(f"{path.name}:{line}: {exc}")
    if not products:
        issues.append(f"{path.name}: the catalogue must contain at least one valid product")
    return products


def _read_sales(path: Path, product_ids: set[str], issues: list[str]) -> dict[tuple[date, str], int]:
    sales: dict[tuple[date, str], int] = {}
    for line, (day, product_id, quantity) in _rows(path, SALES_HEADER, issues):
        try:
            sold_on = iso_date(day)
            if product_id not in product_ids:
                raise ValueError(f"unknown product_id {product_id!r}")
            key = (sold_on, product_id)
            if key in sales:
                raise ValueError(f"duplicate product-date pair {product_id} on {sold_on}")
            sales[key] = _units(quantity, "units_sold")
        except ValueError as exc:
            issues.append(f"{path.name}:{line}: {exc}")
    return sales


def _check_coverage(
    path: Path, product_ids: set[str], sales: dict[tuple[date, str], int], issues: list[str]
) -> tuple[date, date]:
    dates_by_product: dict[str, list[date]] = {product_id: [] for product_id in product_ids}
    for sold_on, product_id in sales:
        dates_by_product[product_id].append(sold_on)
    start = min(day for day, _ in sales)
    end = max(day for day, _ in sales)
    days = (end - start).days + 1
    if days < MIN_HISTORY_DAYS:
        issues.append(f"{path.name}: found {days} days, at least {MIN_HISTORY_DAYS} consecutive days required")
    for product_id, dates in sorted(dates_by_product.items()):
        missing_count = days - len(dates)
        if missing_count:
            present = set(dates)
            first_missing = next(
                day for offset in range(days)
                if (day := start + timedelta(days=offset)) not in present
            )
            issues.append(
                f"{path.name}: {product_id} is missing {missing_count} product-date row(s) "
                f"from {start} to {end}, first missing {first_missing}. Enter explicit zero-sales rows."
            )
    return start, end


def read_dataset(products_path: Path, sales_path: Path) -> Dataset:
    """Reject malformed CSVs or an incomplete shared history window."""
    issues: list[str] = []
    products = _read_products(products_path, issues)
    product_ids = set(products)
    sales = _read_sales(sales_path, product_ids, issues)
    if not sales:
        issues.append(f"{sales_path.name}: no valid historical sales rows")
        raise ValidationError(issues)
    start, end = _check_coverage(sales_path, product_ids, sales, issues)
    if issues:
        raise ValidationError(issues)
    product_counts = dict.fromkeys(products, 0)
    for (_, product_id), units in sales.items():
        product_counts[product_id] += units
    revenue = sum(units * products[key].selling_price_cents for key, units in product_counts.items())
    cost = sum(units * products[key].purchase_cost_cents for key, units in product_counts.items())
    if max(sum(product_counts.values()), revenue, cost) > SQLITE_MAX_INTEGER:
        raise ValidationError([f"{sales_path.name}: historical unit or monetary totals exceed SQLite's integer range"])
    return Dataset(tuple(products[key] for key in sorted(products)), sales, start, end)
