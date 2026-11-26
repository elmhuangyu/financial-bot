"""Unit tests for IBKR CSV Parser."""

from pathlib import Path

import pytest

from src.core.models import TaxTreatment
from src.core.parsers.ibkr import IBKRParser, parse_ibkr_csv

FIXTURES_DIR = Path(__file__).parent / "data"


def test_parse_fixture_ibkr_file():
  fixture_file = FIXTURES_DIR / "sample_ibkr.csv"
  assert fixture_file.exists(), f"Missing fixture file {fixture_file}"

  statement = parse_ibkr_csv(fixture_file)

  assert statement.broker_name == "Interactive Brokers Canada Inc."
  assert statement.period == "August 21, 2026"
  assert statement.base_currency == "USD"
  assert statement.master_account == "F1000000"
  assert len(statement.accounts) == 4

  # Check account tax treatments
  assert statement.accounts["F1000000"].tax_treatment == TaxTreatment.MASTER
  assert statement.accounts["U1000001/tsfa"].tax_treatment == TaxTreatment.TAX_FREE
  assert statement.accounts["U1000002/rrsp"].tax_treatment == TaxTreatment.TAX_DEFERRED
  # No tax keyword in id/type -> UNKNOWN (never silently assumed taxable)
  assert statement.accounts["U1000003/joint"].tax_treatment == TaxTreatment.UNKNOWN

  # Check CAD FX rate: 8250.0 / 11000.0 = 0.75
  assert statement.fx_rates["CAD"] == pytest.approx(0.75)
  assert statement.fx_rates["USD"] == pytest.approx(1.0)
  assert statement.unresolved_currencies == set()
  assert statement.fx_rates_in("CAD")["USD"] == pytest.approx(1 / 0.75)

  # Check positions (aggregate summary rows filtered out)
  # Account positions: CCO (U1), ENB (U3), AAPL (U1), AAPL (U2), MSFT (U2), NVDA (U1), SPYM (U2) = 7 positions
  assert len(statement.positions) == 7

  # Check total NAV
  assert statement.total_nav == pytest.approx(367100.0)

  # Check derived cash balances
  # F1000000: NAV 100.0, 0 positions -> 100.0 cash
  # U1000001/tsfa: NAV 105000.0, positions: CCO (6000 CAD * 0.75 = 4500 USD) + AAPL (15000 USD) + NVDA (30000 USD) = 49500 USD -> Cash = 55500.0 USD
  # U1000002/rrsp: NAV 210000.0, positions: AAPL (15000 USD) + MSFT (35000 USD) + SPYM (50000 USD) = 100000.0 USD -> Cash = 110000.0 USD
  # U1000003/joint: NAV 52000.0, positions: ENB (5000 CAD * 0.75 = 3750 USD) -> Cash = 48250.0 USD
  cash_by_acc = {p.account_id: p.market_value for p in statement.cash_positions}
  assert cash_by_acc["F1000000"] == pytest.approx(100.0)
  assert cash_by_acc["U1000001/tsfa"] == pytest.approx(55500.0)
  assert cash_by_acc["U1000002/rrsp"] == pytest.approx(110000.0)
  assert cash_by_acc["U1000003/joint"] == pytest.approx(48250.0)


def test_parse_string_stream():
  parser = IBKRParser()
  sample_csv = """Statement,Header,Field Name,Field Value
Statement,Data,BrokerName,Test Broker
Statement,Data,Period,January 2026
Account Information,Header,Name,Master Account,Accounts Included,Base Currency
Account Information,Data,Alice,F999,"F999, U999",USD
NAV Summary,Header,Currency,Name,Account,Account Type,Starting Net Asset Value,Ending Net Asset Value,Time Weighted Rate of Return
NAV Summary,Data,USD,Alice,U999/tfsa,Advisor Client,1000.0,1200.0,20%
Open Positions,Header,Asset Category,Currency,Symbol,Account,Quantity,Cost Basis,Close Price,Value,Unrealized P/L
Open Positions,Data,Stocks,USD,AAPL,U999/tfsa,10,1000.0,120.0,1200.0,200.0
"""
  statement = parser.parse_string(sample_csv)
  assert statement.broker_name == "Test Broker"
  assert len(statement.accounts) == 1
  assert len(statement.positions) == 1
  assert statement.positions[0].symbol == "AAPL"


