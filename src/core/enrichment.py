"""Generic holding enrichment and classification engine without hardcoded tickers.

Classification is derived from market-data metadata (``quoteType``, fund ``categoryName``, fund
asset-class mix, issuer ``country``) and from the statement's own asset category. Listing currency
is used only for FX conversion and symbol resolution, never to infer economic exposure.
"""

import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any

from src.core.market_data import (
  DEFAULT_CURRENCY_SUFFIXES,
  DEFAULT_EXCHANGE_SUFFIXES,
  TickerFactory,
  default_ticker_factory,
  resolve_market_symbol,
)
from src.core.models import (
  Account,
  AssetClass,
  EnrichedHolding,
  MissingFXRateError,
  Position,
)

logger = logging.getLogger(__name__)

# Standard GICS sector normalization
GICS_SECTOR_KEYWORDS = {
  "technology": "Technology",
  "information technology": "Technology",
  "semiconductor": "Technology",
  "communication": "Communication Services",
  "consumer cyclical": "Consumer Cyclical",
  "consumer discretionary": "Consumer Cyclical",
  "consumer defensive": "Consumer Defensive",
  "consumer staples": "Consumer Defensive",
  "financial": "Financial Services",
  "financial services": "Financial Services",
  "healthcare": "Healthcare",
  "health": "Healthcare",
  "industrial": "Industrials",
  "industrials": "Industrials",
  "energy": "Energy",
  "utility": "Utilities",
  "utilities": "Utilities",
  "real estate": "Real Estate",
  "realestate": "Real Estate",
  "basic materials": "Basic Materials",
  "materials": "Basic Materials",
  "digital assets": "Digital Assets",
}

# Statement asset categories that are never sent to market-data lookups as equities.
DERIVATIVE_CATEGORIES = frozenset({"Options", "Futures", "Warrants", "Futures Options"})
BOND_CATEGORIES = frozenset({"Bonds", "Treasury Bills"})
CASH_CATEGORIES = frozenset({"Cash", "Forex"})

FUND_SUBCLASSES = frozenset(
  {
    "Broad Index ETF",
    "Sector ETF",
    "Factor / Strategy ETF",
    "Thematic ETF",
    "Index Mutual Fund",
    "Mutual Fund",
    "ETF",
    "Bond ETF",
    "Bond Fund",
    "Money Market Fund",
    "Multi-Asset Fund",
    "Crypto ETF",
  }
)

UNRESOLVED = "Unresolved"

# Morningstar-style category taxonomy: style boxes without a region qualifier denote US equity.
_STYLE_BOX_RE = re.compile(r"^(?:large|mid-cap|mid|small)\s+(?:blend|growth|value)$")
_INTL_CATEGORY_TOKENS = (
  "foreign",
  "international",
  "global",
  "world",
  "emerging",
  "europe",
  "pacific",
  "asia",
  "japan",
  "china",
  "india",
  "latin america",
  "eafe",
  "ex-us",
  "ex us",
  "non-us",
)
_BROAD_CATEGORY_RE = re.compile(
  r"(?:^|\s)(?:large|mid-cap|mid|small)\s+(?:blend|growth|value)$|equity$|large stock$"
  r"|emerging mkts$|emerging markets$"
)


def normalize_sector_name(raw_name: str | None) -> str:
  if not raw_name:
    return "Other"
  clean = raw_name.strip().lower().replace("_", " ")
  for kw, standard_name in GICS_SECTOR_KEYWORDS.items():
    if kw in clean:
      return standard_name
  return raw_name.strip()


def region_from_fund_category(category: str) -> AssetClass | None:
  """Equity region implied by a fund's Morningstar-style category (None if not determinable)."""
  c = category.strip().lower()
  if not c:
    return None
  if "canad" in c:
    return AssetClass.CANADIAN_EQUITIES
  if any(tok in c for tok in _INTL_CATEGORY_TOKENS):
    return AssetClass.INTERNATIONAL_EQUITIES
  if "u.s." in c or c.startswith("us ") or "united states" in c or _STYLE_BOX_RE.match(c):
    return AssetClass.US_EQUITIES
  return None


