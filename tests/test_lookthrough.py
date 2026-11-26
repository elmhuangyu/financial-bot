"""Unit tests for ETF Look-Through Engine (all market data mocked)."""

import pytest

from src.core.lookthrough import (
  RESIDUAL_FUND_REMAINDER,
  RESIDUAL_NON_STOCK,
  RESIDUAL_UNRECONCILED,
  SECTOR_CASH,
  SECTOR_FIXED_INCOME,
  SECTOR_UNATTRIBUTED,
  ETFConstituentProfile,
  ETFLookThroughEngine,
)
from src.core.models import EnrichedHolding
from tests.fakes import FakeFundsData, FakeTicker, FakeTickerFactory


def _holding(symbol, value, subclass, asset_class="US Equities", sector="Other", **kw):
  return EnrichedHolding(
    source="TEST",
    account_id="A1",
    account_label="Test",
    owner="Owner",
    account_type="Taxable",
    tax_treatment="Taxable",
    symbol=symbol,
    asset_name=kw.pop("name", symbol),
    asset_class=asset_class,
    asset_subclass=subclass,
    sector=sector,
    industry="Other",
    currency="USD",
    quantity=1.0,
    close_price_local=value,
    cost_basis_local=value,
    market_value_local=value,
    unrealized_pl_local=0.0,
    market_value_usd=value,
    cost_basis_usd=value,
    unrealized_pl_usd=0.0,
    market_value_cad=value,
    cost_basis_cad=value,
    unrealized_pl_cad=0.0,
    **kw,
  )


@pytest.fixture
def custom_profiles():
  return {
    "FUND_A": ETFConstituentProfile(
      symbol="FUND_A",
      sector_weights={"Technology": 0.374, "Financial Services": 0.122},
      top_holdings={"CHIP": ("Chipco Corp", 0.0754)},
    )
  }


def _base_holdings():
  return [
    _holding("CHIP", 1000.0, "Individual Stock", sector="Technology", name="Chipco Corp"),
    _holding("FUND_A", 10000.0, "Index Mutual Fund", sector="Broad Market / Diversified"),
  ]


def test_custom_fund_profile(custom_profiles):
  engine = ETFLookThroughEngine(
    custom_fund_profiles=custom_profiles, ticker_factory=lambda s: 1 / 0
  )
  profile = engine.get_etf_profile("FUND_A")
  assert profile.sector_weights["Technology"] == pytest.approx(0.374)
  assert "CHIP" in profile.top_holdings


def test_compute_sector_lookthrough_reconciles(custom_profiles):
  engine = ETFLookThroughEngine(custom_fund_profiles=custom_profiles)
  allocs = engine.compute_sector_lookthrough(_base_holdings(), 11000.0)
  by_sector = {a.sector: a for a in allocs}

  tech = by_sector["Technology"]
  assert tech.direct_value_usd == pytest.approx(1000.0)
  assert tech.indirect_value_usd == pytest.approx(3740.0)
  assert tech.total_value_usd == pytest.approx(4740.0)
  # The 50.4% of the fund not covered by sector weights is explicit, not dropped.
  assert by_sector[SECTOR_UNATTRIBUTED].total_value_usd == pytest.approx(5040.0)
  assert sum(a.total_value_usd for a in allocs) == pytest.approx(11000.0)
  assert sum(a.pct_of_portfolio for a in allocs) == pytest.approx(100.0)


def test_sector_lookthrough_splits_bond_and_cash_sleeves():
  fd = FakeFundsData(
    sector_weightings={"technology": 0.5, "healthcare": 0.5},
    asset_classes={"stockPosition": 0.6, "bondPosition": 0.35, "cashPosition": 0.05},
  )
  factory = FakeTickerFactory({"BAL": FakeTicker(funds_data=fd)})
  engine = ETFLookThroughEngine(ticker_factory=factory)
  holdings = [
    _holding("BAL", 1000.0, "Mutual Fund", is_fund=True),
    _holding("USD.CASH", 200.0, "Cash", asset_class="Cash & Equivalents", sector="Cash"),
    _holding("SHRT", -300.0, "Individual Stock", sector="Energy"),
  ]
  allocs = {a.sector: a.total_value_usd for a in engine.compute_sector_lookthrough(holdings)}
  assert allocs["Technology"] == pytest.approx(300.0)
  assert allocs["Healthcare"] == pytest.approx(300.0)
  assert allocs[SECTOR_FIXED_INCOME] == pytest.approx(350.0)
  assert allocs[SECTOR_CASH] == pytest.approx(50.0 + 200.0)
  assert allocs["Energy"] == pytest.approx(-300.0)  # shorts are not silently skipped
  assert sum(allocs.values()) == pytest.approx(900.0)


