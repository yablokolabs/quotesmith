"""Pure quote and risk logic. No I/O, so it is easy to test and reuse."""
from __future__ import annotations

from decimal import Decimal

from .config import StrategyConfig
from .models import AccountState, MarketView, Side
from .numbers import ceil_to_step, floor_to_step

BPS = Decimal("10000")


def unrealized_pnl(account: AccountState, mark: Decimal) -> Decimal:
    if account.position == 0 or account.entry_price is None:
        return Decimal("0")
    return account.position * (mark - account.entry_price)


def total_pnl(account: AccountState, mark: Decimal) -> Decimal:
    return account.realized_pnl + unrealized_pnl(account, mark)


def risk_stop(account: AccountState, mark: Decimal, cfg: StrategyConfig) -> str | None:
    """Return a reason string if the bot must flatten and pause, else None."""
    pnl = total_pnl(account, mark)
    if cfg.stop_loss is not None and pnl <= cfg.stop_loss:
        return f"stop loss hit: pnl={pnl:.4f} <= {cfg.stop_loss}"
    if abs(account.position) >= cfg.hard_position:
        return f"hard position limit: pos={account.position} >= {cfg.hard_position}"
    return None


def target_quotes(
    view: MarketView, account: AccountState, cfg: StrategyConfig
) -> dict[Side, Decimal]:
    """Return the resting price the bot wants on each side (empty if none)."""
    best_bid, best_ask = view.best_bid, view.best_ask
    if best_bid is None or best_ask is None or best_bid >= best_ask:
        return {}
    tick = view.tick_size
    mark = view.mark_price
    pos = account.position
    inv = max(Decimal("-1"), min(Decimal("1"), pos / cfg.max_position))
    fair = mark * (Decimal("1") - inv * cfg.skew_bps / BPS)
    edge = fair * cfg.edge_bps / BPS
    bid_px = min(floor_to_step(fair - edge, tick), best_ask - tick)
    ask_px = max(ceil_to_step(fair + edge, tick), best_bid + tick)
    want: dict[Side, Decimal] = {}
    if pos < cfg.max_position:
        want[Side.BUY] = bid_px
    if pos > -cfg.max_position:
        want[Side.SELL] = ask_px
    return want
