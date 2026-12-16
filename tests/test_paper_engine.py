import asyncio
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from quotesmith.config import PaperConfig, StrategyConfig
from quotesmith.engine import run_bot
from quotesmith.exchange import ExchangeError
from quotesmith.journal import Journal
from quotesmith.models import OrderRequest, Side
from quotesmith.paper import PaperExchange
from quotesmith.report import summarize


class PaperExchangeTests(unittest.TestCase):
    def test_post_only_rejects_crossing_limit(self):
        ex = PaperExchange(PaperConfig(), start_ms=0)
        snap = asyncio.run(ex.view())
        req = OrderRequest(
            "BTC/USDC", Side.BUY, snap.market.best_ask, Decimal("0.001"), post_only=True
        )
        with self.assertRaises(ExchangeError) as ctx:
            asyncio.run(ex.submit(req))
        self.assertEqual(ctx.exception.code, "post_only")

    def test_reduce_only_rejects_wrong_side(self):
        ex = PaperExchange(PaperConfig(), start_ms=0)
        asyncio.run(ex.view())
        req = OrderRequest(
            "BTC/USDC",
            Side.SELL,
            None,
            Decimal("0.001"),
            order_type="MARKET",
            post_only=False,
            reduce_only=True,
        )
        with self.assertRaises(ExchangeError) as ctx:
            asyncio.run(ex.submit(req))
        self.assertEqual(ctx.exception.code, "reduce_only")

    def test_round_trip_pnl_and_fees(self):
        cfg = PaperConfig(
            volatility_bps=Decimal("0"),
            spread_bps=Decimal("10"),
            taker_fee_bps=Decimal("10"),
            maker_fee_bps=Decimal("0"),
        )
        ex = PaperExchange(cfg, start_ms=0)
        snap = asyncio.run(ex.view())
        ask = snap.market.best_ask
        bid = snap.market.best_bid
        qty = Decimal("0.01")
        asyncio.run(
            ex.submit(
                OrderRequest(
                    "BTC/USDC", Side.BUY, None, qty, order_type="MARKET", post_only=False
                )
            )
        )
        asyncio.run(
            ex.submit(
                OrderRequest(
                    "BTC/USDC",
                    Side.SELL,
                    None,
                    qty,
                    order_type="MARKET",
                    post_only=False,
                    reduce_only=True,
                )
            )
        )
        acct = asyncio.run(ex.view()).account
        fees = (ask + bid) * qty * Decimal("10") / Decimal("10000")
        expected = (bid - ask) * qty - fees
        self.assertEqual(acct.position, Decimal("0"))
        self.assertIsNone(acct.entry_price)
        self.assertAlmostEqual(float(acct.realized_pnl), float(expected), places=6)
        self.assertAlmostEqual(float(acct.wallet_balance), float(cfg.start_balance + expected), places=6)


class EngineTests(unittest.TestCase):
    def test_paper_run_writes_journal_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "run.db"
            ex = PaperExchange(PaperConfig(seed=11), start_ms=0)
            journal = Journal(db)
            bot = asyncio.run(
                run_bot(
                    ex,
                    StrategyConfig(),
                    journal,
                    max_cycles=30,
                    log=lambda line: None,
                )
            )
            journal.close()
            self.assertEqual(bot.cycles, 30)
            summary = summarize(db)
            self.assertEqual(summary.snapshots, 30)
            self.assertGreater(summary.fills, 0)
            self.assertGreater(summary.maker_volume, 0)


if __name__ == "__main__":
    unittest.main()
