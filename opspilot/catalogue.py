"""Reads the shop's products, discounts and delivery prices from PostgreSQL."""

import csv
import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import psycopg

PROJECT = Path(__file__).resolve().parent.parent
SHOP_FILES = PROJECT / "data" / "shop"


@dataclass(frozen=True)
class Product:
    sku: str
    name: str
    type: str
    tags: frozenset[str]
    price: Decimal
    stock: int
    lead_days: int


@dataclass(frozen=True)
class Catalogue:
    products: list[Product]
    discounts: list[tuple[int, Decimal]]  # (from this quantity, percent), biggest first
    delivery: dict[str, Decimal]          # town in small letters -> price


def open_database() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"])


def create_tables(conn: psycopg.Connection):
    """Run the files in db/ in order. Safe to run again: they skip what already exists."""
    for file in sorted((PROJECT / "db").glob("*.sql")):
        conn.execute(file.read_text(encoding="utf-8"))


def fill_from_files(conn: psycopg.Connection, folder: Path = SHOP_FILES):
    """Replace the shop data with the CSV files. The caller's transaction makes this all or
    nothing: with a mistake in a file, the old prices stay."""
    for table in ("products", "discounts", "delivery_towns"):
        conn.execute(f"DELETE FROM {table}")
    for row in _rows(folder / "products.csv"):
        conn.execute(
            "INSERT INTO products VALUES (%(sku)s, %(name)s, %(type)s, %(tags)s, %(price)s,"
            " %(stock)s, %(lead_days)s)", {**row, "tags": row["tags"].split()})
    for row in _rows(folder / "discounts.csv"):
        conn.execute("INSERT INTO discounts VALUES (%(min_quantity)s, %(percent)s)", row)
    for row in _rows(folder / "delivery_towns.csv"):
        conn.execute("INSERT INTO delivery_towns VALUES (%(town)s, %(price)s)", row)


def load_catalogue(conn: psycopg.Connection) -> Catalogue:
    products = [
        Product(sku, name, type_, frozenset(tags), price, stock, lead_days)
        for sku, name, type_, tags, price, stock, lead_days in conn.execute(
            "SELECT sku, name, type, tags, price, stock, lead_days FROM products ORDER BY sku")
    ]
    discounts = conn.execute(
        "SELECT min_quantity, percent FROM discounts ORDER BY min_quantity DESC").fetchall()
    delivery = dict(conn.execute("SELECT town, price FROM delivery_towns").fetchall())
    return Catalogue(products, discounts, delivery)


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))
