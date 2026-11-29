"""Check the catalogue and historical sales before storing them."""

from collections import namedtuple
import csv
from datetime import date, timedelta
from pathlib import Path

from .config import SQLITE_MAX_INTEGER

PRODUCT_HEADER = ("product_id", "name", "category", "purchase_cost", "selling_price", "initial_stock")
SALES_HEADER = ("date", "product_id", "units_sold")
MIN_HISTORY_DAYS = 30

Product = namedtuple("Product", "product_id name category purchase_cost_cents selling_price_cents initial_stock")
Dataset = namedtuple("Dataset", "products sales start_date end_date")


class ValidationError(ValueError):
    """Collect input problems so the CLI can report them together."""

    def __init__(self, issues: list):
        super().__init__("\n".join(issues))
        self.issues = issues


def iso_date(value: str) -> date:
    """Read a calendar date written as YYYY-MM-DD."""
    message = f"invalid calendar date {value!r}, expected YYYY-MM-DD"
    try:
        day = date.fromisoformat(value)
    except ValueError as error:
        raise ValueError(message) from error
    if day.isoformat() != value:
        raise ValueError(message)
    return day


def _read_csv(path: Path, header: tuple, issues: list) -> list:
    rows = []
    line = 1
    try:
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.reader(file, strict=True)
            if tuple(next(reader, [])) != header:
                issues.append(f"{path.name}:1: expected CSV header {','.join(header)}")
                return rows
            line = reader.line_num + 1
            for fields in reader:
                if len(fields) == len(header):
                    rows.append((line, [field.strip() for field in fields]))
                else:
                    issues.append(f"{path.name}:{line}: expected {len(header)} fields, found {len(fields)}")
                line = reader.line_num + 1
    except (OSError, UnicodeError, csv.Error) as error:
        issues.append(f"{path.name}:{line}: unable to read CSV: {error}")
    return rows


def _digits(text: str) -> bool:
    return text.isascii() and text.isdecimal()


def _units(value: str, label: str) -> int:
    if not _digits(value):
        raise ValueError(f"{label} must be a non-negative integer, got {value!r}")
    units = int(value)
    if units > SQLITE_MAX_INTEGER:
        raise ValueError(f"{label} is outside SQLite's integer range")
    return units


def _price(value: str, label: str) -> int:
    euros, point, cents = value.partition(".")
    if not _digits(euros) or (point and (len(cents) > 2 or not _digits(cents))):
        raise ValueError(f"{label} must use euros with at most two decimals, got {value!r}")
    amount = 100 * int(euros) + int(cents.ljust(2, "0"))
    if amount == 0:
        raise ValueError(f"{label} must be positive")
    if amount > SQLITE_MAX_INTEGER:
        raise ValueError(f"{label} is outside SQLite's integer range")
    return amount


def _read_products(path: Path, issues: list) -> dict:
    products = {}
    for line, fields in _read_csv(path, PRODUCT_HEADER, issues):
        product_id, name, category, cost, price, stock = fields
        try:
            if not product_id or not name or not category:
                raise ValueError("product_id, name and category must be non-empty")
            if product_id in products:
                raise ValueError(f"duplicate product_id {product_id!r}")
            products[product_id] = Product(
                product_id, name, category, _price(cost, "purchase_cost"), _price(price, "selling_price"),
                _units(stock, "initial_stock"),
            )
        except ValueError as error:
            issues.append(f"{path.name}:{line}: {error}")
    if not products:
        issues.append(f"{path.name}: the catalogue must contain at least one valid product")
    return products


def _read_sales(path: Path, products: dict, issues: list) -> dict:
    sales = {}
    for line, fields in _read_csv(path, SALES_HEADER, issues):
        day, product_id, quantity = fields
        try:
            sold_on = iso_date(day)
            if product_id not in products:
                raise ValueError(f"unknown product_id {product_id!r}")
            key = (sold_on, product_id)
            if key in sales:
                raise ValueError(f"duplicate product-date pair {product_id} on {sold_on}")
            sales[key] = _units(quantity, "units_sold")
        except ValueError as error:
            issues.append(f"{path.name}:{line}: {error}")
    return sales


def _check_history(path: Path, products: dict, sales: dict, issues: list) -> tuple:
    start = min(day for day, product_id in sales)
    end = max(day for day, product_id in sales)
    days = (end - start).days + 1
    if days < MIN_HISTORY_DAYS:
        issues.append(f"{path.name}: found {days} days, at least {MIN_HISTORY_DAYS} consecutive days required")

    calendars = {product_id: set() for product_id in products}
    units = revenue = cost = 0
    for (day, product_id), count in sales.items():
        calendars[product_id].add(day)
        units += count
        revenue += count * products[product_id].selling_price_cents
        cost += count * products[product_id].purchase_cost_cents
    if max(units, revenue, cost) > SQLITE_MAX_INTEGER:
        issues.append(f"{path.name}: historical unit or monetary totals exceed SQLite's integer range")

    for product_id, dates in sorted(calendars.items()):
        missing = days - len(dates)
        if missing > 0:
            for offset in range(days):
                day = start + timedelta(days=offset)
                if day not in dates:
                    issues.append(
                        f"{path.name}: {product_id} is missing {missing} product-date row(s) "
                        f"from {start} to {end}, first missing {day}. Enter explicit zero-sales rows."
                    )
                    break
    return start, end


def read_dataset(products_path: Path, sales_path: Path) -> Dataset:
    """Read both CSVs, stopping with a list of problems if any checks fail."""
    issues = []
    products = _read_products(products_path, issues)
    sales = _read_sales(sales_path, products, issues)
    if not sales:
        issues.append(f"{sales_path.name}: no valid historical sales rows")
        raise ValidationError(issues)
    start, end = _check_history(sales_path, products, sales, issues)
    if issues:
        raise ValidationError(issues)
    ordered_products = tuple(products[key] for key in sorted(products))
    return Dataset(ordered_products, sales, start, end)
