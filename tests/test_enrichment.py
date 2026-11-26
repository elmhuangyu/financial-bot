"""Unit tests for Holding Enrichment (all market data mocked)."""

import pytest

from src.core.enrichment import HoldingEnricher, region_from_fund_category
from src.core.market_data import normalize_issuer_name, resolve_market_symbol
from src.core.models import Account, AssetClass, MissingFXRateError, Position, TaxTreatment
from tests.fakes import FakeFundsData, FakeTicker, FakeTickerFactory

FX = {"USD": 1.0, "CAD": 0.75, "EUR": 1.10}


def _pos(symbol, currency="USD", category="Stocks", value=1000.0, qty=10.0, **kw) -> Position:
  return Position(
    source="IBKR",
    account_id=kw.pop("account_id", "ACC1"),
    symbol=symbol,
    asset_category=category,
    currency=currency,
    quantity=qty,
    cost_basis=kw.pop("cost_basis", value * 0.8),
    close_price=value / qty if qty else 0.0,
    market_value=value,
    unrealized_pl=kw.pop("unrealized_pl", value * 0.2),
    **kw,
  )


def _fund(category, quote_type="ETF", asset_classes=None, name="Synthetic Fund"):
  return FakeTicker(
    info={"quoteType": quote_type, "shortName": name},
    funds_data=FakeFundsData(
      fund_overview={"legalType": "Exchange Traded Fund", "categoryName": category},
      asset_classes=asset_classes or {"stockPosition": 0.99, "cashPosition": 0.01},
    ),
  )


def _stock(name, country, sector="Technology", industry="Software"):
  return FakeTicker(
    info={
      "quoteType": "EQUITY",
      "shortName": name,
      "country": country,
      "sector": sector,
      "industry": industry,
    }
  )


# --------------------------------------------------------------------------------------------------
# Symbol resolution
# --------------------------------------------------------------------------------------------------


def test_resolve_market_symbol_generic_rules():
  assert resolve_market_symbol("BRK B", currency="USD") == "BRK-B"
  assert resolve_market_symbol("XYZ", currency="CAD") == "XYZ.TO"
  assert resolve_market_symbol("ABC.B", currency="CAD") == "ABC-B.TO"
  assert resolve_market_symbol("XYZ", currency="CAD", listing_exchange="VENTURE") == "XYZ.V"
  assert resolve_market_symbol("XYZ.TO", currency="CAD") == "XYZ.TO"
  assert resolve_market_symbol("XYZ", currency="EUR") == "XYZ"  # ambiguous -> unchanged
  assert resolve_market_symbol("OLD", overrides={"OLD": "NEW"}) == "NEW"


def test_normalize_issuer_name_share_classes():
  a = normalize_issuer_name("Synthco Holdings Inc Class A")
  c = normalize_issuer_name("Synthco Holdings Inc. Class C")
  plain = normalize_issuer_name("Synthco Holdings Inc.")
  assert a == c == plain == "synthco holdings"


def test_region_from_fund_category():
  assert region_from_fund_category("Large Blend") == AssetClass.US_EQUITIES
  assert region_from_fund_category("U.S. Equity") == AssetClass.US_EQUITIES
  assert region_from_fund_category("Canadian Equity") == AssetClass.CANADIAN_EQUITIES
  assert region_from_fund_category("Foreign Large Blend") == AssetClass.INTERNATIONAL_EQUITIES
  assert region_from_fund_category("Technology") is None


# --------------------------------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------------------------------


def test_enrich_crypto_fund_from_category_metadata():
  account_map = {
    "U1/tfsa": Account(
      account_id="U1/tfsa",
      name="Test Owner",
      owner="Test Owner",
      account_type="TFSA",
      tax_treatment=TaxTreatment.TAX_FREE,
      label="Owner TFSA",
    )
  }
  factory = FakeTickerFactory({"CRYP": _fund("Digital Assets", name="Synthetic Coin Trust")})
  enricher = HoldingEnricher(account_map=account_map, ticker_factory=factory)
  enriched = enricher.enrich_position(_pos("CRYP", value=4500.0, account_id="U1/tfsa"), FX)

  assert enriched.asset_class == AssetClass.DIGITAL_ASSETS
  assert enriched.asset_subclass == "Crypto ETF"
  assert enriched.sector == "Digital Assets"
  assert enriched.owner == "Test Owner"
  assert enriched.tax_treatment == "Tax-Free"
  assert enriched.market_value_usd == pytest.approx(4500.0)
  assert enriched.market_value_cad == pytest.approx(6000.0)  # 4500 / 0.75
  assert enriched.metadata_resolved


