"""Small datasets and portable test configurations."""

import csv
from datetime import date, timedelta
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
SAMPLE_CONFIG = (PROJECT / "config" / "project.toml").read_text(encoding="utf-8")


def write_config(root: Path, source: str = SAMPLE_CONFIG) -> Path:
    directory = root / "config"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "project.toml"
    path.write_text(source, encoding="utf-8")
    return path


def write_sample(root: Path, all_zero: bool = False) -> tuple[Path, Path]:
    directory = root / "data"
    directory.mkdir(parents=True, exist_ok=True)
    products = directory / "products.csv"
    products.write_text(
        "product_id,name,category,purchase_cost,selling_price,initial_stock\n"
        "A,Notebook,Stationery,1.25,2.50,3\n"
        "B,Folder,Office,0.70,1.80,4\n",
        encoding="utf-8",
    )
    sales = directory / "historical_sales.csv"
    with sales.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["date", "product_id", "units_sold"])
        for offset in range(30):
            day = date(2026, 1, 1) + timedelta(days=offset)
            writer.writerow([day, "A", 0 if all_zero else 2])
            writer.writerow([day, "B", 0 if all_zero else offset % 3])
    return products, sales
