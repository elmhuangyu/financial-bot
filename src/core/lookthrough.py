"""Generic ETF Look-Through Analysis Engine without hardcoded tickers.

Both look-through views reconcile to the portfolio total: any value that cannot be attributed to
a sector / constituent is reported in explicit residual buckets instead of disappearing.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from src.core.enrichment import FUND_SUBCLASSES, fund_asset_mix, normalize_sector_name
from src.core.market_data import (
  TickerFactory,
  canonical_symbol,
  default_ticker_factory,
  normalize_issuer_name,
  resolve_market_symbol,
)
from src.core.models import AssetClass, EnrichedHolding

logger = logging.getLogger(__name__)

# Residual sector buckets
SECTOR_FIXED_INCOME = "Fixed Income"
SECTOR_CASH = "Cash"
SECTOR_OTHER_ASSETS = "Other Assets"
SECTOR_UNATTRIBUTED = "Unattributed"

# Residual stock-exposure buckets (flagged with is_residual=True)
RESIDUAL_FUND_REMAINDER = "__FUND_REMAINDER__"
RESIDUAL_NON_STOCK = "__NON_STOCK__"
RESIDUAL_UNRECONCILED = "__UNRECONCILED__"
_RESIDUAL_NAMES = {
  RESIDUAL_FUND_REMAINDER: "Fund holdings beyond disclosed top holdings",
  RESIDUAL_NON_STOCK: "Direct non-stock holdings (cash, bonds, crypto, derivatives, other)",
  RESIDUAL_UNRECONCILED: "Difference between holdings and stated portfolio total",
}

_NON_EQUITY_CLASSES = frozenset(
  {
    AssetClass.DIGITAL_ASSETS.value,
    AssetClass.CASH_EQUIVALENTS.value,
    AssetClass.FIXED_INCOME.value,
    AssetClass.COMMODITIES.value,
    AssetClass.DERIVATIVES.value,
  }
)
_RECONCILE_TOL = 0.005


@dataclass
class ETFConstituentProfile:
  symbol: str
  sector_weights: dict[str, float] = field(default_factory=dict)  # of the equity sleeve
  top_holdings: dict[str, tuple[str, float]] = field(default_factory=dict)  # sym -> (name, weight)
  # Fraction of fund NAV by asset class: keys "stock", "bond", "cash", "other". Empty = unknown.
  asset_classes: dict[str, float] = field(default_factory=dict)
  # False if the profile could not be retrieved (e.g. network failure); never cached.
  resolved: bool = True


@dataclass
class LookThroughStockExposure:
  symbol: str
  name: str
  sector: str
  direct_value_usd: float = 0.0
  indirect_value_usd: float = 0.0
  total_value_usd: float = 0.0
  pct_of_portfolio: float = 0.0
  etf_contributors: dict[str, float] = field(default_factory=dict)  # etf_sym -> indirect_usd
  is_residual: bool = False


@dataclass
class LookThroughSectorAllocation:
  sector: str
  direct_value_usd: float = 0.0
  indirect_value_usd: float = 0.0
  total_value_usd: float = 0.0
  pct_of_portfolio: float = 0.0


def _is_fund(h: EnrichedHolding) -> bool:
  return bool(getattr(h, "is_fund", False)) or h.asset_subclass in FUND_SUBCLASSES


def _is_direct_stock(h: EnrichedHolding) -> bool:
  return h.asset_subclass == "Individual Stock"


def _resolve_denominator(
  holdings_total: float, total_portfolio_usd: float | None
) -> tuple[float, float]:
  """Return (denominator, unreconciled difference)."""
  if total_portfolio_usd is None:
    return holdings_total, 0.0
  diff = total_portfolio_usd - holdings_total
  if abs(diff) > _RECONCILE_TOL:
    logger.warning(
      "Stated portfolio total %.2f differs from sum of holdings %.2f by %.2f; "
      "reporting difference as unattributed",
      total_portfolio_usd,
      holdings_total,
      diff,
    )
  else:
    diff = 0.0
  return total_portfolio_usd, diff


class ETFLookThroughEngine:
  """Engine computing look-through sector distributions and constituent exposures dynamically.

  :param custom_fund_profiles: holding symbol -> explicit profile (for funds without public data)
  :param ticker_map: optional holding symbol -> market-data symbol overrides
  :param ticker_factory: market-data provider (defaults to yfinance); inject a fake in tests
  :param merge_share_classes: merge exposures of the same issuer (e.g. two share classes) by
    normalized issuer name
  """

  def __init__(
    self,
    custom_fund_profiles: dict[str, ETFConstituentProfile] | None = None,
    ticker_map: dict[str, str] | None = None,
    ticker_factory: TickerFactory | None = None,
    merge_share_classes: bool = True,
  ):
    self.custom_fund_profiles = custom_fund_profiles or {}
    self.ticker_map = dict(ticker_map or {})
    self.ticker_factory = ticker_factory or default_ticker_factory
    self.merge_share_classes = merge_share_classes
    self._etf_cache: dict[str, ETFConstituentProfile] = {}

  def _market_symbol(self, symbol: str, holding: EnrichedHolding | None) -> str:
    if symbol in self.ticker_map:
      return self.ticker_map[symbol]
    if holding is not None and holding.market_data_symbol:
      return holding.market_data_symbol
    return resolve_market_symbol(
      symbol, currency=holding.currency if holding else "", overrides=self.ticker_map
    )

  def get_etf_profile(
    self, symbol: str, holding: EnrichedHolding | None = None
  ) -> ETFConstituentProfile:
    if symbol in self.custom_fund_profiles:
      return self.custom_fund_profiles[symbol]
    market_symbol = self._market_symbol(symbol, holding)
    if market_symbol in self._etf_cache:
      return self._etf_cache[market_symbol]

    profile = ETFConstituentProfile(symbol=symbol)
    try:
      fd = self.ticker_factory(market_symbol).funds_data
    except Exception as exc:  # noqa: BLE001 - provider/network boundary
      logger.warning("Fund look-through lookup failed for %s: %s", market_symbol, exc)
      profile.resolved = False
      return profile
    if fd is None:
      logger.warning("No fund data for %s", market_symbol)
      profile.resolved = False
      return profile

    try:
      profile.sector_weights = self._parse_sector_weights(getattr(fd, "sector_weightings", None))
      profile.top_holdings = self._parse_top_holdings(getattr(fd, "top_holdings", None))
      profile.asset_classes = fund_asset_mix(getattr(fd, "asset_classes", None))
    except Exception as exc:  # noqa: BLE001 - lazily fetched attributes hit the network
      logger.warning("Fund look-through data incomplete for %s: %s", market_symbol, exc)
      profile.resolved = False
      return profile

    self._etf_cache[market_symbol] = profile
    return profile

  @staticmethod
  def _parse_sector_weights(raw: Any) -> dict[str, float]:
    weights: dict[str, float] = {}
    if not isinstance(raw, Mapping):
      return weights
    for raw_sec, weight in raw.items():
      if weight is None:
        continue
      w = float(weight)
      if w != 0.0:
        sec = normalize_sector_name(raw_sec)
        weights[sec] = weights.get(sec, 0.0) + w
    return weights

  @staticmethod
  def _parse_top_holdings(raw: Any) -> dict[str, tuple[str, float]]:
    out: dict[str, tuple[str, float]] = {}
    if raw is None or not hasattr(raw, "iterrows"):
      return out
    for constituent_sym, row in raw.iterrows():
      c_sym = str(constituent_sym)
      c_name = str(row.get("Name", c_sym))
      c_weight = float(row.get("Holding Percent", 0.0) or 0.0)
      if c_weight != 0.0:
        out[c_sym] = (c_name, c_weight)
    return out

  # ----------------------------------------------------------------------------------------------
  # Sector look-through
  # ----------------------------------------------------------------------------------------------

  def compute_sector_lookthrough(
    self, holdings: list[EnrichedHolding], total_portfolio_usd: float | None = None
  ) -> list[LookThroughSectorAllocation]:
    """True sector exposure by decomposing funds into constituent sectors and asset classes.

    Fund value is split by its asset-class mix (equity sleeve by sector weights, then Fixed Income
    / Cash / Other Assets); any remainder goes to "Unattributed". Negative values (shorts) are
    included. Sector totals sum to ``total_portfolio_usd`` (or the sum of holdings if omitted);
    a difference between the two is reported under "Unattributed".
    """
    direct: dict[str, float] = {}
    indirect: dict[str, float] = {}

    def add(bucket: dict[str, float], key: str, v: float) -> None:
      bucket[key] = bucket.get(key, 0.0) + v

    for h in holdings:
      val = h.market_value_usd
      if val == 0.0:
        continue

      if h.asset_class == AssetClass.DIGITAL_ASSETS:
        add(direct, "Digital Assets", val)
      elif _is_fund(h):
        self._decompose_fund(h, val, direct, indirect)
      elif h.asset_subclass == "Cash" or h.asset_class == AssetClass.CASH_EQUIVALENTS:
        add(direct, SECTOR_CASH, val)
      else:
        add(direct, h.sector, val)

    holdings_total = sum(direct.values()) + sum(indirect.values())
    denominator, diff = _resolve_denominator(holdings_total, total_portfolio_usd)
    if diff:
      add(direct, SECTOR_UNATTRIBUTED, diff)

    results = []
    for sec in set(direct) | set(indirect):
      d_val = direct.get(sec, 0.0)
      ind_val = indirect.get(sec, 0.0)
      tot_val = d_val + ind_val
      pct = (tot_val / denominator * 100.0) if denominator else 0.0
      results.append(
        LookThroughSectorAllocation(
          sector=sec,
          direct_value_usd=d_val,
          indirect_value_usd=ind_val,
          total_value_usd=tot_val,
          pct_of_portfolio=pct,
        )
      )

    results.sort(key=lambda x: x.total_value_usd, reverse=True)
    return results

  def _decompose_fund(
    self,
    h: EnrichedHolding,
    val: float,
    direct: dict[str, float],
    indirect: dict[str, float],
  ) -> None:
    profile = self.get_etf_profile(h.symbol, h)
    if not profile.sector_weights and not profile.asset_classes:
      # No breakdown available: keep the fund's own declared sector.
      direct[h.sector] = direct.get(h.sector, 0.0) + val
      return

    mix = profile.asset_classes
    equity_frac = mix.get("stock", 0.0) if mix else 1.0
    allocated = 0.0

    def add(key: str, v: float) -> None:
      nonlocal allocated
      if v != 0.0:
        indirect[key] = indirect.get(key, 0.0) + v
        allocated += v

    if profile.sector_weights:
      for sec, weight in profile.sector_weights.items():
        add(sec, val * equity_frac * weight)
    else:
      add(h.sector, val * equity_frac)
    add(SECTOR_FIXED_INCOME, val * mix.get("bond", 0.0))
    add(SECTOR_CASH, val * mix.get("cash", 0.0))
    add(SECTOR_OTHER_ASSETS, val * mix.get("other", 0.0))

    residual = val - allocated
    if abs(residual) > 1e-9:
      indirect[SECTOR_UNATTRIBUTED] = indirect.get(SECTOR_UNATTRIBUTED, 0.0) + residual

  # ----------------------------------------------------------------------------------------------
  # Single-stock look-through
  # ----------------------------------------------------------------------------------------------

  def compute_stock_lookthrough(
    self, holdings: list[EnrichedHolding], total_portfolio_usd: float | None = None
  ) -> list[LookThroughStockExposure]:
    """Total single-stock exposure combining direct positions and fund constituents.

    Residual buckets (``is_residual=True``) hold fund value beyond the disclosed top holdings,
    direct non-stock holdings, and any difference to ``total_portfolio_usd``, so that the sum of
    ``total_value_usd`` over all entries equals the portfolio total.
    """
    exposures: dict[str, LookThroughStockExposure] = {}
    by_symbol: dict[str, str] = {}
    by_issuer: dict[str, str] = {}

    def get_exposure(sym: str, name: str, sector: str) -> LookThroughStockExposure:
      csym = canonical_symbol(sym)
      key = by_symbol.get(csym)
      issuer = normalize_issuer_name(name) if self.merge_share_classes else ""
      if key is None and issuer and len(issuer) >= 3:
        key = by_issuer.get(issuer)
        if key is not None:
          exp = exposures[key]
          if csym not in exp.symbol.split("/"):
            exp.symbol = f"{exp.symbol}/{csym}"
      if key is None:
        key = csym
        exposures[key] = LookThroughStockExposure(symbol=csym, name=name, sector=sector)
      by_symbol[csym] = key
      if issuer and len(issuer) >= 3:
        by_issuer.setdefault(issuer, key)
      return exposures[key]

    def residual(kind: str) -> LookThroughStockExposure:
      if kind not in exposures:
        exposures[kind] = LookThroughStockExposure(
          symbol=kind, name=_RESIDUAL_NAMES[kind], sector="Residual", is_residual=True
        )
      return exposures[kind]

    # 1. Direct individual stock positions (registered first so they own the canonical key).
    for h in holdings:
      if _is_direct_stock(h):
        exp = get_exposure(h.market_data_symbol or h.symbol, h.asset_name, h.sector)
        exp.direct_value_usd += h.market_value_usd

    # 2. Fund constituents and residuals.
    for h in holdings:
      val = h.market_value_usd
      if _is_direct_stock(h):
        continue
      if not _is_fund(h) or h.asset_class in _NON_EQUITY_CLASSES:
        residual(RESIDUAL_NON_STOCK).direct_value_usd += val
        continue

      profile = self.get_etf_profile(h.symbol, h)
      covered = 0.0
      for c_sym, (c_name, weight) in profile.top_holdings.items():
        indirect_val = val * weight
        covered += indirect_val
        exp = get_exposure(c_sym, c_name, "Look-Through Constituent")
        exp.indirect_value_usd += indirect_val
        exp.etf_contributors[h.symbol] = exp.etf_contributors.get(h.symbol, 0.0) + indirect_val
      remainder = val - covered
      if abs(remainder) > 1e-9:
        rem = residual(RESIDUAL_FUND_REMAINDER)
        rem.indirect_value_usd += remainder
        rem.etf_contributors[h.symbol] = rem.etf_contributors.get(h.symbol, 0.0) + remainder

    holdings_total = sum(h.market_value_usd for h in holdings)
    denominator, diff = _resolve_denominator(holdings_total, total_portfolio_usd)
    if diff:
      residual(RESIDUAL_UNRECONCILED).direct_value_usd += diff

    for exposure in exposures.values():
      exposure.total_value_usd = exposure.direct_value_usd + exposure.indirect_value_usd
      exposure.pct_of_portfolio = (
        exposure.total_value_usd / denominator * 100.0 if denominator else 0.0
      )

    results = list(exposures.values())
    results.sort(key=lambda x: (x.is_residual, -x.total_value_usd))
    return results
