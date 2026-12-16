import unittest
from decimal import Decimal
from pathlib import Path

from quotesmith.config import StrategyConfig, load_config
from quotesmith.models import AccountState, MarketView, Side
from quotesmith.strategy import risk_stop, target_quotes


def make_book(bid="49990.00", ask="50010.00", mark="50000.00"):
    return MarketView(
        symbol="BTC/USDC",
        mark_price=Decimal(mark),
        bids=[(Decimal(bid), Decimal("1"))],
        asks=[(Decimal(ask), Decimal("1"))],
        tick_size=Decimal("0.01"),
        step_size=Decimal("0.0001"),
        at_ms=0,
    )


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.cfg = StrategyConfig()

    def test_flat_quotes_stay_inside_spread(self):
        quotes = target_quotes(make_book(), AccountState(), self.cfg)
        self.assertEqual(set(quotes), {Side.BUY, Side.SELL})
        self.assertLess(quotes[Side.BUY], quotes[Side.SELL])
        self.assertGreaterEqual(quotes[Side.BUY], Decimal("49980.00"))
        self.assertLessEqual(quotes[Side.BUY], Decimal("50000.00"))
        self.assertGreaterEqual(quotes[Side.SELL], Decimal("50000.00"))
        self.assertLessEqual(quotes[Side.SELL], Decimal("50020.00"))

    def test_long_inventory_skews_down_and_stops_buying(self):
        acct = AccountState(position=self.cfg.max_position)
        quotes = target_quotes(make_book(), acct, self.cfg)
        self.assertNotIn(Side.BUY, quotes)
        self.assertIn(Side.SELL, quotes)
        flat_ask = target_quotes(make_book(), AccountState(), self.cfg)[Side.SELL]
        self.assertLess(quotes[Side.SELL], flat_ask)

    def test_short_inventory_skews_up_and_stops_selling(self):
        acct = AccountState(position=-self.cfg.max_position)
        quotes = target_quotes(make_book(), acct, self.cfg)
        self.assertNotIn(Side.SELL, quotes)
        self.assertIn(Side.BUY, quotes)
        flat_bid = target_quotes(make_book(), AccountState(), self.cfg)[Side.BUY]
        self.assertGreater(quotes[Side.BUY], flat_bid)

    def test_crossed_or_empty_book_gives_no_quotes(self):
        crossed = make_book(bid="50020.00", ask="50010.00")
        self.assertEqual(target_quotes(crossed, AccountState(), self.cfg), {})
        empty = MarketView(
            "BTC/USDC", Decimal("50000"), [], [], Decimal("0.01"), Decimal("0.0001"), 0
        )
        self.assertEqual(target_quotes(empty, AccountState(), self.cfg), {})

    def test_risk_stop_triggers_on_loss_and_hard_position(self):
        acct = AccountState(
            position=Decimal("0.010"),
            entry_price=Decimal("50000"),
            realized_pnl=Decimal("0"),
        )
        self.assertIsNone(risk_stop(acct, Decimal("50000"), self.cfg))
        self.assertIsNotNone(risk_stop(acct, Decimal("48500"), self.cfg))  # loss = -15
        big = AccountState(position=self.cfg.hard_position)
        self.assertIsNotNone(risk_stop(big, Decimal("50000"), self.cfg))
        disabled = StrategyConfig(stop_loss=None)
        self.assertIsNone(risk_stop(acct, Decimal("48500"), disabled))


class ConfigTests(unittest.TestCase):
    def test_example_config_loads(self):
        root = Path(__file__).resolve().parents[1]
        cfg = load_config(root / "config.example.toml")
        self.assertEqual(cfg.strategy.symbol, "BTC/USDC")
        self.assertEqual(cfg.strategy.stop_loss, Decimal("-12"))
        self.assertEqual(cfg.paper.maker_fee_bps, Decimal("0"))

    def test_unknown_option_is_rejected(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.toml"
            path.write_text("[strategy]\nnot_a_real_option = 1\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_config(path)


if __name__ == "__main__":
    unittest.main()
