"""
portfolio_io.py - Load / save position lists as CSV so a portfolio does not
have to be re-scanned or re-typed every session.

CSV columns: ticker, quantity, avg_buy_price, original_currency
(header names are matched case-insensitively; "currency" and "avg_price"
are accepted as aliases).
"""

import csv
from typing import Optional

FIELDS = ["ticker", "quantity", "avg_buy_price", "original_currency"]

_ALIASES = {
    "ticker": "ticker", "symbol": "ticker",
    "quantity": "quantity", "qty": "quantity", "shares": "quantity",
    "avg_buy_price": "avg_buy_price", "avg_price": "avg_buy_price",
    "average_price": "avg_buy_price", "avg price": "avg_buy_price",
    "original_currency": "original_currency", "currency": "original_currency",
}


def to_number(value) -> Optional[float]:
    """Parse a number; return None when missing or not numeric."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(" ", "").replace(" ", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        # Accept a single decimal comma, e.g. "12,5"
        if text.count(",") == 1 and "." not in text:
            try:
                return float(text.replace(",", "."))
            except ValueError:
                return None
        return None


def save_positions_csv(path: str, positions: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        for p in positions:
            writer.writerow({k: p.get(k, "") for k in FIELDS})


def load_positions_csv(path: str) -> list[dict]:
    """
    Read positions from CSV. Missing / unparseable numbers become None so the
    positions page can flag them for the user to fix.
    """
    with open(path, newline="", encoding="utf-8-sig") as f:
        sample = f.read(4096)
        f.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        reader = csv.DictReader(f, dialect=dialect)
        positions = []
        for row in reader:
            norm = {}
            for key, val in row.items():
                if key is None:
                    continue
                field = _ALIASES.get(key.strip().lower())
                if field:
                    norm[field] = (val or "").strip()
            ticker = norm.get("ticker", "").upper()
            if not ticker:
                continue
            positions.append({
                "ticker": ticker,
                "quantity": to_number(norm.get("quantity")),
                "avg_buy_price": to_number(norm.get("avg_buy_price")),
                "original_currency": (norm.get("original_currency") or "USD").upper(),
            })
        return positions
