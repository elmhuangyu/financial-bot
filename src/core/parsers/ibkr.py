"""IBKR (Interactive Brokers) CSV Statement Parser.

Columns are located by the names given in each section's ``Header`` row, so column order changes
in the export do not silently corrupt parsed values.
"""

import csv
import io
import logging
from pathlib import Path
from typing import TextIO

from src.core.models import Account, IBKRStatement, Position, TaxTreatment

logger = logging.getLogger(__name__)

POSITION_ASSET_CATEGORIES = frozenset(
  {"Stocks", "ETFs", "Options", "Bonds", "Funds", "Futures", "Warrants", "Mutual Funds"}
)

# Header-name aliases (IBKR exports vary slightly between report flavours).
_COL_ALIASES: dict[str, tuple[str, ...]] = {
  "asset_category": ("Asset Category",),
  "currency": ("Currency",),
  "symbol": ("Symbol",),
  "account": ("Account",),
  "quantity": ("Quantity",),
  "cost_basis": ("Cost Basis",),
  "close_price": ("Close Price",),
  "value": ("Value",),
  "unrealized_pl": ("Unrealized P/L",),
  "listing_exchange": ("Listing Exch", "Listing Exchange", "Exchange"),
  "name": ("Name",),
  "account_type": ("Account Type",),
  "starting_nav": ("Starting Net Asset Value", "Starting NAV"),
  "ending_nav": ("Ending Net Asset Value", "Ending NAV"),
  "twr": ("Time Weighted Rate of Return", "TWR"),
  "master_account": ("Master Account",),
  "base_currency": ("Base Currency",),
  "field_name": ("Field Name",),
  "field_value": ("Field Value",),
}


def _parse_number(raw: str | None) -> float | None:
  if raw is None:
    return None
  text = raw.strip().replace(",", "")
  if text in ("", "--", "-"):
    return None
  try:
    return float(text)
  except ValueError:
    return None


class _Row:
  """A data row addressable by header column name."""

  def __init__(self, header: list[str], values: list[str]):
    self._map: dict[str, str] = {}
    for i, name in enumerate(header):
      if i < len(values):
        self._map[name] = values[i].strip()
    self.values = values

  def get(self, key: str) -> str | None:
    for alias in _COL_ALIASES.get(key, (key,)):
      if alias in self._map:
        return self._map[alias]
    return None

  def num(self, key: str) -> float | None:
    return _parse_number(self.get(key))