def region_from_country(country: str) -> AssetClass | None:
  """Equity region from an issuer's country of domicile/headquarters."""
  c = country.strip().lower()
  if not c:
    return None
  if c in ("united states", "united states of america", "us", "usa"):
    return AssetClass.US_EQUITIES
  if c == "canada":
    return AssetClass.CANADIAN_EQUITIES
  return AssetClass.INTERNATIONAL_EQUITIES


def fund_asset_mix(raw: Any) -> dict[str, float]:
  """Map a yfinance ``asset_classes`` dict to {stock, bond, cash, other} fractions."""
  if not isinstance(raw, Mapping) or not raw:
    return {}

  def g(key: str) -> float:
    try:
      return float(raw.get(key) or 0.0)
    except TypeError, ValueError:
      return 0.0

  mix = {
    "stock": g("stockPosition"),
    "bond": g("bondPosition"),
    "cash": g("cashPosition"),
    "other": g("otherPosition") + g("preferredPosition") + g("convertiblePosition"),
  }
  return mix if any(v != 0.0 for v in mix.values()) else {}


def fetch_symbol_metadata(ticker_factory: TickerFactory, market_symbol: str) -> dict | None:
  """Query a market-data provider. Returns None (and logs a warning) if the lookup fails."""
  try:
    t = ticker_factory(market_symbol)
    data = t.info or {}
  except Exception as exc:  # noqa: BLE001 - provider/network boundary
    logger.warning("Market-data lookup failed for %s: %s", market_symbol, exc)
    return None

  short_name = data.get("shortName") or ""
  long_name = data.get("longName") or ""
  quote_type = (data.get("quoteType") or "").upper()
  if not quote_type and not short_name and not long_name:
    logger.warning("No market-data metadata returned for %s", market_symbol)
    return None

  category = data.get("category") or ""
  fund_family = data.get("fundFamily") or ""
  industry = data.get("industry") or ""
  legal_type = ""
  asset_mix: dict[str, float] = {}
  is_fund = quote_type in ("ETF", "MUTUALFUND")

  if quote_type not in ("EQUITY", "CRYPTOCURRENCY", "CURRENCY", "INDEX"):
    try:
      fd = t.funds_data
      overview = getattr(fd, "fund_overview", None) or {}
      if isinstance(overview, Mapping) and overview.get("legalType"):
        is_fund = True
        legal_type = str(overview.get("legalType") or "")
        category = overview.get("categoryName") or category
        fund_family = overview.get("family") or fund_family
      asset_mix = fund_asset_mix(getattr(fd, "asset_classes", None))
    except Exception as exc:  # noqa: BLE001 - optional fund details
      logger.debug("Fund details unavailable for %s: %s", market_symbol, exc)

  if is_fund and quote_type not in ("ETF", "MUTUALFUND"):
    quote_type = "ETF" if "exchange traded" in legal_type.lower() else "MUTUALFUND"

  return {
    "name": short_name or long_name or market_symbol,
    "longName": long_name,
    "quoteType": quote_type or "EQUITY",
    "category": category,
    "sector": data.get("sector") or "",
    "industry": industry or legal_type,
    "country": data.get("country") or "",
    "fundFamily": fund_family,
    "is_fund": is_fund,
    "asset_mix": asset_mix,
  }


