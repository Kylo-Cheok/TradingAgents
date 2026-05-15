import unittest
import pytest

from tradingagents.dataflows.akshare_data import (
    _is_a_share_ticker,
    _normalize_a_share_symbol,
)
from tradingagents.dataflows.interface import VENDOR_METHODS
from tradingagents.dataflows.a_stock_data import get_prefix


@pytest.mark.unit
class AShareTickerDetectionTests(unittest.TestCase):
    """Tests for A-share ticker auto-detection logic."""

    def test_pure_numeric_shenzhen(self):
        """Pure 6-digit Shenzhen codes should be detected."""
        self.assertTrue(_is_a_share_ticker("000001"))
        self.assertTrue(_is_a_share_ticker("300001"))

    def test_suffixed_shenzhen(self):
        """Shenzhen codes with .SZ suffix should be detected."""
        self.assertTrue(_is_a_share_ticker("000001.SZ"))
        self.assertTrue(_is_a_share_ticker("300001.SZ"))

    def test_suffixed_shanghai(self):
        """Shanghai codes with .SH or .SS suffix should be detected."""
        self.assertTrue(_is_a_share_ticker("600519.SH"))
        self.assertTrue(_is_a_share_ticker("600519.SS"))
        self.assertTrue(_is_a_share_ticker("688001.SH"))

    def test_prefixed_shanghai(self):
        """Shanghai codes with SH prefix should be detected."""
        self.assertTrue(_is_a_share_ticker("SH600519"))

    def test_beijing_exchange(self):
        """Beijing exchange codes should be detected."""
        self.assertTrue(_is_a_share_ticker("830799.BJ"))
        self.assertTrue(_is_a_share_ticker("430047"))

    def test_non_a_share_tickers(self):
        """Non-A-share tickers should not be detected."""
        self.assertFalse(_is_a_share_ticker("AAPL"))
        self.assertFalse(_is_a_share_ticker("SPY"))
        self.assertFalse(_is_a_share_ticker("0700.HK"))
        self.assertFalse(_is_a_share_ticker("CNC.TO"))
        self.assertFalse(_is_a_share_ticker("7203.T"))

    def test_normalize_removes_suffixes(self):
        """Normalization should strip exchange prefixes/suffixes."""
        self.assertEqual(_normalize_a_share_symbol("000001.SZ"), "000001")
        self.assertEqual(_normalize_a_share_symbol("600519.SH"), "600519")
        self.assertEqual(_normalize_a_share_symbol("600519.SS"), "600519")
        self.assertEqual(_normalize_a_share_symbol("SH600519"), "600519")
        self.assertEqual(_normalize_a_share_symbol("830799.BJ"), "830799")

    def test_normalize_lowercase_output(self):
        """Normalized output should be lowercase."""
        self.assertEqual(_normalize_a_share_symbol("000001"), "000001")


@pytest.mark.unit
class AStockDataVendorRegistrationTests(unittest.TestCase):
    """Tests that a_stock_data vendor is registered for core data methods."""

    def test_a_stock_data_registered_for_stock_data(self):
        self.assertIn("a_stock_data", VENDOR_METHODS["get_stock_data"])

    def test_a_stock_data_registered_for_indicators(self):
        self.assertIn("a_stock_data", VENDOR_METHODS["get_indicators"])

    def test_a_stock_data_registered_for_fundamentals(self):
        self.assertIn("a_stock_data", VENDOR_METHODS["get_fundamentals"])


@pytest.mark.unit
class ASharePrefixTests(unittest.TestCase):
    """Tests for get_prefix function."""

    def test_prefix_shanghai(self):
        """Shanghai codes should get 'sh' prefix."""
        self.assertEqual(get_prefix("600519"), "sh")
        self.assertEqual(get_prefix("688017"), "sh")

    def test_prefix_shenzhen(self):
        """Shenzhen codes should get 'sz' prefix."""
        self.assertEqual(get_prefix("000001"), "sz")
        self.assertEqual(get_prefix("300750"), "sz")

    def test_prefix_beijing(self):
        """Beijing codes should get 'bj' prefix."""
        self.assertEqual(get_prefix("830799"), "bj")
        self.assertEqual(get_prefix("430047"), "bj")


@pytest.mark.unit
class AkshareVendorRegistrationTests(unittest.TestCase):
    """Tests that akshare vendor is registered for all data methods."""

    def test_akshare_registered_for_stock_data(self):
        self.assertIn("akshare", VENDOR_METHODS["get_stock_data"])

    def test_akshare_registered_for_indicators(self):
        self.assertIn("akshare", VENDOR_METHODS["get_indicators"])

    def test_akshare_registered_for_fundamentals(self):
        self.assertIn("akshare", VENDOR_METHODS["get_fundamentals"])

    def test_akshare_registered_for_balance_sheet(self):
        self.assertIn("akshare", VENDOR_METHODS["get_balance_sheet"])

    def test_akshare_registered_for_cashflow(self):
        self.assertIn("akshare", VENDOR_METHODS["get_cashflow"])

    def test_akshare_registered_for_income_statement(self):
        self.assertIn("akshare", VENDOR_METHODS["get_income_statement"])

    def test_akshare_registered_for_news(self):
        self.assertIn("akshare", VENDOR_METHODS["get_news"])

    def test_akshare_registered_for_global_news(self):
        self.assertIn("akshare", VENDOR_METHODS["get_global_news"])

    def test_akshare_registered_for_insider_transactions(self):
        self.assertIn("akshare", VENDOR_METHODS["get_insider_transactions"])


if __name__ == "__main__":
    unittest.main()
