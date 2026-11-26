# Portfolio Normalization Specification

This specification defines the objective and scope, user-provided inputs, multi-source ingestion protocol, dynamic metadata enrichment, multi-currency normalization mathematics, reconciliation procedure, and output deliverable format for standardizing disparate financial holdings into a unified dataset within `financial-bot`.

---

## 1. Objective & Scope

The Portfolio Normalization process converts heterogeneous raw financial data from multiple institutions, account types, and currencies into a single, canonical, auditable holding dataset.

### Core Objectives:
1. **Multi-Source Ingestion**: Ingest statements across multiple brokerages, employer retirement plans, and direct crypto holdings.
2. **Cash & Liquidity Standardization**: Extract and normalize all uninvested cash and settlement balances per account and currency.
3. **Account & Tax Metadata Resolution**: Join account identifiers with canonical ownership and tax treatment categories (`Taxable`, `Tax-Free`, `Tax-Deferred`).
4. **Dynamic Market Enrichment**: Derive security metadata dynamically via market data APIs without static ticker dictionaries.
5. **Dual-Currency Valuation**: Convert market value, cost basis, and unrealized profit/loss into standard dual base currencies (USD and CAD).
6. **Reconciliation & Quality Control**: Ensure row-level records reconcile exactly with statement Net Asset Values (NAVs).
7. **Deliverable Production**: Export the final normalized dataset to `data/output/normalized_holdings.csv`.

---

## 2. Required Input

Defines what the **user** must provide to the system prior to running portfolio normalization.

### 2.1 Source Statements & Data Files (in `data/input/`)
- **Statement Types**: Raw statement files across institutions, including:
  - Brokerage monthly activity statements or position exports (CSV, PDF).
  - Employer group retirement plan summaries (e.g., Manulife, 401(k) / RRSP portals).
  - Crypto exchange exports or wallet position summaries.
  - Bank cash / savings balance summaries.
- **Coverage**: All active accounts, uninvested cash / settlement balances, security quantities, and cost basis.
- *Note: Formats and column headers naturally vary across institutions; ingestion parsers in Process handle standardization.*

### 2.2 User Parameters & Assumptions
- **Account Metadata Mapping**: Account names, beneficiary owners, account types (`TFSA`, `RRSP`, `Margin`, `401(k)`, `HSA`), and tax categories (`Taxable`, `Tax-Free`, `Tax-Deferred`).
- **Institutional Fund Proxies**: Details / descriptions of unlisted employer retirement funds (e.g., internal fund code matching a benchmark index).
- **Target Base Currencies**: Reporting base currencies (defaults to `USD` and `CAD`).
- **Symbol Override Map (optional)**: user-maintained broker-symbol → data-provider-symbol exceptions (e.g. in `data/input/`).

---

## 3. Process

Defines the complete end-to-end technical, enrichment, currency conversion, and reconciliation workflow.

### 3.1 Multi-Source Ingestion & Cash Handling
- Ingest source files from `data/input/` using dedicated modular parsers (e.g., `src/core/parsers/ibkr.py`, `src/core/parsers/manulife.py`).
- Map records to the intermediate `Position` model (`source`, `account_id`, `symbol`, `asset_category`, `currency`, `quantity`, `cost_basis`, `close_price`, `market_value`, `unrealized_pl`).
- **Cash & Liquidity Standardization**:
  - Uninvested cash, money market deposits, and settlement balances are represented as distinct line items:
    - `symbol`: `f"{currency}.CASH"` (e.g., `USD.CASH`, `CAD.CASH`).
    - `asset_name`: `f"{currency} Cash / Settlement"`.
    - `asset_class`: `"Cash & Equivalents"`, `asset_subclass`: `"Cash"`.
    - `quantity`: equal to reported cash balance, `close_price_local`: `1.0`.

### 3.2 Account Metadata & Tax Regime Mapping
- Join account identifiers with canonical metadata:
  - **Taxable**: Non-registered accounts, margin accounts, taxable corporate accounts.
  - **Tax-Free**: Canadian TFSA, US Roth IRA, Roth 401(k), Health Savings Accounts (HSA).
  - **Tax-Deferred**: Canadian RRSP, Spousal RRSP, DPSP, LIRA, RRIF; US Traditional 401(k), Traditional IRA.

### 3.3 Dynamic Metadata Enrichment & Classification Engine
> [!IMPORTANT]
> **Zero Static Ticker Dictionaries**: Do not hardcode static ticker lists in code. Classify securities dynamically via market data APIs.

1. **Dynamic API Resolution**:
   - Query external market data APIs (e.g., `yfinance.Ticker(symbol).info`).
   - Extract `shortName`/`longName`, `quoteType`, `category`, `sector`, `industry`, `country`.
   - **Symbol normalization**: convert broker symbols to the data provider's convention with generic rules (e.g. exchange suffixes such as `.TO`/`.V`, share-class separators `BRK B` → `BRK-B`), plus an **optional user override map** for exceptions (stored under `data/input/`, never hardcoded in `src/core/`).
