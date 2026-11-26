"""Core data models for financial-bot."""

from dataclasses import dataclass, field
from enum import StrEnum


class TaxTreatment(StrEnum):
  TAXABLE = "Taxable"
  TAX_DEFERRED = "Tax-Deferred"
  TAX_FREE = "Tax-Free"
  MASTER = "Master"
  UNKNOWN = "Unknown"


class AssetClass(StrEnum):
  US_EQUITIES = "US Equities"
  CANADIAN_EQUITIES = "Canadian Equities"
  INTERNATIONAL_EQUITIES = "International Equities"
  DIGITAL_ASSETS = "Digital Assets"
  FIXED_INCOME = "Fixed Income"
  CASH_EQUIVALENTS = "Cash & Equivalents"
  REAL_ESTATE = "Real Estate"
  COMMODITIES = "Commodities"
  DERIVATIVES = "Derivatives"
  OTHER = "Other"


class MissingFXRateError(ValueError):
  """Raised when a currency conversion is requested for a currency without a known FX rate."""


@dataclass
class Account:
  account_id: str
  name: str
  owner: str = "Unknown"
  account_type: str = "Unknown"
  tax_treatment: TaxTreatment = TaxTreatment.UNKNOWN
  label: str = ""
  base_currency: str = "USD"
  starting_nav: float = 0.0
  ending_nav: float = 0.0
  time_weighted_return: float = 0.0

  def __post_init__(self):
    if not self.label:
      self.label = self.account_id


@dataclass
class Position:
  """A single holding as reported by a source statement.

  ``cost_basis`` and ``unrealized_pl`` are ``None`` when the source does not report them
  (they are never synthesized from market value).
  ``listing_exchange`` is the exchange code reported by the statement (if any) and is used to
  resolve market-data symbols (e.g. a TSX listing -> ``.TO`` suffix).
  """

  source: str
  account_id: str
  symbol: str
  asset_category: str
  currency: str
  quantity: float
  cost_basis: float | None
  close_price: float
  market_value: float
  unrealized_pl: float | None = 0.0
  listing_exchange: str = ""


@dataclass
class EnrichedHolding:
  source: str
  account_id: str
  account_label: str
  owner: str
  account_type: str
  tax_treatment: str
  symbol: str
  asset_name: str
  asset_class: str
  asset_subclass: str
  sector: str
  industry: str
  currency: str
  quantity: float
  close_price_local: float
  cost_basis_local: float | None
  market_value_local: float
  unrealized_pl_local: float | None
  market_value_usd: float
  cost_basis_usd: float | None
  unrealized_pl_usd: float | None
  market_value_cad: float
  cost_basis_cad: float | None
  unrealized_pl_cad: float | None
  # Market-data symbol used for enrichment (e.g. "BRK-B", "CCO.TO"); empty if not queried.
  market_data_symbol: str = ""
  # True if the holding is a pooled vehicle (ETF / mutual fund) eligible for look-through.
  is_fund: bool = False
  # False if classification metadata could not be retrieved (e.g. network failure).
  metadata_resolved: bool = True


@dataclass
class IBKRStatement:
  broker_name: str = ""
  period: str = ""
  generated_at: str = ""
  base_currency: str = "USD"
  master_account: str = ""
  # Currency -> units of base currency per 1 unit of that currency (base currency maps to 1.0).
  fx_rates: dict[str, float] = field(default_factory=dict)
  # Currencies present in positions for which no FX rate could be inferred.
  unresolved_currencies: set[str] = field(default_factory=set)
  warnings: list[str] = field(default_factory=list)
  accounts: dict[str, Account] = field(default_factory=dict)
  positions: list[Position] = field(default_factory=list)
  cash_positions: list[Position] = field(default_factory=list)

  @property
  def total_nav(self) -> float:
    return sum(acc.ending_nav for acc in self.accounts.values())

  @property
  def all_positions(self) -> list[Position]:
    return self.positions + self.cash_positions

  def fx_rates_in(self, quote_currency: str) -> dict[str, float]:
    """Return a currency -> ``quote_currency`` rate map derived from the statement FX rates.

    Raises MissingFXRateError if the quote currency itself has no known rate.
    """
    rates = {self.base_currency: 1.0, **self.fx_rates}
    if quote_currency not in rates:
      raise MissingFXRateError(
        f"No FX rate for quote currency {quote_currency!r} in statement "
        f"(base {self.base_currency}; known: {sorted(rates)})"
      )
    q = rates[quote_currency]
    return {cur: r / q for cur, r in rates.items()}
