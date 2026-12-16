"""Summary statistics from a journal database."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True)
class Summary:
    snapshots: int
    fills: int
    maker_volume: Decimal
    taker_volume: Decimal
    fees: Decimal
    start_equity: Decimal
    end_equity: Decimal
    return_pct: Decimal
    max_drawdown_pct: Decimal
    min_position: Decimal
    max_position: Decimal


def summarize(db_path: str | Path) -> Summary:
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"journal not found: {path}")
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT equity, position FROM snapshots ORDER BY id").fetchall()
        if not rows:
            raise ValueError(f"no snapshots in {path}; run the bot first")
        fill_rows = conn.execute("SELECT role, price, quantity, fee FROM fills").fetchall()
    finally:
        conn.close()

    equities = [Decimal(r["equity"]) for r in rows]
    positions = [Decimal(r["position"]) for r in rows]
    maker_volume = Decimal("0")
    taker_volume = Decimal("0")
    fees = Decimal("0")
    for f in fill_rows:
        volume = Decimal(f["price"]) * Decimal(f["quantity"])
        if f["role"] == "maker":
            maker_volume += volume
        else:
            taker_volume += volume
        fees += Decimal(f["fee"])

    start, end = equities[0], equities[-1]
    peak = start
    max_dd = Decimal("0")
    for equity in equities:
        if equity > peak:
            peak = equity
        if peak > 0:
            dd = (peak - equity) / peak * Decimal("100")
            if dd > max_dd:
                max_dd = dd
    ret = (end - start) / start * Decimal("100") if start != 0 else Decimal("0")
    return Summary(
        snapshots=len(rows),
        fills=len(fill_rows),
        maker_volume=maker_volume,
        taker_volume=taker_volume,
        fees=fees,
        start_equity=start,
        end_equity=end,
        return_pct=ret,
        max_drawdown_pct=max_dd,
        min_position=min(positions),
        max_position=max(positions),
    )