def test_enrich_with_custom_overrides_skips_lookup():
  custom_overrides = {
    "PRIVATE_FUND_1": {
      "name": "Custom Private Pension Fund",
      "asset_class": "International Equities",
      "asset_subclass": "Index Mutual Fund",
      "sector": "Broad Market / Diversified",
      "industry": "Global Index",
    }
  }
  factory = FakeTickerFactory({})
  enricher = HoldingEnricher(custom_overrides=custom_overrides, ticker_factory=factory)
  enriched = enricher.enrich_position(
    _pos("PRIVATE_FUND_1", currency="CAD", category="Funds", value=5000.0), FX
  )
  assert enriched.asset_name == "Custom Private Pension Fund"
  assert enriched.asset_class == "International Equities"
  assert enriched.is_fund
  assert enriched.market_value_usd == pytest.approx(3750.0)
  assert factory.calls == []


def test_enrich_cash_position():
  enricher = HoldingEnricher(ticker_factory=FakeTickerFactory({}))
  cash = _pos("USD.CASH", category="Cash", value=100.0, qty=100.0, cost_basis=100.0)
  enriched = enricher.enrich_position(cash, FX)
  assert enriched.asset_class == AssetClass.CASH_EQUIVALENTS
  assert enriched.sector == "Cash"
  assert enriched.market_value_usd == 100.0


def test_broad_us_etf_from_style_box_category():
  factory = FakeTickerFactory({"IDX": _fund("Large Blend")})
  enricher = HoldingEnricher(ticker_factory=factory)
  enriched = enricher.enrich_position(_pos("IDX", value=9000.0), FX)
  assert enriched.asset_class == AssetClass.US_EQUITIES
  assert enriched.asset_subclass == "Broad Index ETF"
  assert enriched.sector == "Broad Market / Large Blend"
  assert enriched.is_fund


def test_cad_listed_us_exposure_fund_is_not_canadian():
  # A TSX-listed fund whose category says U.S. equity must be classified by exposure.
  factory = FakeTickerFactory({"USX.TO": _fund("U.S. Equity")})
  enricher = HoldingEnricher(ticker_factory=factory)
  enriched = enricher.enrich_position(_pos("USX", currency="CAD", category="ETFs"), FX)
  assert factory.calls == ["USX.TO"]
  assert enriched.market_data_symbol == "USX.TO"
  assert enriched.asset_class == AssetClass.US_EQUITIES


def test_cad_listed_stock_region_from_issuer_country():
  factory = FakeTickerFactory({"MAPLE.TO": _stock("Maple Corp", "Canada", "Energy", "Pipelines")})
  enricher = HoldingEnricher(ticker_factory=factory)
  enriched = enricher.enrich_position(_pos("MAPLE", currency="CAD"), FX)
  assert enriched.asset_class == AssetClass.CANADIAN_EQUITIES
  assert enriched.asset_subclass == "Individual Stock"
  assert enriched.sector == "Energy"


def test_bond_fund_classified_by_asset_mix():
  factory = FakeTickerFactory(
    {"BNDX": _fund("Intermediate Core Bond", asset_classes={"bondPosition": 0.97})}
  )
  enricher = HoldingEnricher(ticker_factory=factory)
  enriched = enricher.enrich_position(_pos("BNDX"), FX)
  assert enriched.asset_class == AssetClass.FIXED_INCOME
  assert enriched.asset_subclass == "Bond ETF"


def test_options_and_bonds_never_queried():
  factory = FakeTickerFactory({})
  enricher = HoldingEnricher(ticker_factory=factory)
  opt = enricher.enrich_position(_pos("XYZ 260116C00100000", category="Options"), FX)
  bond = enricher.enrich_position(_pos("T 4 1/2 08/15/39", category="Bonds"), FX)
  assert factory.calls == []
  assert opt.asset_class == AssetClass.DERIVATIVES
  assert bond.asset_class == AssetClass.FIXED_INCOME
  assert bond.asset_subclass == "Individual Bond"