2. **Asset Class Taxonomy** — classify by **underlying economic exposure, not listing exchange or trading currency**:
   - **Digital Assets**: `category` contains `Digital Assets`/`Crypto`, or `quoteType == "CRYPTOCURRENCY"`.
   - **Fixed Income**: bond funds, treasuries, aggregate fixed income ETFs (from fund `category` / asset-class metadata).
   - **Cash & Equivalents**: cash, settlement balances, money market funds.
   - **Equity region** (`US Equities`, `Canadian Equities`, `International Equities`):
     - *Individual stocks*: the issuer's `country`.
     - *Funds/ETFs*: the fund's category / benchmark description or look-through regional exposure. A Canadian-listed, CAD-priced fund tracking the S&P 500 (e.g. a `.TO` S&P 500 ETF) is **US Equities**; a US-listed fund tracking developed ex-US markets is **International Equities**.
     - Listing suffix (`.TO`/`.V`) or `currency == CAD` is **never** sufficient evidence of Canadian exposure.
     - Multi-region funds (e.g. global all-in-one or balanced funds) may be split proportionally using look-through regional/asset-class weights, or labelled `Multi-Asset / Global` if weights are unavailable.
3. **Sector Normalization (Morningstar / Yahoo sector taxonomy)**:
   - Yahoo Finance reports sectors in the Morningstar-style 11-sector taxonomy, which differs in naming from GICS (e.g. `Technology` vs. GICS "Information Technology", `Consumer Cyclical`/`Consumer Defensive` vs. GICS "Consumer Discretionary"/"Consumer Staples", `Financial Services` vs. "Financials", `Basic Materials` vs. "Materials"). Normalize to this provider taxonomy: `Technology`, `Communication Services`, `Consumer Cyclical`, `Consumer Defensive`, `Financial Services`, `Healthcare`, `Industrials`, `Energy`, `Utilities`, `Real Estate`, `Basic Materials`. Do not label it "GICS".
4. **Unlisted Institutional Funds Resolution**:
   - Inject benchmark proxy parameters via `custom_overrides` for employer retirement funds without public tickers.
5. **Unresolved Enrichment Must Be Surfaced**: if a lookup fails or returns incomplete metadata, set `metadata_resolved = false`, `asset_class = Other` and `asset_subclass`/`sector`/`industry = Unresolved` (never silently default to a plausible class such as `US Equities`); failed lookups are never cached. Derivatives (options, futures) and individual bonds are classified from the statement's asset category (`Derivatives` / `Fixed Income`) and are not sent to the market-data API. For every unresolved row, record the symbol and reason in `data/output/normalization_exceptions.csv`, and list it in the report's data-quality section.

### 3.4 Multi-Currency Normalization Mathematics
Convert all financial metrics into the target base currencies (default USD and CAD) using a **per-currency FX map**, not a single scalar rate:
- Build $\text{FX} = \{\text{CCY} \to R_{\text{CCY} \to \text{USD}}\}$ for every currency present (with $R_{\text{USD} \to \text{USD}} = 1$), from statement-stated rates where available, otherwise market quotes at the statement date. Record source and as-of date per rate.
- For any position in currency $c$ and base currency $b$:
  $$\text{value}_b = \text{value}_{\text{local}} \times \frac{R_{c \to \text{USD}}}{R_{b \to \text{USD}}}$$
- **Unknown currencies**: if a position's currency is missing from the FX map, do not assume 1.0 — flag the row in `normalization_exceptions.csv`, exclude it from converted totals, and report the excluded amount.
- Cost basis conversion: use the same as-of rate for a consistent snapshot, and note that tax ACB in the home currency requires transaction-date rates (out of scope here).

### 3.5 Balance Reconciliation & Quality Control
- **Account NAV Cross-Check**:
  $$\sum_{h \in \text{Holdings}(A)} \text{market\_value\_usd}(h) \approx \text{StatementEndingNAV}(A) \quad (\text{tolerance } \pm \$1.00)$$
- **Portfolio NAV Reconciliation**: Sum of all normalized holdings must equal sum of all statement ending NAVs.
- **Unresolved Security Audit**: Report the count and value of rows with `metadata_resolved = false` and FX exceptions; the run is only "clean" if both are zero, otherwise the gaps are disclosed (never silently defaulted).

### 3.6 Standard Operating Procedure (SOP)
```mermaid
graph TD
    A["1. Ingest Raw Statement Files from data/input/"] --> B["2. Extract Positions & Cash Balances"]
    B --> C["3. Query Dynamic Market Metadata (yfinance)"]
    C --> D["4. Apply Custom Overrides for Institutional Funds"]
    D --> E["5. Convert Currencies to USD & CAD"]
    E --> F["6. Reconcile Account Balances & Total NAV"]
    F --> G["7. Export data/output/normalized_holdings.csv"]
```

