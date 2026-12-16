# Quotesmith

A reference market-making bot with a built-in paper exchange and a small
pluggable venue interface.

Quotesmith posts one limit order on each side of the book, keeps its inventory
within a cap, and stops trading when losses hit a limit. It runs on a simulated
exchange by default, so you can study and test the full loop without API keys
or real money.

**What it is not:** a profitable trading system or financial advice. The
simulator uses a simple random-walk price and full fills. Real markets add
fees, latency, partial fills, and adverse selection. Always test on real data
and a venue testnet before you risk money.

## Architecture

![Quotesmith architecture: CLI, bot engine, strategy, exchange interface, paper exchange, journal, and report](docs/architecture.png)

The engine owns the cycle. It reads a snapshot through the exchange interface,
records data to the SQLite journal, asks the strategy module for quotes and risk
checks, and sends orders to the exchange. The paper exchange is the default
venue. A real venue adapter can implement the same interface.

## Quickstart

Requires Python 3.11 or newer. There are no runtime dependencies.

```bash
# Run 600 cycles on the paper exchange (fast, no sleeps)
PYTHONPATH=src python3 -m quotesmith run

# Check a config and print sample quotes
PYTHONPATH=src python3 -m quotesmith check --config config.example.toml

# Show summary statistics from the journal
PYTHONPATH=src python3 -m quotesmith report --db quotesmith.db

# Run until Ctrl+C at one cycle per second
PYTHONPATH=src python3 -m quotesmith run --steps 0 --config config.example.toml
```

Install it as a package to get the `quotesmith` command:

```bash
pip install -e .
quotesmith run --steps 200 --seed 3
```

## How it works

Each cycle the bot reads the account and the order book, then:

1. Records a snapshot and any new fills in a SQLite journal.
2. Checks risk rules. If the loss limit is hit or the position passes the hard
   cap, it cancels all orders, sends a reduce-only market order to flatten, and
   pauses.
3. Computes a fair price from the mark price, shifted against inventory, and
   places post-only quotes at a fixed edge from it. Quotes are clamped inside
   the spread so they never cross the book.
4. Keeps a live quote if it is fresh and close to the target. Cancels and
   replaces every other quote.

The math lives in `strategy.py` as pure functions (`target_quotes`, `risk_stop`)
and has no I/O.

## Commands

| Command | Purpose |
| --- | --- |
| `quotesmith run` | Run the bot on the paper exchange. Options: `--steps`, `--seed`, `--db`, `--config`, `--log-every`. |
| `quotesmith report` | Print equity, return, fees, volume, drawdown, and position range from a journal. |
| `quotesmith check` | Validate a config and show target quotes at flat, long, and short inventory. |

`--steps 0` runs forever and sleeps `cycle_s` between cycles. A positive step
count runs as fast as possible.

## Configuration

See `config.example.toml` for all options and their defaults.

- `[strategy]`: symbol, quote size, inventory cap, edge and skew in basis points
  (1 bp = 0.01%), stop loss, pause time, and quote lifetime.
- `[paper]`: starting balance, price settings, fees, random seed, and step time.
- `[run]`: live cycle delay and journal path.

Set `stop_loss = "off"` to disable the stop loss.

## Connect a real exchange

Implement the `Exchange` interface in `src/quotesmith/exchange.py`:

- `async view() -> Snapshot`: return account state, top of book, tick and step
  size, live orders, and recent fills. Use venue time in `at_ms` fields.
- `async submit(request, lifetime_ms) -> Order`: place a limit or market order.
  Raise `ExchangeError` with a short `code` on rejection.
- `async cancel(order_id, lifetime_ms) -> Order`: cancel a live order.
- `has_pending_request()` / `recover_original()`: optional hooks for networks
  where a timed-out request may still have reached the venue.

Fill ids must be unique within one session. Keep API keys in environment
variables or a secret store, never in the config file or the journal.

## Project layout

```
src/quotesmith/
  models.py     data types: orders, fills, account, market view
  exchange.py   abstract Exchange interface and ExchangeError
  paper.py      in-memory simulator with synthetic order book
  strategy.py   pure quote and risk functions
  engine.py     bot loop: recovery, risk stop, cancel/replace
  journal.py    SQLite storage for snapshots and fills
  report.py     summary statistics from a journal
  config.py     TOML config loader and validation
  cli.py        run, report, and check commands
tests/          unit tests (standard library unittest)
```

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Roadmap

- Paper feed from public exchange order books.
- One tested exchange adapter (REST and WebSocket).
- Partial fills and queue position in the simulator.
- Backtest mode over recorded market data.

## License

MIT. See `LICENSE`.

## Risk notice

This software is for research and education. Market making can lose money
quickly. You are responsible for your own funds, keys, venue rules, and local
laws. Nothing here is financial advice.
