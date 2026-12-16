"""Bot loop: read the venue, apply risk rules, keep or replace quotes."""
from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Callable

from .config import StrategyConfig
from .exchange import Exchange, ExchangeError
from .journal import Journal
from .models import Order, OrderRequest, Side, Snapshot
from .strategy import risk_stop, target_quotes, unrealized_pnl


class MakerBot:
    def __init__(
        self,
        exchange: Exchange,
        cfg: StrategyConfig,
        journal: Journal | None = None,
        log: Callable[[str], None] = print,
    ) -> None:
        self.exchange = exchange
        self.cfg = cfg
        self.journal = journal
        self.log = log
        self.pause_until_ms = 0
        self.cycles = 0
        self._last_fill_id = 0

    async def cycle(self) -> None:
        ex, cfg = self.exchange, self.cfg
        if ex.has_pending_request():
            result = await ex.recover_original()
            self.log(f"recovered uncertain request: {result}")
            if ex.has_pending_request():
                return
        try:
            view = await ex.view()
        except ExchangeError as exc:
            self.log(f"view error: {exc.code}")
            return

        account, market = view.account, view.market
        pos = account.position
        unreal = unrealized_pnl(account, market.mark_price)
        pnl = account.realized_pnl + unreal
        equity = account.wallet_balance + unreal
        live = [o for o in view.orders if o.is_live]
        self._record(view, pos, pnl, equity)
        self.log(
            f"t={market.at_ms} pos={pos} pnl={pnl:.4f} equity={equity:.4f} "
            f"bid={market.best_bid} ask={market.best_ask} live={len(live)}"
        )
        self.cycles += 1

        if market.at_ms < self.pause_until_ms:
            return
        reason = risk_stop(account, market.mark_price, cfg)
        if reason is not None:
            self.log(f"RISK STOP: {reason}; flatten and pause")
            for order in live:
                await self._cancel(order)
            if pos != 0:
                side = Side.SELL if pos > 0 else Side.BUY
                flatten = OrderRequest(
                    symbol=market.symbol,
                    side=side,
                    price=None,
                    quantity=abs(pos),
                    order_type="MARKET",
                    post_only=False,
                    reduce_only=True,
                )
                try:
                    await ex.submit(flatten, lifetime_ms=30_000)
                except ExchangeError as exc:
                    self.log(f"flatten error: {exc.code}")
            self.pause_until_ms = market.at_ms + cfg.pause_after_stop_s * 1000
            return

        best_bid, best_ask = market.best_bid, market.best_ask
        if best_bid is None or best_ask is None or best_bid >= best_ask:
            return

        want = target_quotes(market, account, cfg)
        tick = market.tick_size
        now_ms = market.at_ms
        for side in (Side.BUY, Side.SELL):
            mine = [o for o in live if o.side == side]
            px = want.get(side)
            keep: Order | None = None
            for order in mine:
                fresh = (
                    order.expires_at_ms is not None
                    and order.expires_at_ms - now_ms > cfg.min_quote_life_ms
                )
                close = (
                    px is not None
                    and order.price is not None
                    and abs(order.price - px) <= tick * cfg.requote_ticks
                )
                if fresh and close and keep is None:
                    keep = order
                else:
                    await self._cancel(order)
            if px is not None and keep is None:
                request = OrderRequest(
                    symbol=market.symbol,
                    side=side,
                    price=px,
                    quantity=cfg.quote_qty,
                    post_only=True,
                )
                try:
                    await ex.submit(request, lifetime_ms=cfg.quote_life_ms)
                except ExchangeError as exc:
                    self.log(f"place {side.value} error: {exc.code}")

    async def _cancel(self, order: Order) -> None:
        try:
            await self.exchange.cancel(order.order_id, lifetime_ms=30_000)
        except ExchangeError as exc:
            self.log(f"cancel error: {exc.code}")

    def _record(self, view: Snapshot, pos: Decimal, pnl: Decimal, equity: Decimal) -> None:
        if self.journal is None:
            return
        m = view.market
        a = view.account
        new_fills = []
        for fill in view.fills:
            if fill.fill_id > self._last_fill_id:
                new_fills.append(fill)
                self._last_fill_id = fill.fill_id
        self.journal.record(
            ts_ms=m.at_ms,
            mark=m.mark_price,
            bid=m.best_bid,
            ask=m.best_ask,
            position=pos,
            wallet_balance=a.wallet_balance,
            realized_pnl=a.realized_pnl,
            pnl=pnl,
            equity=equity,
            fills=new_fills,
        )


async def run_bot(
    exchange: Exchange,
    cfg: StrategyConfig,
    journal: Journal | None = None,
    *,
    max_cycles: int | None = None,
    cycle_s: float = 0.0,
    log: Callable[[str], None] = print,
) -> MakerBot:
    """Run the maker loop for ``max_cycles`` steps, or forever if None."""
    bot = MakerBot(exchange, cfg, journal=journal, log=log)
    loops = 0
    while max_cycles is None or loops < max_cycles:
        loops += 1
        try:
            await bot.cycle()
        except ExchangeError as exc:
            log(f"cycle error: {exc.code}")
        except Exception as exc:  # keep the loop alive on adapter bugs
            log(f"cycle error: {type(exc).__name__}: {exc}")
        if cycle_s > 0 and (max_cycles is None or loops < max_cycles):
            await asyncio.sleep(cycle_s)
    return bot