# --------------------------------------------------------------------------------------------------
# FX
# --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
  ("currency", "local", "usd", "cad"),
  [
    ("USD", 1000.0, 1000.0, 1000.0 / 0.75),
    ("CAD", 1000.0, 750.0, 1000.0),
    ("EUR", 1000.0, 1100.0, 1100.0 / 0.75),
  ],
)
def test_multi_currency_fx_map(currency, local, usd, cad):
  enricher = HoldingEnricher(ticker_factory=FakeTickerFactory({}))
  cash = _pos(f"{currency}.CASH", currency=currency, category="Cash", value=local, qty=local)
  e = enricher.enrich_position(cash, FX)
  assert e.market_value_usd == pytest.approx(usd)
  assert e.market_value_cad == pytest.approx(cad)
  assert e.cost_basis_usd == pytest.approx(usd * 0.8)


def test_missing_fx_rate_raises():
  enricher = HoldingEnricher(ticker_factory=FakeTickerFactory({}))
  with pytest.raises(MissingFXRateError, match="GBP"):
    enricher.enrich_position(_pos("GBP.CASH", currency="GBP", category="Cash"), FX)
  with pytest.raises(MissingFXRateError, match="CAD"):
    enricher.enrich_position(_pos("USD.CASH", category="Cash"), {"USD": 1.0})
  with pytest.raises(TypeError):
    enricher.enrich_position(_pos("USD.CASH", category="Cash"), 0.75)  # type: ignore[arg-type]


def test_short_position_values_preserved():
  factory = FakeTickerFactory({"SHRT": _stock("Short Target Inc", "United States")})
  enricher = HoldingEnricher(ticker_factory=factory)
  pos = _pos("SHRT", value=-2000.0, qty=-20.0, cost_basis=-2500.0, unrealized_pl=500.0)
  e = enricher.enrich_position(pos, FX)
  assert e.quantity == -20.0
  assert e.market_value_usd == pytest.approx(-2000.0)
  assert e.cost_basis_usd == pytest.approx(-2500.0)
  assert e.unrealized_pl_usd == pytest.approx(500.0)


def test_unknown_cost_basis_stays_none():
  enricher = HoldingEnricher(ticker_factory=FakeTickerFactory({}))
  pos = _pos("CAD.CASH", currency="CAD", category="Cash", cost_basis=None, unrealized_pl=None)
  e = enricher.enrich_position(pos, FX)
  assert e.cost_basis_usd is None
  assert e.cost_basis_cad is None
  assert e.unrealized_pl_usd is None


# --------------------------------------------------------------------------------------------------
# Failure handling
# --------------------------------------------------------------------------------------------------


def test_lookup_failure_is_flagged_and_not_cached(caplog):
  factory = FakeTickerFactory({"FLAKY": ConnectionError("boom")})
  enricher = HoldingEnricher(ticker_factory=factory)

  with caplog.at_level("WARNING"):
    e = enricher.enrich_position(_pos("FLAKY"), FX)
  assert not e.metadata_resolved
  assert e.asset_subclass == "Unresolved"
  assert e.asset_class == AssetClass.OTHER
  assert "FLAKY" in caplog.text
  assert "FLAKY" not in enricher._yf_cache

  # Provider recovers: next call queries again and succeeds.
  factory.tickers["FLAKY"] = _stock("Flaky Corp", "United States")
  e2 = enricher.enrich_position(_pos("FLAKY"), FX)
  assert e2.metadata_resolved
  assert e2.asset_class == AssetClass.US_EQUITIES
  assert factory.calls == ["FLAKY", "FLAKY"]

  # Successful lookups are cached.
  enricher.enrich_position(_pos("FLAKY"), FX)
  assert factory.calls == ["FLAKY", "FLAKY"]


def test_fetch_metadata_prefetches_resolved_symbols():
  factory = FakeTickerFactory({"BRK-B": _stock("Synthetic Holdings", "United States")})
  enricher = HoldingEnricher(ticker_factory=factory)
  cache = enricher.fetch_metadata([_pos("BRK B"), _pos("USD.CASH", category="Cash")])
  assert list(cache) == ["BRK-B"]


@pytest.mark.network
def test_live_yfinance_lookup():  # pragma: no cover - opt-in only (pytest -m network)
  enricher = HoldingEnricher()
  e = enricher.enrich_position(_pos("AAPL"), FX)
  assert e.metadata_resolved
