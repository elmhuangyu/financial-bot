"""Financial Bot Core Package."""

from src.core.efficient_frontier import (
  EfficientFrontierEngine,
  EfficientFrontierResult,
  FrontierPoint,
  OptimizationError,
  PortfolioStats,
)
from src.core.enrichment import (
  HoldingEnricher,
  normalize_sector_name,
)
from src.core.lookthrough import (
  ETFConstituentProfile,
  ETFLookThroughEngine,
  LookThroughSectorAllocation,
  LookThroughStockExposure,
)
from src.core.market_data import (
  canonical_symbol,
  normalize_issuer_name,
  resolve_market_symbol,
)
from src.core.models import (
  Account,
  AssetClass,
  EnrichedHolding,
  IBKRStatement,
  MissingFXRateError,
  Position,
  TaxTreatment,
)
from src.core.parsers.ibkr import IBKRParser, parse_ibkr_csv
from src.core.parsers.manulife import ManulifeParser

__all__ = [
  "Account",
  "AssetClass",
  "ETFConstituentProfile",
  "ETFLookThroughEngine",
  "EfficientFrontierEngine",
  "EfficientFrontierResult",
  "EnrichedHolding",
  "FrontierPoint",
  "HoldingEnricher",
  "IBKRParser",
  "IBKRStatement",
  "LookThroughSectorAllocation",
  "LookThroughStockExposure",
  "ManulifeParser",
  "MissingFXRateError",
  "OptimizationError",
  "PortfolioStats",
  "Position",
  "TaxTreatment",
  "canonical_symbol",
  "normalize_issuer_name",
  "normalize_sector_name",
  "parse_ibkr_csv",
  "resolve_market_symbol",
]
