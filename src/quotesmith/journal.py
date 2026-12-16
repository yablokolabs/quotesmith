"""SQLite journal for snapshots and fills."""
from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from .models import Fill

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_ms INTEGER NOT NULL,
    mark TEXT NOT NULL,
    bid TEXT,
    ask TEXT,
    position TEXT NOT NULL,
    wallet_balance TEXT NOT NULL,
    realized_pnl TEXT NOT NULL,
    pnl TEXT NOT NULL,
    equity TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fills (
    fill_id INTEGER PRIMARY KEY,
    ts_ms INTEGER NOT NULL,
    order_id TEXT NOT NULL,
    side TEXT NOT NULL,
    role TEXT NOT NULL,
    price TEXT NOT NULL,
    quantity TEXT NOT NULL,
    fee TEXT NOT NULL
);
"""


class Journal:
    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn = sqlite3.connect(self.path)
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def record(
        self,
        *,
        ts_ms: int,
        mark: Decimal,
        bid: Decimal | None,
        ask: Decimal | None,
        position: Decimal,
        wallet_balance: Decimal,
        realized_pnl: Decimal,
        pnl: Decimal,
        equity: Decimal,
        fills: Sequence[Fill] = (),
    ) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO snapshots "
                "(ts_ms, mark, bid, ask, position, wallet_balance, realized_pnl, pnl, equity) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ts_ms,
                    str(mark),
                    None if bid is None else str(bid),
                    None if ask is None else str(ask),
                    str(position),
                    str(wallet_balance),
                    str(realized_pnl),
                    str(pnl),
                    str(equity),
                ),
            )
            for fill in fills:
                self._conn.execute(
                    "INSERT OR IGNORE INTO fills "
                    "(fill_id, ts_ms, order_id, side, role, price, quantity, fee) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        fill.fill_id,
                        fill.at_ms,
                        fill.order_id,
                        fill.side.value,
                        fill.role,
                        str(fill.price),
                        str(fill.quantity),
                        str(fill.fee),
                    ),
                )

    def close(self) -> None:
        self._conn.close()