_HEADERS = """Account Information,Header,Name,Master Account,Accounts Included,Base Currency
Account Information,Data,Synthetic Owner,F1,"F1, U1",USD
NAV Summary,Header,Currency,Name,Account,Account Type,Starting Net Asset Value,Ending Net Asset Value,Time Weighted Rate of Return
NAV Summary,Data,USD,Synthetic Owner,U1/margin,Individual,10000,20000,1%
"""
_POS_HEADER = (
  "Open Positions,Header,Asset Category,Currency,Symbol,Account,Quantity,Cost Basis,"
  "Close Price,Value,Unrealized P/L\n"
)


def test_multi_currency_fx_and_short_blocks():
  # CAD block is net short (negative totals): rate must still be inferred sign-safely.
  csv_text = (
    _HEADERS
    + _POS_HEADER
    + """Open Positions,Data,Stocks,CAD,MAPLE,U1/margin,-100,-4000,50,-5000,-1000
Open Positions,Data,Total,,,,,-4000,,-5000,-1000
Open Positions,Data,Total in USD,,,,,-3000,,-3750,-750
Open Positions,Data,Stocks,EUR,EUROX,U1/margin,10,900,100,1000,100
Open Positions,Data,Total,,,,,900,,1000,100
Open Positions,Data,Total in USD,,,,,990,,1100,110
Open Positions,Data,Stocks,USD,USCO,U1/margin,50,4000,100,5000,1000
Open Positions,Data,Total,,,,,4000,,5000,1000
"""
  )
  st = IBKRParser().parse_string(csv_text)
  assert st.fx_rates == pytest.approx({"USD": 1.0, "CAD": 0.75, "EUR": 1.1})
  short = next(p for p in st.positions if p.symbol == "MAPLE")
  assert short.quantity == -100
  assert short.market_value == -5000
  # Cash = 20000 - (-3750 + 1100 + 5000)
  assert st.cash_positions[0].market_value == pytest.approx(17650.0)


def test_missing_fx_rate_is_flagged_not_defaulted(caplog):
  csv_text = (
    _HEADERS
    + _POS_HEADER
    + """Open Positions,Data,Stocks,GBP,LONCO,U1/margin,10,900,100,1000,100
Open Positions,Data,Total,,,,,900,,1000,100
"""
  )
  with caplog.at_level("WARNING"):
    st = IBKRParser().parse_string(csv_text)
  assert "GBP" not in st.fx_rates
  assert st.unresolved_currencies == {"GBP"}
  assert st.cash_positions == []  # not derived with an assumed 1.0 rate
  assert any("GBP" in w for w in st.warnings)
  assert "GBP" in caplog.text


def test_header_based_columns_and_bad_rows(caplog):
  # Columns reordered + extra Listing Exch column; one row with an unparseable quantity.
  csv_text = (
    _HEADERS
    + "Open Positions,Header,Symbol,Account,Asset Category,Currency,Listing Exch,Value,"
    + "Quantity,Close Price,Cost Basis,Unrealized P/L\n"
    + """Open Positions,Data,MAPLE,U1/margin,Stocks,CAD,VENTURE,"1,500.5",30,50.0167,1200,300.5
Open Positions,Data,BROKEN,U1/margin,Stocks,CAD,TSE,100,n/a,1,1,0
Open Positions,Data,NOCOST,U1/margin,Stocks,CAD,TSE,100,10,10,--,--
"""
  )
  with caplog.at_level("WARNING"):
    st = IBKRParser().parse_string(csv_text)
  assert [p.symbol for p in st.positions] == ["MAPLE", "NOCOST"]
  maple = st.positions[0]
  assert maple.market_value == pytest.approx(1500.5)
  assert maple.quantity == 30
  assert maple.cost_basis == 1200
  assert maple.listing_exchange == "VENTURE"
  assert st.positions[1].cost_basis is None
  assert "BROKEN" in caplog.text


def test_missing_header_and_fields_warn():
  csv_text = """Open Positions,Data,Stocks,USD,AAPL,U1,1,1,1,1,0
NAV Summary,Header,Currency,Name,Account,Account Type,Starting Net Asset Value,Ending Net Asset Value
NAV Summary,Data,USD,Someone,,Individual,1,2
"""
  st = IBKRParser().parse_string(csv_text)
  assert st.positions == []
  assert st.accounts == {}
  assert len(st.warnings) >= 2
