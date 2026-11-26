"""Unit tests for Manulife Parser."""

from pathlib import Path

import pytest

from src.core.parsers.manulife import ManulifeParser

FIXTURES_DIR = Path(__file__).parent / "data"


def test_parse_fixture_manulife_file():
  fixture_file = FIXTURES_DIR / "sample_manulife.txt"
  assert fixture_file.exists(), f"Missing fixture file {fixture_file}"

  parser = ManulifeParser()
  positions = parser.parse_file(fixture_file)
  assert len(positions) == 2

  p1 = positions[0]
  assert p1.symbol == "ML_8322"
  assert p1.currency == "CAD"
  assert p1.market_value == pytest.approx(100000.0)
  assert p1.quantity == pytest.approx(50.0 + 950.0)
  assert p1.close_price == pytest.approx(100.0)

  p2 = positions[1]
  assert p2.symbol == "ML_8321"
  assert p2.currency == "CAD"
  assert p2.market_value == pytest.approx(50000.0)
  assert p2.quantity == pytest.approx(1000.0)
  assert p2.close_price == pytest.approx(50.0)

  total_cad = sum(p.market_value for p in positions)
  assert total_cad == pytest.approx(150000.0)


def test_parse_string_content():
  sample_text = """Investment details
Current value: $10,000.00
Breakdown by investments
Image icon 9999 - Custom Index Fund
Contribution category	Number	Unit value	Current value ($)
Member required	100.00	100.00	10,000.00
  TOTAL	$10,000.00
"""
  parser = ManulifeParser()
  positions = parser.parse_text(sample_text)
  assert len(positions) == 1
  assert positions[0].symbol == "ML_9999"
  assert positions[0].market_value == pytest.approx(10000.0)
  # Cost basis / P&L are not reported by the statement: unknown, never market value.
  assert positions[0].cost_basis is None
  assert positions[0].unrealized_pl is None


def test_year_ranges_are_not_fund_headers():
  sample_text = """Statement period 2025 - 2026
2026 - 2027 contribution year
Image icon 1234 - Synthetic Balanced Fund
Contribution category	Number	Unit value	Current value ($)
Member required	10.00	20.000	200.00
  TOTAL	$200.00
"""
  parser = ManulifeParser()
  positions = parser.parse_text(sample_text)
  assert [p.symbol for p in positions] == ["ML_1234"]
  assert parser.warnings == []


def test_reconciliation_mismatch_warns(caplog):
  sample_text = """Image icon 4321 - Synthetic Bond Fund
Member required	10.00	20.000	250.00
  TOTAL	$300.00
"""
  parser = ManulifeParser()
  with caplog.at_level("WARNING"):
    positions = parser.parse_text(sample_text)
  assert positions[0].market_value == pytest.approx(300.0)
  assert len(parser.warnings) == 2  # units x price != value, and rows != TOTAL
  assert "4321" in caplog.text
