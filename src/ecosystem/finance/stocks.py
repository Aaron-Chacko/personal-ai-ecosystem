"""Storage for companies under research and their yearly financials.

Figures are entered by the user (by hand or CSV) from annual reports or
exchange filings, and each company records where its numbers came from.
"""

from __future__ import annotations

import csv
import io
import json

from pydantic import BaseModel, Field

from ..core import db
from .valuation import FIELDS


class Stock(BaseModel):
    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    sector: str = ""
    is_financial: bool = False
    price: float | None = Field(None, gt=0)
    price_date: str | None = None
    shares_cr: float | None = Field(None, gt=0, description="Shares outstanding, in crore")
    source: str = Field("", description="Where the figures came from, e.g. 'FY2026 annual report'")


def save_stock(stock: Stock) -> int:
    symbol = stock.symbol.strip().upper()
    db.execute(
        "INSERT INTO stocks (symbol, name, sector, is_financial, price, price_date, shares_cr, source, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(symbol) DO UPDATE SET name = excluded.name, "
        "sector = excluded.sector, is_financial = excluded.is_financial, price = excluded.price, "
        "price_date = excluded.price_date, shares_cr = excluded.shares_cr, source = excluded.source, "
        "updated_at = excluded.updated_at",
        (symbol, stock.name, stock.sector, int(stock.is_financial), stock.price, stock.price_date,
         stock.shares_cr, stock.source, db.now_iso()),
    )
    return db.one("SELECT id FROM stocks WHERE symbol = ?", (symbol,))["id"]


def list_stocks() -> list[dict]:
    return db.rows(
        "SELECT s.*, (SELECT COUNT(*) FROM stock_financials f WHERE f.stock_id = s.id) AS years FROM stocks s ORDER BY symbol"
    )


def get_stock(stock_id: int) -> dict:
    stock = db.one("SELECT * FROM stocks WHERE id = ?", (stock_id,))
    if stock is None:
        raise KeyError(f"No stock with id {stock_id}")
    return stock


def delete_stock(stock_id: int) -> None:
    db.execute("DELETE FROM stocks WHERE id = ?", (stock_id,))


def financials(stock_id: int) -> list[dict]:
    found = db.rows("SELECT fiscal_year, data_json FROM stock_financials WHERE stock_id = ? ORDER BY fiscal_year", (stock_id,))
    return [{"fiscal_year": r["fiscal_year"], **json.loads(r["data_json"])} for r in found]


def save_financials(stock_id: int, years: list[dict]) -> int:
    """Upsert yearly figures. Each item needs `fiscal_year`; missing FIELDS are stored as unknown."""
    get_stock(stock_id)
    with db.connect() as conn:
        for y in years:
            fiscal_year = str(y.get("fiscal_year") or "").strip()
            if not fiscal_year:
                raise ValueError("Every row needs a fiscal_year, e.g. FY2026.")
            data = {}
            for field in FIELDS:
                value = y.get(field)
                data[field] = float(value) if value not in (None, "") else None
            conn.execute(
                "INSERT INTO stock_financials (stock_id, fiscal_year, data_json) VALUES (?, ?, ?) "
                "ON CONFLICT(stock_id, fiscal_year) DO UPDATE SET data_json = excluded.data_json",
                (stock_id, fiscal_year, json.dumps(data)),
            )
    return len(years)


def parse_csv(text: str) -> list[dict]:
    """CSV with a header row: fiscal_year plus any of FIELDS. Amounts in Rs crore."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if not reader.fieldnames or "fiscal_year" not in [h.strip() for h in reader.fieldnames]:
        raise ValueError("CSV needs a 'fiscal_year' column.")
    unknown = [h for h in reader.fieldnames if h.strip() not in FIELDS + ["fiscal_year"]]
    if unknown:
        raise ValueError(f"Unknown column(s): {', '.join(unknown)}. Allowed: fiscal_year, {', '.join(FIELDS)}.")
    rows = []
    for raw in reader:
        row = {k.strip(): (v or "").strip().replace(",", "") for k, v in raw.items()}
        try:
            rows.append({k: (v if k == "fiscal_year" else (float(v) if v else None)) for k, v in row.items()})
        except ValueError as e:
            raise ValueError(f"Row {row.get('fiscal_year')}: {e}") from e
    return rows


CSV_TEMPLATE = "fiscal_year," + ",".join(FIELDS) + "\nFY2024,,,,,,,,,,,\nFY2025,,,,,,,,,,,\nFY2026,,,,,,,,,,,\n"