class HoldingEnricher:
  """Generic enricher that derives classification and metadata dynamically from market data.

  :param account_map: account_id -> Account metadata
  :param custom_overrides: statement symbol -> explicit classification (unlisted/private funds)
  :param ticker_map: optional statement symbol -> market-data symbol overrides
  :param ticker_factory: market-data provider (defaults to yfinance); inject a fake in tests
  :param exchange_suffixes: listing exchange -> Yahoo suffix (defaults to Yahoo convention)
  :param currency_suffixes: listing currency -> Yahoo suffix fallback when exchange is unknown
  """

  def __init__(
    self,
    account_map: dict[str, Account] | None = None,
    custom_overrides: dict[str, dict[str, Any]] | None = None,
    ticker_map: dict[str, str] | None = None,
    ticker_factory: TickerFactory | None = None,
    exchange_suffixes: Mapping[str, str] | None = None,
    currency_suffixes: Mapping[str, str] | None = None,
  ):
    self.account_map = account_map or {}
    self.custom_overrides = custom_overrides or {}
    self.ticker_map = dict(ticker_map or {})
    self.ticker_factory = ticker_factory or default_ticker_factory
    self.exchange_suffixes = (
      DEFAULT_EXCHANGE_SUFFIXES if exchange_suffixes is None else exchange_suffixes
    )
    self.currency_suffixes = (
      DEFAULT_CURRENCY_SUFFIXES if currency_suffixes is None else currency_suffixes
    )
    # market symbol -> metadata. Only successful lookups are cached.
    self._yf_cache: dict[str, dict] = {}

  # ----------------------------------------------------------------------------------------------
  # Symbol resolution & metadata
  # ----------------------------------------------------------------------------------------------

  def resolve_symbol(self, pos: Position) -> str:
    return resolve_market_symbol(
      pos.symbol,
      currency=pos.currency,
      listing_exchange=pos.listing_exchange,
      overrides=self.ticker_map,
      exchange_suffixes=self.exchange_suffixes,
      currency_suffixes=self.currency_suffixes,
    )

  def _needs_lookup(self, pos: Position) -> bool:
    return not (
      self._is_cash(pos)
      or pos.symbol in self.custom_overrides
      or pos.asset_category in DERIVATIVE_CATEGORIES
      or pos.asset_category in BOND_CATEGORIES
    )

  def _lookup(self, market_symbol: str) -> dict | None:
    if market_symbol in self._yf_cache:
      return self._yf_cache[market_symbol]
    meta = fetch_symbol_metadata(self.ticker_factory, market_symbol)
    if meta is not None:
      self._yf_cache[market_symbol] = meta
    return meta

  def fetch_metadata(self, positions: Iterable[Position]) -> dict[str, dict]:
    """Prefetch metadata for positions that require a market-data lookup."""
    for pos in positions:
      if self._needs_lookup(pos):
        self._lookup(self.resolve_symbol(pos))
    return self._yf_cache

  def fetch_ticker_metadata(self, symbols: Iterable[str]) -> dict[str, dict]:
    """Prefetch metadata for bare symbols (resolved with overrides and share-class rules only)."""
    for sym in symbols:
      if sym in self.custom_overrides or sym.endswith(".CASH"):
        continue
      self._lookup(resolve_market_symbol(sym, overrides=self.ticker_map))
    return self._yf_cache

  # ----------------------------------------------------------------------------------------------
  # FX
  # ----------------------------------------------------------------------------------------------

  @staticmethod
  def _rate(fx_rates: Mapping[str, float], currency: str) -> float:
    if currency == "USD":
      return float(fx_rates.get("USD", 1.0))
    if currency not in fx_rates:
      raise MissingFXRateError(
        f"No FX rate (to USD) for currency {currency!r}; known: {sorted(fx_rates)}"
      )
    return float(fx_rates[currency])

  # ----------------------------------------------------------------------------------------------
  # Classification
  # ----------------------------------------------------------------------------------------------

  @staticmethod
  def _is_cash(pos: Position) -> bool:
    return pos.symbol.endswith(".CASH") or pos.asset_category in CASH_CATEGORIES

  @staticmethod
  def _classify_from_metadata(info: dict, market_symbol: str) -> dict[str, Any]:
    quote_type = info.get("quoteType", "EQUITY")
    category = info.get("category", "") or ""
    raw_sector = info.get("sector", "") or ""
    raw_industry = info.get("industry", "") or ""
    is_fund = bool(info.get("is_fund")) or quote_type in ("ETF", "MUTUALFUND")
    cat_lower = category.lower()
    fund_kind = "ETF" if quote_type == "ETF" else "Mutual Fund"

    if quote_type == "CRYPTOCURRENCY" or "digital asset" in cat_lower or "crypto" in cat_lower:
      return {
        "asset_class": AssetClass.DIGITAL_ASSETS,
        "asset_subclass": "Crypto ETF" if is_fund else "Cryptocurrency",
        "sector": "Digital Assets",
        "industry": raw_industry or category or "Digital Assets",
        "is_fund": is_fund,
      }

    if not is_fund:
      region = region_from_country(info.get("country", "") or "")
      return {
        "asset_class": region or AssetClass.OTHER,
        "asset_subclass": "Individual Stock",
        "sector": normalize_sector_name(raw_sector),
        "industry": raw_industry or "Other",
        "is_fund": False,
      }

    mix = info.get("asset_mix") or {}
    industry = (
      raw_industry or category or ("Exchange Traded Fund" if fund_kind == "ETF" else "Fund")
    )
    if mix:
      dominant = max(mix, key=lambda k: mix[k])
      if mix[dominant] >= 0.5 and dominant == "bond":
        return {
          "asset_class": AssetClass.FIXED_INCOME,
          "asset_subclass": f"Bond {'ETF' if fund_kind == 'ETF' else 'Fund'}",
          "sector": "Fixed Income",
          "industry": industry,
          "is_fund": True,
        }
      if mix[dominant] >= 0.5 and dominant == "cash":
        return {
          "asset_class": AssetClass.CASH_EQUIVALENTS,
          "asset_subclass": "Money Market Fund",
          "sector": "Cash",
          "industry": industry,
          "is_fund": True,
        }
      if mix[dominant] < 0.5:
        return {
          "asset_class": AssetClass.OTHER,
          "asset_subclass": "Multi-Asset Fund",
          "sector": f"Multi-Asset / {category}" if category else "Multi-Asset",
          "industry": industry,
          "is_fund": True,
        }
    if "commodit" in cat_lower:
      return {
        "asset_class": AssetClass.COMMODITIES,
        "asset_subclass": fund_kind,
        "sector": "Commodities",
        "industry": industry,
        "is_fund": True,
      }

    region = region_from_fund_category(category)
    if region is None:
      # Morningstar convention: US-domiciled funds' categories omit the region for US equity.
      us_listed = "." not in market_symbol
      region = AssetClass.US_EQUITIES if (us_listed and category) else AssetClass.OTHER
      if region is AssetClass.OTHER:
        logger.warning(
          "Could not infer equity region for fund %s (category %r)", market_symbol, category
        )

    if _BROAD_CATEGORY_RE.search(cat_lower):
      subclass = "Broad Index ETF" if fund_kind == "ETF" else "Index Mutual Fund"
      sector = f"Broad Market / {category}"
    else:
      subclass = "Sector ETF" if fund_kind == "ETF" else "Mutual Fund"
      sector = normalize_sector_name(raw_sector or category) if category or raw_sector else "Other"
    return {
      "asset_class": region,
      "asset_subclass": subclass,
      "sector": sector,
      "industry": industry,
      "is_fund": True,
    }

  def enrich_position(self, pos: Position, fx_rates: Mapping[str, float]) -> EnrichedHolding:
    """Enrich a position.

    :param fx_rates: currency -> USD per unit of that currency (e.g. {"CAD": 0.73, "EUR": 1.08}).
      USD is implicitly 1.0. A "CAD" rate is required to populate the CAD-denominated fields.
      Raises MissingFXRateError for any currency without a rate.
    """
    if not isinstance(fx_rates, Mapping):
      raise TypeError("fx_rates must be a mapping of currency -> USD rate, e.g. {'CAD': 0.73}")

    acc = self.account_map.get(pos.account_id)
    owner = acc.owner if acc else "Unknown"
    account_type = acc.account_type if acc else "Unknown"
    tax_treatment = str(acc.tax_treatment) if acc else "Unknown"
    label = acc.label if acc else pos.account_id

    curr = pos.currency
    to_usd = self._rate(fx_rates, curr)
    usd_to_cad = 1.0 / self._rate(fx_rates, "CAD")

    def conv(v: float | None, factor: float) -> float | None:
      return None if v is None else v * factor

    val_usd = pos.market_value * to_usd
    cost_usd = conv(pos.cost_basis, to_usd)
    pnl_usd = conv(pos.unrealized_pl, to_usd)

    market_symbol = ""
    resolved = True

    if self._is_cash(pos):
      asset_name = f"{curr} Cash / Settlement"
      cls = {
        "asset_class": AssetClass.CASH_EQUIVALENTS,
        "asset_subclass": "Cash",
        "sector": "Cash",
        "industry": "Cash & Money Market",
        "is_fund": False,
      }
    elif pos.symbol in self.custom_overrides:
      meta = self.custom_overrides[pos.symbol]
      asset_name = meta.get("name", pos.symbol)
      subclass = meta.get("asset_subclass", "Mutual Fund")
      cls = {
        "asset_class": meta.get("asset_class", AssetClass.OTHER),
        "asset_subclass": subclass,
        "sector": meta.get("sector", "Other"),
        "industry": meta.get("industry", "Other"),
        "is_fund": bool(meta.get("is_fund", subclass in FUND_SUBCLASSES)),
      }
    elif pos.asset_category in DERIVATIVE_CATEGORIES:
      asset_name = pos.symbol
      cls = {
        "asset_class": AssetClass.DERIVATIVES,
        "asset_subclass": pos.asset_category.rstrip("s") or "Derivative",
        "sector": "Derivatives",
        "industry": pos.asset_category,
        "is_fund": False,
      }
    elif pos.asset_category in BOND_CATEGORIES:
      asset_name = pos.symbol
      cls = {
        "asset_class": AssetClass.FIXED_INCOME,
        "asset_subclass": "Individual Bond",
        "sector": "Fixed Income",
        "industry": pos.asset_category,
        "is_fund": False,
      }
    else:
      market_symbol = self.resolve_symbol(pos)
      info = self._lookup(market_symbol)
      if info is None:
        resolved = False
        asset_name = pos.symbol
        cls = {
          "asset_class": AssetClass.OTHER,
          "asset_subclass": UNRESOLVED,
          "sector": UNRESOLVED,
          "industry": UNRESOLVED,
          "is_fund": False,
        }
      else:
        asset_name = info.get("name") or pos.symbol
        cls = self._classify_from_metadata(info, market_symbol)

    return EnrichedHolding(
      source=pos.source,
      account_id=pos.account_id,
      account_label=label,
      owner=owner,
      account_type=account_type,
      tax_treatment=tax_treatment,
      symbol=pos.symbol,
      asset_name=asset_name,
      asset_class=str(cls["asset_class"]),
      asset_subclass=cls["asset_subclass"],
      sector=cls["sector"],
      industry=cls["industry"],
      currency=curr,
      quantity=pos.quantity,
      close_price_local=pos.close_price,
      cost_basis_local=pos.cost_basis,
      market_value_local=pos.market_value,
      unrealized_pl_local=pos.unrealized_pl,
      market_value_usd=val_usd,
      cost_basis_usd=cost_usd,
      unrealized_pl_usd=pnl_usd,
      market_value_cad=val_usd * usd_to_cad,
      cost_basis_cad=conv(cost_usd, usd_to_cad),
      unrealized_pl_cad=conv(pnl_usd, usd_to_cad),
      market_data_symbol=market_symbol,
      is_fund=bool(cls["is_fund"]),
      metadata_resolved=resolved,
    )
