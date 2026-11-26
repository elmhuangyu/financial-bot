"""Synthetic market-data provider doubles (no network)."""

from dataclasses import dataclass, field
from typing import Any

import pandas as pd


@dataclass
class FakeFundsData:
  fund_overview: dict[str, Any] = field(default_factory=dict)
  sector_weightings: dict[str, float] = field(default_factory=dict)
  asset_classes: dict[str, float] = field(default_factory=dict)
  holdings: list[tuple[str, str, float]] = field(default_factory=list)  # (sym, name, weight)

  @property
  def top_holdings(self) -> pd.DataFrame:
    return pd.DataFrame(
      {"Name": [h[1] for h in self.holdings], "Holding Percent": [h[2] for h in self.holdings]},
      index=[h[0] for h in self.holdings],
    )


@dataclass
class FakeTicker:
  info: dict[str, Any] = field(default_factory=dict)
  funds_data: FakeFundsData | None = None


class FakeTickerFactory:
  """Callable ticker factory backed by a dict; entries may be exceptions to simulate failures."""

  def __init__(self, tickers: dict[str, FakeTicker | Exception]):
    self.tickers = tickers
    self.calls: list[str] = []

  def __call__(self, symbol: str) -> FakeTicker:
    self.calls.append(symbol)
    entry = self.tickers.get(symbol)
    if entry is None:
      raise ConnectionError(f"unknown symbol {symbol}")
    if isinstance(entry, Exception):
      raise entry
    return entry
