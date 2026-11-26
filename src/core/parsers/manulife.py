"""Manulife Group Retirement Statement Parser."""

import logging
import math
import re
from pathlib import Path
from typing import TextIO

from src.core.models import Position

logger = logging.getLogger(__name__)

# A fund header occupies its own line: optional "Image icon" prefix, a 4-digit fund code,
# a spaced hyphen, then a fund name that starts with a letter (so "2026 - 2027" never matches).
_FUND_HEADER_RE = re.compile(
  r"^[ \t]*(?:Image icon[ \t]+)?(?P<code>\d{4})[ \t]+-[ \t]+(?P<name>[A-Za-z][^\n]*?)[ \t]*$",
  re.MULTILINE,
)
_TOTAL_RE = re.compile(r"^[ \t]*TOTAL[ \t]+\$?(?P<total>-?[\d,]+(?:\.\d+)?)[ \t]*$", re.MULTILINE)
# Contribution row: <label> <units> <unit value> <current value>, anchored at end of line.
_UNIT_ROW_RE = re.compile(
  r"^(?P<label>[^\n\d][^\n]*?)[ \t]+(?P<units>-?[\d,]*\d\.\d+)[ \t]+"
  r"(?P<price>[\d,]*\d\.\d+)[ \t]+(?P<value>-?[\d,]*\d\.\d+)[ \t]*$",
  re.MULTILINE,
)

# Relative tolerance for units x price vs. reported value reconciliation (unit values are
# typically printed with 3 decimals, so allow small rounding differences).
RECONCILIATION_REL_TOL = 1e-3


def _num(text: str) -> float:
  return float(text.replace(",", ""))


class ManulifeParser:
  """Parser for Manulife group retirement text exports."""

  def __init__(self) -> None:
    self.warnings: list[str] = []

  def _warn(self, message: str) -> None:
    logger.warning(message)
    self.warnings.append(message)

  def parse_file(
    self,
    file_path: str | Path,
    account_id: str = "MANULIFE/group-rrsp",
    currency: str = "CAD",
  ) -> list[Position]:
    path = Path(file_path)
    with path.open("r", encoding="utf-8") as f:
      return self.parse_stream(f, account_id=account_id, currency=currency)

  def parse_stream(
    self,
    stream: TextIO,
    account_id: str = "MANULIFE/group-rrsp",
    currency: str = "CAD",
  ) -> list[Position]:
    return self.parse_text(stream.read(), account_id=account_id, currency=currency)

  def parse_text(
    self,
    text: str,
    account_id: str = "MANULIFE/group-rrsp",
    currency: str = "CAD",
  ) -> list[Position]:
    """Parse fund blocks. Cost basis / unrealized P&L are not reported and are left as None."""
    positions: list[Position] = []
    headers = list(_FUND_HEADER_RE.finditer(text))

    for idx, header in enumerate(headers):
      fund_code = header.group("code")
      end = headers[idx + 1].start() if idx + 1 < len(headers) else len(text)
      block = text[header.end() : end]

      total_match = _TOTAL_RE.search(block)
      if not total_match:
        self._warn(f"Fund {fund_code}: no TOTAL line found; block skipped")
        continue
      total_value = _num(total_match.group("total"))

      rows = list(_UNIT_ROW_RE.finditer(block[: total_match.start()]))
      total_quantity = 0.0
      rows_value = 0.0
      unit_price = 0.0
      for row in rows:
        units = _num(row.group("units"))
        price = _num(row.group("price"))
        value = _num(row.group("value"))
        if not math.isclose(units * price, value, rel_tol=RECONCILIATION_REL_TOL, abs_tol=0.01):
          self._warn(
            f"Fund {fund_code}: units x unit value ({units} x {price} = {units * price:.2f}) "
            f"does not match reported value {value:.2f}"
          )
        total_quantity += units
        rows_value += value
        unit_price = price

      if rows:
        if not math.isclose(rows_value, total_value, rel_tol=RECONCILIATION_REL_TOL, abs_tol=0.01):
          self._warn(
            f"Fund {fund_code}: sum of contribution rows ({rows_value:.2f}) does not match "
            f"TOTAL ({total_value:.2f})"
          )
      else:
        self._warn(
          f"Fund {fund_code}: no unit rows found; recording 1 unit priced at the TOTAL value"
        )
        total_quantity = 1.0
        unit_price = total_value

      positions.append(
        Position(
          source="Manulife",
          account_id=account_id,
          symbol=f"ML_{fund_code}",
          asset_category="Mutual Funds",
          currency=currency,
          quantity=total_quantity,
          cost_basis=None,
          close_price=unit_price,
          market_value=total_value,
          unrealized_pl=None,
        )
      )

    return positions
