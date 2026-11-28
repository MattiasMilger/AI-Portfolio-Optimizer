"""
Offline tests for the number-crunching parts of the app (no network, no API key).

Run from the project folder:
    python -m unittest discover -s tests
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import finance_engine as fe  # noqa: E402
import portfolio_io as pio   # noqa: E402


def _td(price, currency, **info):
    """Fake per-ticker data as returned by _fetch_ticker_data."""
    return {"price": price, "info": {"currency": currency, "name": info.pop("name", "X"), **info},
            "top_holdings": []}


def _pos(ticker, qty, avg, ccy):
    return {"ticker": ticker, "quantity": qty, "avg_buy_price": avg, "original_currency": ccy}


class CurrencyTests(unittest.TestCase):
    def test_pence_converted_to_pounds(self):
        self.assertEqual(fe.normalize_currency("GBp", 3643), ("GBP", 36.43))
        self.assertEqual(fe.normalize_currency("GBX", 100), ("GBP", 1.0))

    def test_rand_cents(self):
        self.assertEqual(fe.normalize_currency("ZAc", 65000), ("ZAR", 650.0))

    def test_plain_codes_unchanged(self):
        self.assertEqual(fe.normalize_currency("GBP", 36.43), ("GBP", 36.43))
        self.assertEqual(fe.normalize_currency("sek", 10), ("SEK", 10))


class ComputePositionTests(unittest.TestCase):
    def test_same_currency_matches_old_behaviour(self):
        p = fe.compute_position(_pos("ERIC-B.ST", 10, 100, "SEK"), _td(110, "SEK"), "SEK", {})
        self.assertAlmostEqual(p["current_value_base"], 1100)
        self.assertAlmostEqual(p["cost_basis_base"], 1000)
        self.assertAlmostEqual(p["pl_pct"], 10.0)
        self.assertTrue(p["fetch_ok"])

    def test_price_uses_quote_currency_not_paid_currency(self):
        # Bought AAPL with a SEK cost basis; yfinance quotes it in USD.
        rates = {("USD", "SEK"): 10.0}
        p = fe.compute_position(_pos("AAPL", 2, 1500, "SEK"), _td(200, "USD"), "SEK", rates)
        self.assertAlmostEqual(p["current_price_base"], 2000)   # 200 USD * 10
        self.assertAlmostEqual(p["cost_basis_base"], 3000)      # 2 * 1500 SEK
        self.assertAlmostEqual(p["pl_pct"], (4000 - 3000) / 3000 * 100)
        self.assertEqual(p["price_currency"], "USD")

    def test_uk_pence_quote(self):
        rates = {("GBP", "SEK"): 13.0}
        p = fe.compute_position(_pos("SHEL.L", 10, 30, "GBP"), _td(3643, "GBp"), "SEK", rates)
        self.assertAlmostEqual(p["current_price"], 36.43)
        self.assertAlmostEqual(p["current_price_base"], 36.43 * 13)
        self.assertAlmostEqual(p["cost_basis_base"], 10 * 30 * 13)

    def test_cost_basis_entered_in_pence(self):
        rates = {("GBP", "GBP"): 1.0}
        p = fe.compute_position(_pos("SHEL.L", 1, 3000, "GBX"), _td(3643, "GBp"), "GBP", rates)
        self.assertAlmostEqual(p["avg_buy_price_base"], 30.0)
        self.assertAlmostEqual(p["current_price_base"], 36.43)

    def test_missing_price_falls_back_to_cost(self):
        p = fe.compute_position(_pos("XYZ", 5, 20, "USD"), _td(None, "USD"), "USD", {})
        self.assertFalse(p["fetch_ok"])
        self.assertAlmostEqual(p["pl_abs"], 0)

    def test_unknown_quote_currency_assumes_paid_currency(self):
        p = fe.compute_position(_pos("XYZ", 1, 10, "EUR"), _td(12, ""), "EUR", {})
        self.assertAlmostEqual(p["current_price_base"], 12)


def _held(ticker, qty, price, name=None, sector="Tech", country="Sweden"):
    return {"ticker": ticker, "quantity": qty, "current_price_base": price,
            "current_value_base": qty * price, "company_name": name or ticker,
            "sector": sector, "country": country, "quote_type": "EQUITY",
            "price_currency": "SEK"}


class BuildPlanTests(unittest.TestCase):
    def setUp(self):
        self.portfolio = [_held("AAA", 10, 100), _held("BBB", 5, 50, sector="Energy")]

    def test_balanced_plan_and_holds(self):
        plan = fe.build_plan(
            [{"action": "SELL", "ticker": "AAA", "shares": 2, "reason": "r"},
             {"action": "BUY", "ticker": "BBB", "shares": 4, "reason": "r"}],
            self.portfolio, budget=0, allow_new=False, new_quotes={})
        self.assertAlmostEqual(plan["proceeds"], 200)
        self.assertAlmostEqual(plan["buy_cost"], 200)
        self.assertAlmostEqual(plan["net"], 0)
        self.assertEqual([h["ticker"] for h in plan["holds"]], ["BBB"])

    def test_overspend_is_trimmed(self):
        plan = fe.build_plan(
            [{"action": "BUY", "ticker": "BBB", "shares": 10, "reason": "r"}],
            self.portfolio, budget=120, allow_new=False, new_quotes={})
        self.assertEqual(plan["buys"][0]["shares"], 2)
        self.assertGreaterEqual(plan["net"], 0)
        self.assertTrue(plan["notes"])

    def test_cannot_sell_more_than_held(self):
        plan = fe.build_plan(
            [{"action": "SELL", "ticker": "BBB", "shares": 99, "reason": "r"}],
            self.portfolio, budget=0, allow_new=False, new_quotes={})
        self.assertEqual(plan["sells"][0]["shares"], 5)

    def test_new_ticker_blocked_when_not_requested(self):
        plan = fe.build_plan(
            [{"action": "BUY", "ticker": "NEW", "shares": 1, "reason": "r"}],
            self.portfolio, budget=1000, allow_new=False, new_quotes={})
        self.assertEqual(plan["buys"], [])

    def test_new_ticker_uses_live_quote(self):
        plan = fe.build_plan(
            [{"action": "BUY", "ticker": "new", "shares": 3, "reason": "r", "est_price": 999}],
            self.portfolio, budget=1000, allow_new=True,
            new_quotes={"NEW": {"price_base": 100.0, "company_name": "New Co"}})
        self.assertAlmostEqual(plan["buys"][0]["price"], 100.0)
        self.assertFalse(plan["buys"][0]["estimate"])

    def test_new_ticker_falls_back_to_estimate(self):
        plan = fe.build_plan(
            [{"action": "BUY", "ticker": "NEW", "shares": 3, "reason": "r", "est_price": 50}],
            self.portfolio, budget=1000, allow_new=True, new_quotes={"NEW": None})
        self.assertTrue(plan["buys"][0]["estimate"])

    def test_no_sell_and_rebuy_same_ticker(self):
        plan = fe.build_plan(
            [{"action": "SELL", "ticker": "AAA", "shares": 1, "reason": "r"},
             {"action": "BUY", "ticker": "AAA", "shares": 1, "reason": "r"}],
            self.portfolio, budget=0, allow_new=False, new_quotes={})
        self.assertEqual(plan["buys"], [])

    def test_invalid_actions_ignored(self):
        plan = fe.build_plan(
            [{"action": "ADD", "ticker": "AAA", "shares": 1},
             {"action": "BUY", "ticker": "AAA", "shares": 0}],
            self.portfolio, budget=0, allow_new=False, new_quotes={})
        self.assertEqual(plan["buys"], [])
        self.assertEqual(len(plan["holds"]), 2)

    def test_render_has_expected_sections(self):
        plan = fe.build_plan(
            [{"action": "SELL", "ticker": "AAA", "shares": 1, "reason": "trim"}],
            self.portfolio, budget=0, allow_new=False, new_quotes={})
        text = fe.render_plan(plan, "Because.", "SEK")
        self.assertIn("MY RECOMMENDATION", text)
        self.assertIn("Sell 1 share(s) of AAA (AAA) @ 100.00 SEK/share = 100.00 SEK proceeds - trim", text)
        self.assertIn("Hold BBB (BBB)", text)
        self.assertIn("CASH FLOW SUMMARY", text)
        self.assertIn("Because.", text)


class ExtractTradesTests(unittest.TestCase):
    def test_extracts_from_rendered_plan(self):
        portfolio = [_held("AAA", 10, 100), _held("BBB", 5, 50)]
        plan = fe.build_plan(
            [{"action": "SELL", "ticker": "AAA", "shares": 2, "reason": "trim - a lot"},
             {"action": "BUY", "ticker": "NEW", "shares": 1, "reason": "r", "est_price": 150}],
            portfolio, budget=0, allow_new=True, new_quotes={"NEW": None})
        t = fe.extract_trades(fe.render_plan(plan, "Why.", "SEK"))
        self.assertEqual(t["sells"], ["2 share(s) of AAA (AAA) @ 100.00 SEK/share = 200.00 SEK proceeds"])
        self.assertEqual(t["buys"], ["1 share(s) of NEW (NEW) @ ~150.00 SEK/share = ~150.00 SEK cost (AI price estimate)"])
        self.assertEqual(t["holds"], ["BBB (BBB)"])
        self.assertEqual(t["net"], "50.00 SEK")

    def test_error_text_returns_none(self):
        self.assertIsNone(fe.extract_trades("  All models failed. Per-model errors:"))


class AllocationTests(unittest.TestCase):
    def test_breakdown_percentages(self):
        rows = dict(fe.allocation_breakdown([("Tech", 75), ("Energy", 25), ("Tech", 0)]))
        self.assertAlmostEqual(rows["Tech"], 75.0)
        self.assertAlmostEqual(rows["Energy"], 25.0)

    def test_empty(self):
        self.assertEqual(fe.allocation_breakdown([]), [])

    def test_snapshot_renders(self):
        p = fe.compute_position(_pos("AAA", 1, 10, "SEK"), _td(12, "SEK", sector="Tech"), "SEK", {})
        text = fe.build_portfolio_snapshot([p], "SEK")
        self.assertIn("BY SECTOR", text)
        self.assertIn("Tech", text)


class PortfolioIOTests(unittest.TestCase):
    def test_roundtrip(self):
        positions = [_pos("AAPL", 2.5, 150.25, "USD"), _pos("ERIC-B.ST", 10, 80, "SEK")]
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.csv")
            pio.save_positions_csv(path, positions)
            self.assertEqual(pio.load_positions_csv(path), positions)

    def test_semicolon_and_decimal_comma(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.csv")
            with open(path, "w", encoding="utf-8") as f:
                f.write("Ticker;Qty;Avg Price;Currency\nlug.st;12;345,5;sek\nbad.st;;x;\n")
            loaded = pio.load_positions_csv(path)
        self.assertEqual(loaded[0], _pos("LUG.ST", 12.0, 345.5, "SEK"))
        self.assertIsNone(loaded[1]["quantity"])
        self.assertIsNone(loaded[1]["avg_buy_price"])

    def test_to_number(self):
        self.assertEqual(pio.to_number("1 000"), 1000.0)
        self.assertIsNone(pio.to_number(None))
        self.assertIsNone(pio.to_number("abc"))


if __name__ == "__main__":
    unittest.main()
