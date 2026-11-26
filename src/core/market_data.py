"""Market-data access helpers: injectable ticker provider and generic symbol normalization.

Nothing here maps individual tickers. Symbol resolution follows structural rules only:

1. A caller-supplied override map (``overrides``) always wins.
2. Share-class separators used by brokers (space or ``.``, e.g. ``BRK B`` / ``RCI.B``) become the
   Yahoo Finance dash form (``BRK-B`` / ``RCI-B``).
3. A Yahoo exchange suffix is appended based on the listing exchange reported by the statement
   (e.g. ``TSE``/``TSX`` -> ``.TO``). If no exchange is known, the listing currency is used as a
   fallback hint only for currencies that map to a single primary exchange (e.g. ``CAD`` -> ``.TO``).
"""

import logging
import re
from collections.abc import Callable, Mapping
from typing import Any

logger = logging.getLogger(__name__)

# A ticker factory returns an object exposing yfinance.Ticker-like ``info`` and ``funds_data``.
TickerFactory = Callable[[str], Any]

# Yahoo Finance exchange suffix convention (exchange code -> suffix). US venues have no suffix.
DEFAULT_EXCHANGE_SUFFIXES: dict[str, str] = {
  # North America
  "NYSE": "",
  "NASDAQ": "",
  "ARCA": "",
  "NYSEARCA": "",
  "AMEX": "",
  "BATS": "",
  "CBOE": "",
  "IEX": "",
  "TSE": ".TO",
  "TSX": ".TO",
  "VENTURE": ".V",
  "TSXV": ".V",
  "CSE": ".CN",
  "AEQLIT": ".NE",
  "NEO": ".NE",
  # Europe
  "LSE": ".L",
  "LSEETF": ".L",
  "IBIS": ".DE",
  "XETRA": ".DE",
  "FWB": ".F",
  "SBF": ".PA",
  "AEB": ".AS",
  "EBS": ".SW",
  "SWX": ".SW",
  "BVME": ".MI",
  "BM": ".MC",
  # Asia-Pacific
  "ASX": ".AX",
  "SEHK": ".HK",
  "TSEJ": ".T",
  "SGX": ".SI",
}

# Fallback when only the listing currency is known: only currencies with one dominant exchange.
DEFAULT_CURRENCY_SUFFIXES: dict[str, str] = {
  "USD": "",
  "CAD": ".TO",
  "GBP": ".L",
  "AUD": ".AX",
  "HKD": ".HK",
  "JPY": ".T",
  "CHF": ".SW",
  "SGD": ".SI",
}

_CORPORATE_SUFFIXES = (
  "incorporated",
  "inc",
  "corporation",
  "corp",
  "company",
  "co",
  "limited",
  "ltd",
  "plc",
  "sa",
  "ag",
  "nv",
  "se",
  "llc",
  "lp",
)
_SHARE_CLASS_RE = re.compile(
  r"\b(?:class|cl|series|ser)\.?\s+[a-z0-9]{1,2}\b|\b(?:non[- ]?voting|voting|ordinary|common)"
  r"(?:\s+shares?)?\b|\b(?:shs|shares?|ads|adr)\b",
  re.IGNORECASE,
)


def default_ticker_factory(symbol: str) -> Any:
  """Default provider backed by yfinance (imported lazily so tests never need the network)."""
  import yfinance as yf

  return yf.Ticker(symbol)


def has_known_suffix(symbol: str, exchange_suffixes: Mapping[str, str]) -> bool:
  suffixes = {s for s in exchange_suffixes.values() if s}
  return any(symbol.upper().endswith(s.upper()) for s in suffixes)


def resolve_market_symbol(
  symbol: str,
  *,
  currency: str = "",
  listing_exchange: str = "",
  overrides: Mapping[str, str] | None = None,
  exchange_suffixes: Mapping[str, str] | None = None,
  currency_suffixes: Mapping[str, str] | None = None,
) -> str:
  """Translate a broker symbol into a Yahoo Finance symbol using generic rules."""
  if overrides and symbol in overrides:
    return overrides[symbol]

  exch_map = DEFAULT_EXCHANGE_SUFFIXES if exchange_suffixes is None else exchange_suffixes
  cur_map = DEFAULT_CURRENCY_SUFFIXES if currency_suffixes is None else currency_suffixes

  clean = symbol.strip().upper()
  if has_known_suffix(clean, exch_map):
    return clean

  base = re.sub(r"[ .]+", "-", clean)

  exch = listing_exchange.strip().upper()
  if exch and exch in exch_map:
    return base + exch_map[exch]
  if exch:
    logger.warning("Unknown listing exchange %r for %s; no suffix applied", exch, symbol)
    return base

  cur = currency.strip().upper()
  if cur in cur_map:
    return base + cur_map[cur]
  if cur:
    logger.warning(
      "Cannot infer listing exchange for %s (currency %s); pass an override to resolve it",
      symbol,
      cur,
    )
  return base


def canonical_symbol(symbol: str) -> str:
  """Canonical key for matching the same security across sources (``BRK B`` == ``BRK-B``)."""
  return re.sub(r"\s+", "-", symbol.strip().upper())


def normalize_issuer_name(name: str | None) -> str:
  """Normalize a company name so share classes of one issuer compare equal.

  "Alphabet Inc Class A", "Alphabet Inc. Class C" and "Alphabet Inc." all map to "alphabet".
  """
  if not name:
    return ""
  text = _SHARE_CLASS_RE.sub(" ", name.lower())
  text = re.sub(r"[^a-z0-9& ]+", " ", text)
  tokens = text.split()
  while tokens and tokens[-1] in _CORPORATE_SUFFIXES:
    tokens.pop()
  return " ".join(tokens)
