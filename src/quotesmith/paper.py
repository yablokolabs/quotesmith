"""In-memory exchange simulator with a synthetic order book.

Deliberately simple: one symbol, a random-walk price, full fills at the order
price when the market crosses a resting limit, and perpetual-style PnL
accounting. Use it to test strategy behavior, not to predict real fills.
"""
from __future__ import annotations

import random
import time
from dataclasses import replace
from decimal import Decimal

from .config import PaperConfig
from .exchange import Exchange, ExchangeError
from .models import (
    AccountState,
    Fill,
    MarketView,
    Order,
    OrderRequest,
    OrderStatus,
    Side,
    Snapshot,
)
from .numbers import ceil_to_step, floor_to_step

BPS = Decimal("10000")


class PaperExchange(Exchange):
    def __init__(self, cfg: PaperConfig, symbol: str = "BTC/USDC", start_ms: int | None = None):
        self.cfg = cfg
        self.symbol = symbol
        self._rng = random.Random(cfg.seed)
        self._now_ms = start_ms if start_ms is not None else int(time.time() * 1000)
        self._mid = cfg.base_price
        self._account = AccountState(wallet_balance=cfg.start_balance)
        self._orders: dict[str, Order] = {}
        self._order_seq = 0
        self._fills: list[Fill] = []
        self._fill_seq = 0
        self._market = self._make_book()

    # --- Exchange API -----------------------------------------------------

    async def view(self) -> Snapshot:
        self._advance()
        self._match()
        return Snapshot(
            account=replace(self._account),
            market=self._market,
            orders=list(self._orders.values()),
            fills=list(self._fills),
        )

    async def submit(self, request: OrderRequest, lifetime_ms: int = 30_000) -> Order:
        m = self._market
        acct = self._account
        if request.symbol != self.symbol:
            raise ExchangeError("unknown_symbol", request.symbol)
        if request.quantity <= 0:
            raise ExchangeError("bad_quantity", "quantity must be positive")
        if request.order_type not in ("LIMIT", "MARKET"):
            raise ExchangeError("bad_order_type", request.order_type)
        if request.reduce_only:
            if (
                acct.position == 0
                or (request.side == Side.BUY and acct.position > 0)
                or (request.side == Side.SELL and acct.position < 0)
            ):
                raise ExchangeError("reduce_only", "order would not reduce the position")

        if request.order_type == "MARKET":
            qty = request.quantity
            if request.reduce_only:
                qty = min(qty, abs(acct.position))
            price = m.best_ask if request.side == Side.BUY else m.best_bid
            if price is None:
                raise ExchangeError("no_liquidity", "order book is empty")
            order = self._new_order(request, price, qty, lifetime_ms=0)
            self._fill(order, price, qty, role="taker")
            return order

        price = request.price
        if price is None or price <= 0:
            raise ExchangeError("bad_price", "limit order needs a positive price")
        if request.post_only:
            if request.side == Side.BUY and m.best_ask is not None and price >= m.best_ask:
                raise ExchangeError("post_only", "buy would cross the ask")
            if request.side == Side.SELL and m.best_bid is not None and price <= m.best_bid:
                raise ExchangeError("post_only", "sell would cross the bid")
        return self._new_order(request, price, request.quantity, lifetime_ms)

    async def cancel(self, order_id: str, lifetime_ms: int = 30_000) -> Order:
        order = self._orders.get(order_id)
        if order is None:
            raise ExchangeError("unknown_order", order_id)
        if not order.is_live:
            raise ExchangeError("not_live", f"order is {order.status.value}")
        order.status = OrderStatus.CANCELLED
        return order

    # --- Simulator internals ---------------------------------------------

    def _new_order(
        self, request: OrderRequest, price: Decimal, qty: Decimal, lifetime_ms: int
    ) -> Order:
        self._order_seq += 1
        order_id = f"paper-{self._order_seq}"
        expires = self._now_ms + lifetime_ms if lifetime_ms > 0 else None
        order = Order(
            order_id=order_id,
            symbol=request.symbol,
            side=request.side,
            price=price,
            quantity=qty,
            created_at_ms=self._now_ms,
            expires_at_ms=expires,
        )
        self._orders[order_id] = order
        return order

    def _advance(self) -> None:
        self._now_ms += self.cfg.step_ms
        sigma = float(self.cfg.volatility_bps) / 10_000.0
        shock = Decimal(str(self._rng.gauss(0.0, sigma)))
        self._mid = self._mid * (Decimal("1") + shock)
        if self._mid <= self.cfg.tick_size:
            self._mid = self.cfg.tick_size
        self._market = self._make_book()

    def _make_book(self) -> MarketView:
        cfg, tick = self.cfg, self.cfg.tick_size
        half = self._mid * cfg.spread_bps / (Decimal("2") * BPS)
        bid = floor_to_step(self._mid - half, tick)
        ask = ceil_to_step(self._mid + half, tick)
        if ask <= bid:
            ask = bid + tick
        mark = floor_to_step(self._mid, tick)
        bids, asks = [], []
        for level in range(3):
            bid_qty = Decimal(str(round(self._rng.uniform(0.5, 2.5), 3)))
            ask_qty = Decimal(str(round(self._rng.uniform(0.5, 2.5), 3)))
            bids.append((bid - tick * level, bid_qty))
            asks.append((ask + tick * level, ask_qty))
        return MarketView(
            symbol=self.symbol,
            mark_price=mark,
            bids=bids,
            asks=asks,
            tick_size=tick,
            step_size=cfg.step_size,
            at_ms=self._now_ms,
        )

    def _match(self) -> None:
        m = self._market
        for order in self._orders.values():
            if not order.is_live or order.price is None:
                continue
            if order.side == Side.BUY and m.best_ask is not None and m.best_ask <= order.price:
                self._fill(order, order.price, order.quantity, role="maker")
            elif order.side == Side.SELL and m.best_bid is not None and m.best_bid >= order.price:
                self._fill(order, order.price, order.quantity, role="maker")
            if order.is_live and order.expires_at_ms is not None and self._now_ms >= order.expires_at_ms:
                order.status = OrderStatus.EXPIRED

    def _fill(self, order: Order, price: Decimal, qty: Decimal, role: str) -> None:
        cfg = self.cfg
        fee_bps = cfg.maker_fee_bps if role == "maker" else cfg.taker_fee_bps
        fee = price * qty * fee_bps / BPS
        acct = self._account
        acct.wallet_balance -= fee
        acct.realized_pnl -= fee
        signed = qty if order.side == Side.BUY else -qty
        pos = acct.position
        entry = acct.entry_price
        if pos == 0 or (pos > 0) == (signed > 0):
            prev = abs(pos)
            cost = prev * entry if prev and entry is not None else Decimal("0")
            total = prev + qty
            acct.entry_price = (cost + qty * price) / total
            acct.position = pos + signed
        else:
            close_qty = min(abs(pos), qty)
            if entry is not None:
                direction = Decimal("1") if pos > 0 else Decimal("-1")
                pnl = (price - entry) * close_qty * direction
                acct.realized_pnl += pnl
                acct.wallet_balance += pnl
            new_pos = pos + signed
            if new_pos == 0:
                acct.position = Decimal("0")
                acct.entry_price = None
            elif abs(new_pos) < abs(pos):
                acct.position = new_pos
            else:
                acct.position = new_pos
                acct.entry_price = price
        order.filled = qty
        order.status = OrderStatus.FILLED
        self._fill_seq += 1
        self._fills.append(
            Fill(
                fill_id=self._fill_seq,
                order_id=order.order_id,
                symbol=order.symbol,
                side=order.side,
                role=role,
                price=price,
                quantity=qty,
                fee=fee,
                at_ms=self._now_ms,
            )
        )
