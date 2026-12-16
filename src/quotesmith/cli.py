"""Command line interface: run the paper bot, inspect a run, or check a config."""
from __future__ import annotations

import argparse
import asyncio
import sqlite3
import sys
from dataclasses import replace
from decimal import Decimal

from . import __version__
from .config import RunConfig, load_config
from .engine import run_bot
from .journal import Journal
from .models import AccountState, MarketView
from .numbers import ceil_to_step, floor_to_step
from .paper import PaperExchange
from .report import Summary, summarize
from .strategy import target_quotes


class ThrottledLog:
    """Print every Nth line, plus lines with errors or risk events."""

    def __init__(self, every: int = 50) -> None:
        self.every = max(1, every)
        self.count = 0

    def __call__(self, line: str) -> None:
        self.count += 1
        important = any(tag in line for tag in ("STOP", "error", "recovered"))
        if self.count == 1 or self.count % self.every == 0 or important:
            print(line, flush=True)


def _load_config(args: argparse.Namespace) -> RunConfig:
    cfg = load_config(getattr(args, "config", None))
    db = getattr(args, "db", None)
    if db:
        cfg = replace(cfg, journal_path=db)
    return cfg


def _print_summary(summary: Summary, source: str | None = None) -> None:
    if source:
        print(f"journal: {source}")
    print(f"snapshots: {summary.snapshots} | fills: {summary.fills}")
    print(
        f"equity: {summary.start_equity:.4f} -> {summary.end_equity:.4f} "
        f"({summary.return_pct:+.3f}%)"
    )
    print(
        f"maker volume: {summary.maker_volume:.4f} | "
        f"taker volume: {summary.taker_volume:.4f} | fees: {summary.fees:.4f}"
    )
    print(f"max drawdown: {summary.max_drawdown_pct:.3f}%")
    print(f"position range: {summary.min_position} .. {summary.max_position}")


def cmd_run(args: argparse.Namespace) -> int:
    cfg = _load_config(args)
    if args.seed is not None:
        cfg = replace(cfg, paper=replace(cfg.paper, seed=args.seed))
    if args.steps < 0:
        print("run error: --steps must be 0 (forever) or a positive number", file=sys.stderr)
        return 2
    steps = None if args.steps == 0 else args.steps
    cycle_s = cfg.cycle_s if steps is None else 0.0
    exchange = PaperExchange(cfg.paper, symbol=cfg.strategy.symbol)
    journal = Journal(cfg.journal_path)
    log = ThrottledLog(every=args.log_every)
    shown_steps = "until Ctrl+C" if steps is None else str(steps)
    print(
        f"quotesmith {__version__} paper run: symbol={cfg.strategy.symbol} "
        f"steps={shown_steps} journal={cfg.journal_path}"
    )
    try:
        asyncio.run(
            run_bot(
                exchange,
                cfg.strategy,
                journal,
                max_cycles=steps,
                cycle_s=cycle_s,
                log=log,
            )
        )
    except KeyboardInterrupt:
        print("stopped by user")
    finally:
        exchange.close()
        journal.close()
    summary = summarize(cfg.journal_path)
    _print_summary(summary)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    try:
        cfg = _load_config(args)
        summary = summarize(cfg.journal_path)
    except (FileNotFoundError, ValueError, sqlite3.Error) as exc:
        print(f"report error: {exc}", file=sys.stderr)
        return 1
    _print_summary(summary, source=cfg.journal_path)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    try:
        cfg = _load_config(args)
    except (FileNotFoundError, ValueError) as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 1
    s, p = cfg.strategy, cfg.paper
    tick = p.tick_size
    half = p.base_price * p.spread_bps / Decimal("20000")
    bid = floor_to_step(p.base_price - half, tick)
    ask = ceil_to_step(p.base_price + half, tick)
    if ask <= bid:
        ask = bid + tick
    view = MarketView(
        symbol=s.symbol,
        mark_price=p.base_price,
        bids=[(bid, Decimal("1"))],
        asks=[(ask, Decimal("1"))],
        tick_size=tick,
        step_size=p.step_size,
        at_ms=0,
    )
    print(f"config ok: symbol={s.symbol} sample bid={bid} ask={ask} mark={p.base_price}")
    scenarios = (
        ("flat", Decimal("0")),
        ("long max", s.max_position),
        ("short max", -s.max_position),
    )
    for label, pos in scenarios:
        quotes = target_quotes(view, AccountState(position=pos), s)
        parts = [f"{side.value}={quotes[side]}" for side in quotes]
        print(f"{label} (pos={pos}): " + (" ".join(parts) if parts else "no quotes"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="quotesmith",
        description="Reference market-making bot with a built-in paper exchange.",
    )
    parser.add_argument("--version", action="version", version=f"quotesmith {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="run the maker bot on the paper exchange")
    run.add_argument("--config", help="path to a TOML config file")
    run.add_argument("--db", help="journal database path (overrides config)")
    run.add_argument("--steps", type=int, default=600, help="cycles to run; 0 runs until Ctrl+C")
    run.add_argument("--seed", type=int, help="random seed for the paper market")
    run.add_argument("--log-every", type=int, default=50, help="print one status line every N cycles")
    run.set_defaults(func=cmd_run)

    report = sub.add_parser("report", help="print summary statistics from a journal")
    report.add_argument("--config", help="path to a TOML config file")
    report.add_argument("--db", help="journal database path (overrides config)")
    report.set_defaults(func=cmd_report)

    check = sub.add_parser("check", help="validate a config and show sample quotes")
    check.add_argument("--config", help="path to a TOML config file")
    check.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
