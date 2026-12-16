"""Core data types shared by exchanges, the strategy, and the engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(str, Enum):
    OPEN = "open"
    FILLED = "filled"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    REJECTED = "rejected"


DEAD_STATUSES = {
    OrderStatus.FILLED,
    OrderStatus.CANCELLED,
    OrderStatus.EXPIRED,
    OrderStatus.REJECTED,
}


@dataclass(frozen=True)
class OrderRequest:
    symbol: str
    side: Side
    price: Decimal | None
    quantity: Decimal
    order_type: str = "LIMIT"  # "LIMIT" or "MARKET"
    post_only: bool = True
    reduce_only: bool = False


@dataclass
class Order:
    order_id: str
    symbol: str
    side: Side
    price: Decimal | None
    quantity: Decimal
    filled: Decimal = field(default_factory=lambda: Decimal("0"))
    status: OrderStatus = OrderStatus.OPEN
    created_at_ms: int = 0
    expires_at_ms: int | None = None

    @property
    def is_live(self) -> bool:
        return self.status not in DEAD_STATUSES


@dataclass(frozen=True)
class Fill:
    fill_id: int  # unique within one exchange session
    order_id: str
    symbol: str
    side: Side
    role: str  # "maker" or "taker"
    price: Decimal
    quantity: Decimal
    fee: Decimal
    at_ms: int


@dataclass
class AccountState:
    position: Decimal = field(default_factory=lambda: Decimal("0"))
    entry_price: Decimal | None = None
    realized_pnl: Decimal = field(default_factory=lambda: Decimal("0"))
    wallet_balance: Decimal = field(default_factory=lambda: Decimal("1000"))


@dataclass
class MarketView:
    symbol: str
    mark_price: Decimal
    bids: list[tuple[Decimal, Decimal]]  # (price, quantity), best first
    asks: list[tuple[Decimal, Decimal]]
    tick_size: Decimal
    step_size: Decimal
    at_ms: int

    @property
    def best_bid(self) -> Decimal | None:
        return self.bids[0][0] if self.bids else None

    @property
    def best_ask(self) -> Decimal | None:
        return self.asks[0][0] if self.asks else None


@dataclass
class Snapshot:
    account: AccountState
    market: MarketView
    orders: list[Order] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