1. Inspect raw statements in `data/input/`.
2. Execute normalization script in `data/tmp/normalize_portfolio.py` via `uv run`.
3. Verify account balance reconciliation in console logs.
4. Export normalized dataset to `data/output/normalized_holdings.csv`.

---

## 4. Output Template

Defines the output deliverables generated in `data/output/`.

### 4.0 Exceptions Deliverable (`data/output/normalization_exceptions.csv`)
`source,account_id,symbol,issue_type,detail,market_value_local,currency` — `issue_type` ∈ {`unresolved_symbol`, `unclassified_asset`, `missing_fx`, `nav_mismatch`}.

### 4.1 Data Deliverable (`data/output/normalized_holdings.csv`)

The normalization stage produces a canonical CSV dataset adhering strictly to the schema below:

```csv
source,account_id,account_label,owner,account_type,tax_treatment,symbol,asset_name,asset_class,asset_subclass,sector,industry,currency,quantity,close_price_local,cost_basis_local,market_value_local,unrealized_pl_local,market_value_usd,cost_basis_usd,unrealized_pl_usd,market_value_cad,cost_basis_cad,unrealized_pl_cad
```

### 4.2 Target Field Definitions

| Field Name | Type | Description | Example |
| :--- | :--- | :--- | :--- |
| `source` | string | Source institution or statement identifier | `IBKR`, `Manulife` |
| `account_id` | string | Normalized account key (mask real account numbers, e.g. last 4 digits) | `IBKR-XXXX1234/taxable`, `GRP-PLAN/rrsp` |
| `account_label` | string | Human-readable display label | `Primary Taxable Account` |
| `owner` | string | Beneficiary owner name | `Primary Holder`, `Joint` |
| `account_type` | string | Account category | `TFSA`, `RRSP`, `Margin`, `401(k)` |
| `tax_treatment` | string | Tax regime (`Taxable`, `Tax-Free`, `Tax-Deferred`, `Unknown` when the account cannot be matched — never assume `Taxable`) | `Tax-Deferred` |
| `symbol` | string | Ticker symbol or fund identifier as reported by the source | `AAPL`, `BRK B`, `USD.CASH` |
| `market_data_symbol` | string | Symbol actually queried at the market-data provider after normalization / user override; empty if not queried (cash, derivatives, bonds, unlisted funds) | `BRK-B`, `XUS.TO` |
| `asset_name` | string | Descriptive security name | `Apple Inc.`, `US Cash / Settlement` |
| `asset_class` | string | High-level asset class (`US Equities`, `Canadian Equities`, `International Equities`, `Digital Assets`, `Fixed Income`, `Cash & Equivalents`, `Real Estate`, `Commodities`, `Derivatives`, `Other`) | `US Equities`, `Derivatives` |
| `asset_subclass` | string | Granular security type; `Unresolved` if metadata lookup failed | `Individual Stock`, `Broad Index ETF`, `Unresolved` |
| `is_fund` | bool | Pooled vehicle (ETF / mutual fund) eligible for look-through | `true` |
| `metadata_resolved` | bool | `false` if classification metadata could not be retrieved; such rows must appear in `normalization_exceptions.csv` | `true` |
| `sector` | string | Provider (Morningstar/Yahoo) sector or asset category | `Technology`, `Cash`, `Unresolved` |
| `industry` | string | Industry group or benchmark index | `Semiconductors`, `S&P 500 Index` |
| `currency` | string | Denominated currency of the position | `USD`, `CAD` |
| `quantity` | float | Number of shares, units, or crypto tokens | `150.0` |
| `close_price_local` | float | Unit market price in denominated currency | `220.50` |
| `cost_basis_local` | float \| null | Total cost basis in denominated currency; null when the source does not report it (never substitute market value) | `25000.00` |
| `market_value_local`| float | Total market value in denominated currency | `33075.00` |
| `unrealized_pl_local`| float \| null | Unrealized profit/loss in denominated currency; null if cost basis is unknown | `8075.00` |
| `market_value_usd` | float | Total market value converted to USD | `33075.00` |
| `cost_basis_usd` | float \| null | Total cost basis converted to USD | `25000.00` |
| `unrealized_pl_usd` | float \| null | Unrealized profit/loss in USD | `8075.00` |
| `market_value_cad` | float | Total market value converted to CAD | `45535.00` |
| `cost_basis_cad` | float \| null | Total cost basis converted to CAD | `34418.00` |
| `unrealized_pl_cad` | float \| null | Unrealized profit/loss in CAD | `11117.00` |