def test_sector_lookthrough_reports_unreconciled_total(custom_profiles):
  engine = ETFLookThroughEngine(custom_fund_profiles=custom_profiles)
  allocs = engine.compute_sector_lookthrough(_base_holdings(), 12000.0)
  assert sum(a.total_value_usd for a in allocs) == pytest.approx(12000.0)


def test_compute_stock_lookthrough_with_residuals(custom_profiles):
  engine = ETFLookThroughEngine(custom_fund_profiles=custom_profiles)
  holdings = [
    *_base_holdings(),
    _holding("USD.CASH", 500.0, "Cash", asset_class="Cash & Equivalents", sector="Cash"),
  ]
  exposures = engine.compute_stock_lookthrough(holdings, 12000.0)
  by_sym = {e.symbol: e for e in exposures}

  chip = by_sym["CHIP"]
  assert chip.direct_value_usd == pytest.approx(1000.0)
  assert chip.indirect_value_usd == pytest.approx(754.0)
  assert chip.total_value_usd == pytest.approx(1754.0)
  assert "FUND_A" in chip.etf_contributors

  assert by_sym[RESIDUAL_FUND_REMAINDER].total_value_usd == pytest.approx(10000.0 - 754.0)
  assert by_sym[RESIDUAL_NON_STOCK].total_value_usd == pytest.approx(500.0)
  assert by_sym[RESIDUAL_UNRECONCILED].total_value_usd == pytest.approx(500.0)
  assert all(e.is_residual for e in exposures if e.symbol.startswith("__"))
  assert not exposures[0].is_residual  # real exposures sort before residual buckets
  assert sum(e.total_value_usd for e in exposures) == pytest.approx(12000.0)


def test_share_classes_merged_generically_by_issuer():
  fd = FakeFundsData(
    holdings=[
      ("SYNA", "Synthco Inc Class A", 0.05),
      ("SYNC", "Synthco Inc Class C", 0.04),
      ("DUAL-B", "Dualco Corp Class B", 0.02),
    ]
  )
  factory = FakeTickerFactory({"IDX": FakeTicker(funds_data=fd)})
  engine = ETFLookThroughEngine(ticker_factory=factory)
  holdings = [
    _holding("SYNA", 100.0, "Individual Stock", name="Synthco Inc."),
    _holding("DUAL B", 50.0, "Individual Stock", name="Dualco Corporation"),
    _holding("IDX", 1000.0, "Broad Index ETF", is_fund=True),
  ]
  exposures = {e.symbol: e for e in engine.compute_stock_lookthrough(holdings)}
  synth = exposures["SYNA/SYNC"]
  assert synth.direct_value_usd == pytest.approx(100.0)
  assert synth.indirect_value_usd == pytest.approx(90.0)
  dual = exposures["DUAL-B"]  # IBKR "DUAL B" == Yahoo "DUAL-B"
  assert dual.total_value_usd == pytest.approx(70.0)


def test_profile_failure_not_cached(caplog):
  factory = FakeTickerFactory({"IDX": ConnectionError("offline")})
  engine = ETFLookThroughEngine(ticker_factory=factory)
  with caplog.at_level("WARNING"):
    p1 = engine.get_etf_profile("IDX")
  assert not p1.resolved
  assert "IDX" in caplog.text

  factory.tickers["IDX"] = FakeTicker(funds_data=FakeFundsData(sector_weightings={"energy": 1.0}))
  p2 = engine.get_etf_profile("IDX")
  assert p2.resolved
  assert p2.sector_weights == {"Energy": 1.0}
  engine.get_etf_profile("IDX")
  assert factory.calls == ["IDX", "IDX"]  # second success served from cache


def test_unresolved_fund_falls_back_to_declared_sector():
  engine = ETFLookThroughEngine(ticker_factory=FakeTickerFactory({}))
  holdings = [_holding("PRIV", 1000.0, "Mutual Fund", sector="Broad Market", is_fund=True)]
  allocs = engine.compute_sector_lookthrough(holdings)
  assert [(a.sector, a.total_value_usd) for a in allocs] == [("Broad Market", 1000.0)]