class IBKRParser:
  """Parser for Interactive Brokers Account Summary / Activity CSV statement exports."""

  def __init__(self, account_metadata_overrides: dict[str, dict] | None = None):
    self.account_metadata_overrides = account_metadata_overrides or {}

  def parse_file(self, file_path: str | Path) -> IBKRStatement:
    path = Path(file_path)
    with path.open("r", encoding="utf-8-sig") as f:
      return self.parse_stream(f)

  def parse_string(self, content: str) -> IBKRStatement:
    return self.parse_stream(io.StringIO(content))

  def parse_stream(self, stream: TextIO) -> IBKRStatement:
    statement = IBKRStatement()
    reader = csv.reader(stream)

    headers: dict[str, list[str]] = {}
    raw_positions: list[Position] = []
    # FX inference state for the Open Positions section (per-currency blocks).
    block_currency: str | None = None
    block_totals: dict[str, float] = {}
    inferred_rates: dict[str, tuple[str, float]] = {}
    base_seen = False

    for line_no, row in enumerate(reader, start=1):
      if not row or len(row) < 2:
        continue

      section = row[0].strip()
      record_type = row[1].strip()

      if record_type == "Header":
        headers[section] = [c.strip() for c in row[2:]]
        continue
      if record_type != "Data":
        continue

      header = headers.get(section)
      if header is None:
        self._warn(
          statement, f"line {line_no}: '{section}' data row before any Header row; skipped"
        )
        continue
      data = _Row(header, row[2:])

      if section == "Statement":
        self._parse_statement_field(statement, data)
      elif section == "Account Information":
        base_seen = self._parse_account_info(statement, data) or base_seen
      elif section == "NAV Summary":
        self._parse_nav_summary_row(statement, data, line_no)
      elif section == "Open Positions":
        tag = data.get("asset_category") or ""
        if tag == "Total":
          total = data.num("value")
          if block_currency and total is not None:
            block_totals[block_currency] = total
        elif tag.startswith("Total in "):
          quote = tag.removeprefix("Total in ").strip()
          converted = data.num("value")
          local_total = block_totals.get(block_currency) if block_currency else None
          if block_currency and converted is not None and local_total is not None:
            rate = self._infer_rate(statement, block_currency, local_total, converted, line_no)
            if rate is not None:
              inferred_rates[block_currency] = (quote, rate)
        else:
          cur = data.get("currency")
          if cur:
            block_currency = cur
          self._parse_open_position_row(statement, data, raw_positions, line_no)

    if not base_seen:
      self._warn(
        statement,
        f"No base currency found in Account Information; assuming {statement.base_currency}",
      )
    statement.fx_rates = {statement.base_currency: 1.0}
    for cur, (quote, rate) in inferred_rates.items():
      if quote != statement.base_currency:
        self._warn(
          statement,
          f"FX total for {cur} is quoted in {quote}, not base {statement.base_currency}; ignored",
        )
        continue
      statement.fx_rates[cur] = rate

    statement.positions = raw_positions
    statement.unresolved_currencies = {
      p.currency for p in raw_positions if p.currency not in statement.fx_rates
    }
    for cur in sorted(statement.unresolved_currencies):
      self._warn(
        statement,
        f"No FX rate to {statement.base_currency} could be inferred for {cur}; "
        "positions in this currency cannot be converted",
      )

    self._calculate_cash_positions(statement)
    return statement

  @staticmethod
  def _warn(statement: IBKRStatement, message: str) -> None:
    logger.warning(message)
    statement.warnings.append(message)

  def _infer_rate(
    self,
    statement: IBKRStatement,
    currency: str,
    local_total: float,
    converted_total: float,
    line_no: int,
  ) -> float | None:
    """Rate = converted / local. Sign-safe: short (negative) blocks give a positive rate."""
    if local_total == 0.0:
      self._warn(statement, f"line {line_no}: zero {currency} total; FX rate not inferable")
      return None
    rate = converted_total / local_total
    if rate <= 0:
      self._warn(
        statement,
        f"line {line_no}: {currency} total ({local_total}) and converted total "
        f"({converted_total}) have opposite signs; FX rate ignored",
      )
      return None
    return rate

  def _parse_statement_field(self, statement: IBKRStatement, data: _Row) -> None:
    field_name = data.get("field_name") or ""
    field_value = data.get("field_value") or ""
    if field_name == "BrokerName":
      statement.broker_name = field_value
    elif field_name == "Period":
      statement.period = field_value
    elif field_name == "WhenGenerated":
      statement.generated_at = field_value

  def _parse_account_info(self, statement: IBKRStatement, data: _Row) -> bool:
    master = data.get("master_account")
    base = data.get("base_currency")
    if master:
      statement.master_account = master
    if base:
      statement.base_currency = base
      return True
    return False

  def _parse_nav_summary_row(self, statement: IBKRStatement, data: _Row, line_no: int) -> None:
    currency = data.get("currency") or ""
    if currency == "Total":
      return

    account_id = data.get("account") or ""
    if not account_id:
      self._warn(statement, f"line {line_no}: NAV Summary row without Account; skipped")
      return
    name = data.get("name") or ""
    account_type = data.get("account_type") or ""

    starting_nav = data.num("starting_nav")
    ending_nav = data.num("ending_nav")
    if ending_nav is None:
      self._warn(statement, f"line {line_no}: unparseable Ending NAV for {account_id}; using 0.0")
    twr = 0.0
    raw_twr = data.get("twr") or ""
    if raw_twr.endswith("%"):
      parsed = _parse_number(raw_twr.rstrip("%"))
      twr = parsed / 100.0 if parsed is not None else 0.0

    meta = self.account_metadata_overrides.get(account_id, {})
    owner = meta.get("owner", name)
    acc_type = meta.get("account_type", account_type)
    tax_treatment = meta.get("tax_treatment", self._infer_tax_treatment(account_id, acc_type))
    label = meta.get("label", account_id)

    statement.accounts[account_id] = Account(
      account_id=account_id,
      name=name,
      owner=owner,
      account_type=acc_type,
      tax_treatment=tax_treatment,
      label=label,
      base_currency=currency or statement.base_currency,
      starting_nav=starting_nav or 0.0,
      ending_nav=ending_nav or 0.0,
      time_weighted_return=twr,
    )

  def _parse_open_position_row(
    self,
    statement: IBKRStatement,
    data: _Row,
    positions: list[Position],
    line_no: int,
  ) -> None:
    asset_cat = data.get("asset_category") or ""
    if asset_cat not in POSITION_ASSET_CATEGORIES:
      self._warn(statement, f"line {line_no}: unsupported asset category {asset_cat!r}; skipped")
      return

    account_id = data.get("account") or ""
    # Rows without an account are aggregates across all accounts in the statement.
    if not account_id:
      return

    symbol = data.get("symbol") or ""
    currency = data.get("currency") or ""
    quantity = data.num("quantity")
    close_price = data.num("close_price")
    value = data.num("value")
    if not symbol or not currency or quantity is None or value is None:
      self._warn(
        statement,
        f"line {line_no}: position row missing symbol/currency/quantity/value "
        f"({symbol or '?'} @ {account_id}); skipped",
      )
      return

    positions.append(
      Position(
        source="IBKR",
        account_id=account_id,
        symbol=symbol,
        asset_category=asset_cat,
        currency=currency,
        quantity=quantity,
        cost_basis=data.num("cost_basis"),
        close_price=close_price if close_price is not None else 0.0,
        market_value=value,
        unrealized_pl=data.num("unrealized_pl"),
        listing_exchange=data.get("listing_exchange") or "",
      )
    )

  def _calculate_cash_positions(self, statement: IBKRStatement) -> None:
    """Derive cash per account as NAV (base currency) minus position values (base currency).

    Accounts holding positions in a currency without a known FX rate are skipped (with a warning)
    rather than computed with an assumed rate.
    """
    account_pos_val_base: dict[str, float] = {}
    unconvertible_accounts: set[str] = set()

    for pos in statement.positions:
      rate = statement.fx_rates.get(pos.currency)
      if rate is None:
        unconvertible_accounts.add(pos.account_id)
        continue
      account_pos_val_base[pos.account_id] = (
        account_pos_val_base.get(pos.account_id, 0.0) + pos.market_value * rate
      )

    statement.cash_positions.clear()
    for acc_id, account in statement.accounts.items():
      if acc_id in unconvertible_accounts:
        self._warn(
          statement,
          f"Cash for account {acc_id} not derived: it holds positions without an FX rate",
        )
        continue
      pos_val = account_pos_val_base.get(acc_id, 0.0)
      cash_val = account.ending_nav - pos_val

      if abs(cash_val) >= 0.005:
        cur = account.base_currency or statement.base_currency
        statement.cash_positions.append(
          Position(
            source="IBKR",
            account_id=acc_id,
            symbol=f"{cur}.CASH",
            asset_category="Cash",
            currency=cur,
            quantity=cash_val,
            cost_basis=cash_val,
            close_price=1.0,
            market_value=cash_val,
            unrealized_pl=0.0,
          )
        )

  @staticmethod
  def _infer_tax_treatment(account_id: str, account_type: str) -> TaxTreatment:
    lower_id = account_id.lower()
    lower_type = account_type.lower()

    if "master" in lower_type or "master" in lower_id:
      return TaxTreatment.MASTER
    if "tfsa" in lower_id or "tsfa" in lower_id or "tfsa" in lower_type:
      return TaxTreatment.TAX_FREE
    if "rrsp" in lower_id or "srsp" in lower_id or "rrsp" in lower_type:
      return TaxTreatment.TAX_DEFERRED
    if "margin" in lower_id or "cash" in lower_id or "taxable" in lower_type:
      return TaxTreatment.TAXABLE
    return TaxTreatment.UNKNOWN


def parse_ibkr_csv(
  file_path: str | Path, account_metadata_overrides: dict[str, dict] | None = None
) -> IBKRStatement:
  """Convenience helper to parse an IBKR CSV statement file."""
  parser = IBKRParser(account_metadata_overrides=account_metadata_overrides)
  return parser.parse_file(file_path)
