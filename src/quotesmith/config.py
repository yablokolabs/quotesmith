"""Configuration dataclasses and TOML loader."""
from __future__ import annotations

import tomllib
from dataclasses import MISSING, dataclass, field, fields
from decimal import Decimal
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class StrategyConfig:
    symbol: str = "BTC/USDC"
    quote_qty: Decimal = field(default_factory=lambda: Decimal("0.002"))
    max_position: Decimal = field(default_factory=lambda: Decimal("0.010"))
    edge_bps: Decimal = field(default_factory=lambda: Decimal("1.5"))
    skew_bps: Decimal = field(default_factory=lambda: Decimal("4"))
    hard_position: Decimal = field(default_factory=lambda: Decimal("0.016"))
    stop_loss: Decimal | None = field(default_factory=lambda: Decimal("-12"))
    pause_after_stop_s: int = 600
    quote_life_ms: int = 15_000
    requote_ticks: int = 12
    min_quote_life_ms: int = 1_500


@dataclass(frozen=True)
class PaperConfig:
    start_balance: Decimal = field(default_factory=lambda: Decimal("1000"))
    base_price: Decimal = field(default_factory=lambda: Decimal("50000"))
    tick_size: Decimal = field(default_factory=lambda: Decimal("0.01"))
    step_size: Decimal = field(default_factory=lambda: Decimal("0.0001"))
    spread_bps: Decimal = field(default_factory=lambda: Decimal("2"))
    volatility_bps: Decimal = field(default_factory=lambda: Decimal("5"))
    maker_fee_bps: Decimal = field(default_factory=lambda: Decimal("0"))
    taker_fee_bps: Decimal = field(default_factory=lambda: Decimal("2"))
    step_ms: int = 1_000
    seed: int = 7


@dataclass(frozen=True)
class RunConfig:
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    paper: PaperConfig = field(default_factory=PaperConfig)
    cycle_s: float = 1.0
    journal_path: str = "quotesmith.db"


def _convert(name: str, default: Any, value: Any) -> Any:
    if name == "stop_loss":
        if value in ("off", None, False):
            return None
        try:
            return Decimal(str(value))
        except ArithmeticError as exc:
            raise ValueError("expected a number or \"off\"") from exc
    if isinstance(default, Decimal):
        try:
            return Decimal(str(value))
        except ArithmeticError as exc:
            raise ValueError("expected a number") from exc
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError("expected true or false")
        return value
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("expected an integer")
        return value
    if isinstance(default, float):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("expected a number")
        return float(value)
    if isinstance(default, str):
        if not isinstance(value, str):
            raise ValueError("expected a string")
        return value
    return value


def _build(cls: type, raw: Any, section: str) -> Any:
    if not isinstance(raw, dict):
        raise ValueError(f"[{section}] must be a table")
    defaults = {}
    for f in fields(cls):
        if f.default is not MISSING:
            defaults[f.name] = f.default
        elif f.default_factory is not MISSING:
            defaults[f.name] = f.default_factory()
        else:
            defaults[f.name] = None
    unknown = set(raw) - set(defaults)
    if unknown:
        raise ValueError(f"unknown option(s) in [{section}]: {', '.join(sorted(unknown))}")
    values = {}
    for name, value in raw.items():
        try:
            values[name] = _convert(name, defaults[name], value)
        except ValueError as exc:
            raise ValueError(f"[{section}].{name}: {exc}") from exc
    return cls(**values)


def _validate(cfg: RunConfig) -> None:
    s, p = cfg.strategy, cfg.paper
    if s.quote_qty <= 0:
        raise ValueError("strategy.quote_qty must be positive")
    if s.max_position <= 0:
        raise ValueError("strategy.max_position must be positive")
    if s.hard_position < s.max_position:
        raise ValueError("strategy.hard_position must be at least max_position")
    if s.quote_life_ms <= 0:
        raise ValueError("strategy.quote_life_ms must be positive")
    if s.edge_bps < 0 or s.skew_bps < 0:
        raise ValueError("strategy.edge_bps and skew_bps must not be negative")
    if p.tick_size <= 0 or p.step_size <= 0:
        raise ValueError("paper.tick_size and paper.step_size must be positive")
    if p.base_price <= 0:
        raise ValueError("paper.base_price must be positive")
    if p.start_balance <= 0:
        raise ValueError("paper.start_balance must be positive")
    if p.step_ms <= 0:
        raise ValueError("paper.step_ms must be positive")
    if p.spread_bps <= 0:
        raise ValueError("paper.spread_bps must be positive")
    if cfg.cycle_s <= 0:
        raise ValueError("run.cycle_s must be positive")


def load_config(path: str | Path | None = None) -> RunConfig:
    """Load a TOML config file. Missing file or options use the defaults."""
    if path is None:
        cfg = RunConfig()
    else:
        file_path = Path(path)
        if not file_path.exists():
            raise FileNotFoundError(f"config not found: {file_path}")
        raw = tomllib.loads(file_path.read_text(encoding="utf-8"))
        unknown = set(raw) - {"strategy", "paper", "run"}
        if unknown:
            raise ValueError(f"unknown section(s): {', '.join(sorted(unknown))}")
        strategy = _build(StrategyConfig, raw.get("strategy", {}), "strategy")
        paper = _build(PaperConfig, raw.get("paper", {}), "paper")
        run_raw = raw.get("run", {})
        if not isinstance(run_raw, dict):
            raise ValueError("[run] must be a table")
        unknown_run = set(run_raw) - {"cycle_s", "journal_path"}
        if unknown_run:
            raise ValueError(f"unknown option(s) in [run]: {', '.join(sorted(unknown_run))}")
        cycle_s = run_raw.get("cycle_s", 1.0)
        if isinstance(cycle_s, bool) or not isinstance(cycle_s, (int, float)):
            raise ValueError("run.cycle_s must be a number")
        journal_path = run_raw.get("journal_path", "quotesmith.db")
        if not isinstance(journal_path, str):
            raise ValueError("run.journal_path must be a string")
        cfg = RunConfig(
            strategy=strategy,
            paper=paper,
            cycle_s=float(cycle_s),
            journal_path=journal_path,
        )
    _validate(cfg)
    return cfg
