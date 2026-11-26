# Retirement & Decumulation Planning Report Specification

This specification defines the objective, user-provided inputs, modeling methodology, and deliverable output templates for generating the Retirement & Decumulation Planning Report (accumulation, FIRE timing, and longevity analysis) within `financial-bot`.

---

## 1. Objective & Scope

- **Business Purpose**: Assess whether, when, and how safely a household can retire, and how to draw down its accounts tax-efficiently afterwards.
- **Questions Answered**:
  1. Accumulation trajectory and Monte Carlo distribution of the date at which the portfolio reaches the user's retirement target (P10 / P50 / P90).
  2. Sensitivity of outcomes to the user's candidate retirement targets, spending levels, real-estate strategies, and post-retirement asset allocations.
  3. Longevity safety: probability of portfolio depletion ("ruin") by the user's planning age, and sequence-of-returns risk.
  4. Government pension claim timing (jurisdiction-specific; see Section 3.6).
  5. A multi-account decumulation schedule across tax-deferred, tax-free, and taxable buckets.
- **Target Deliverables**:
  - Markdown Report: `data/output/retirement_planning_report.md`
  - Structured Data: `data/output/scenario_comparison_matrix.csv`, `data/output/yearly_decumulation_schedule.csv`
  - Interactive dashboard: **only when the user explicitly requests one** (AGENTS.md §7.3; see the `html-dashboard` skill). Never produced by default.

---

## 2. Required Input

All monetary amounts and scenario values below are **user inputs**. The agent must ask for any that are missing rather than assume them. Do not copy example figures from prior runs.

### 2.1 Source Statements & Data Files (in `data/input/`)
- Current holdings, ideally the upstream `data/output/normalized_holdings.csv` (see [`../portfolio_normalization/SPEC.md`](../portfolio_normalization/SPEC.md)), classified by tax bucket (Tax-Deferred, Tax-Free, Taxable).
- Liabilities: mortgage/loan balances, rates, amortization, interest deductibility.
- Real estate (if any): market value, ACB, net rental cash flow, carrying costs.
- Statutory pension statements where available (e.g. CPP Statement of Contributions, OAS residency history).

### 2.2 User Parameters & Assumptions
- **Household Profile**: birth years, tax residency, planned retirement age(s) or window, planning (longevity) age.
- **Reporting Currency**: defaults to the currency the household spends in. All CSV and report values are expressed in this currency; positions in other currencies are converted with the per-currency FX map documented in the report header.
- **Spending**: baseline annual spending plus the set of alternative spending levels to compare, in **constant (real) reporting-currency dollars**.
- **Retirement Targets**: one or more candidate portfolio thresholds (or a safe-withdrawal-rate rule) to compare.
- **Real Estate Options**: which strategies from Section 3.4 to evaluate, the transaction cost rate, and (for the contingency sale) the liquidity floor that triggers a sale.
- **Capital Market Assumptions (CMAs)** for each asset class or candidate allocation: expected return, volatility, correlations, and the **return basis** (see 3.1). Sourcing options, in order of preference:
  1. User-supplied assumptions.
  2. Published long-run CMAs from a named institution (e.g. a major asset manager's annual long-term outlook, or a national financial-planning body's projection assumption guidelines). Record the publisher and edition.
  3. Historical calibration via `src/core/` utilities (prefer windows spanning multiple market cycles). State the window and any adjustments.
- **Inflation Assumption**: expected CPI path (single rate or scenario-specific).
- **Cash Buffer Rule**: number of years of spending held in cash (optional; e.g. 0–3).

---

## 3. Process

### 3.1 Return Basis Declaration (Mandatory)
Every run must declare whether returns are **nominal** or **real** and keep every series on the same basis.
- **Recommended**: model in **real** terms (real returns, constant-dollar spending and targets), and model inflation separately only where nominal effects matter (tax-bracket indexation lags, non-indexed pensions, nominal mortgage payments, capital gains on nominal ACB).
- If CMAs are published in nominal terms, convert: $r_{\text{real}} = \frac{1 + r_{\text{nom}}}{1 + \pi} - 1$.
- The report header must state the basis and the inflation assumption.

### 3.2 Return Generation
- Use the shared engine in `src/core/monte_carlo.py` (see [`../monte_carlo/SPEC.md`](../monte_carlo/SPEC.md)) to generate correlated asset or blend return paths. Do not write a separate stochastic engine.
- Retirement planning runs at **annual** steps: generate annual returns (or aggregate higher-frequency paths to annual) and apply the cash-flow, tax, and withdrawal logic below in an annual loop in the ad-hoc script under `data/tmp/`. The engine provides return paths; the cash-flow layer is run-specific.
- Fat tails: if Student-$t$ shocks are used, draw them at annual (or monthly) frequency, as described in the Monte Carlo spec, so the tails survive aggregation.
- Use **≥ 10,000 paths** and a recorded random seed.

### 3.3 Cash Buffer & Allocation Comparison
1. **Cash Buffer (optional)**: hold $B$ years of spending in cash. In years where the risky portfolio return is negative, spending is drawn from the buffer first; in positive years the buffer is refilled.
2. **Post-Retirement Allocations**: compare the allocations the user specifies (e.g. all-equity versus equity/bond blends). Derive each blend's return and volatility from the CMAs in 2.2 using $\mu_p = \mathbf{w}^T\boldsymbol{\mu}$ and $\sigma_p = \sqrt{\mathbf{w}^T\boldsymbol{\Sigma}\mathbf{w}}$. Never reuse numbers from a previous run.

### 3.4 Real Estate Strategies (if applicable)
1. **Keep & Rent**: hold the property and receive net rental cash flow, indexed at the user's assumed rent-growth rate.
2. **Sell at Retirement**: liquidate at retirement. Net proceeds, after mortgage payoff, transaction costs (user input), and capital gains tax, are added to the liquid portfolio.
3. **Contingency Sale**: keep and rent, but sell automatically in any year in which liquid assets fall below the user-specified liquidity floor.

### 3.5 Scenario Framework
Scenarios are named **Conservative / Baseline / Optimistic** (AGENTS.md convention) for CMA and inflation variations. Strategy dimensions (target, spending, allocation, real estate) are crossed with these as the user requests. The comparison matrix reports for each scenario:
- Median and P10/P90 retirement date, or the age at which the target is first reached.
- **Success probability**: share of paths with liquid assets > 0 at the planning age, which is $1 - \text{ruin probability}$.
- Median and P10 terminal real wealth.

No letter-grade scorecard is used. If the user wants a qualitative label, base it only on success probability, with thresholds the user sets (or a disclosed convention such as "≥ 90% success = robust"), and state that the threshold is a judgment call, not a statistical standard.

### 3.6 Jurisdiction-Specific Pension & Tax Integration
- Statutory pension and tax models are kept out of this general spec.
- Canada (CPP/CPP enhancement, OAS and recovery tax, GIS, RRIF minimums, federal and provincial tax, pension splitting, US withholding and estate exposure): see [`CANADA.md`](CANADA.md).
- Statutory inputs for the run's base tax year are stored in `data/input/params/<tax_year>.yaml` with source URLs (AGENTS.md §8).

### 3.7 Decumulation Ordering (default heuristic, user may override)
1. Subtract guaranteed non-portfolio inflows first: pensions and net rent, if the property is kept.
2. **Tax-deferred meltdown**: draw from tax-deferred accounts in low-income years to fill lower brackets and reduce later mandatory minimums and benefit clawbacks.
3. Recontribute any surplus from those withdrawals into available tax-free room.
4. Use taxable accounts for lump sums and shortfalls, with capital gains treatment.
5. Keep tax-free accounts as the late-life and estate backstop.

The agent should test this ordering against at least one alternative (e.g. proportional withdrawals) and report the after-tax difference.

### 3.8 Reconciliation & Quality Control
- Starting balances reconcile to `normalized_holdings.csv` (converted to the reporting currency).
- Check that every year in each path balances: start + return + inflows − spending − tax = end.
- Report any statutory parameter that was assumed rather than sourced.

### 3.9 Standard Operating Procedure (SOP)
1. Collect missing inputs from Section 2. Ask the user; do not guess spending or targets.
2. Write `data/tmp/retirement_sim.py`: generate returns via `src/core/monte_carlo.py`, then run the annual cash-flow, tax, and withdrawal loop.
3. Run it with `uv run`, verify the reconciliation checks, and write the CSVs and the report to `data/output/`, plus `run_manifest.json` (AGENTS.md §8).
4. Only if the user asked for a dashboard, follow the `html-dashboard` skill.

---

## 4. Output Template

### 4.1 Report Deliverable (`data/output/retirement_planning_report.md`)

```markdown
# Retirement & Decumulation Plan (<YYYY-MM-DD>)

**As-of Date**: <As_Of_Date>  
**Reporting Currency**: <CCY> (FX: <FX_Map_Summary>)  
**Return Basis**: <Real|Nominal> (inflation assumption: <Inflation>%)  
**CMA Source**: <Publisher / Edition or Calibration Window>  
**Paths / Seed**: <N> / <Seed>  
**Deliverables**: [`scenario_comparison_matrix.csv`](scenario_comparison_matrix.csv), [`yearly_decumulation_schedule.csv`](yearly_decumulation_schedule.csv)

## 1. Executive Summary
- Current investable assets, net worth, and baseline spending
- Baseline: median retirement age and success probability at age <Planning_Age>
- Main trade-off findings (target vs. spending vs. allocation vs. real estate)

## 2. Current Position
| Bucket | Value (<CCY>) | % |
| :--- | ---: | ---: |
| Tax-Deferred / Tax-Free / Taxable / Real Estate Equity / Liabilities | | |

## 3. Assumptions
| Parameter | Conservative | Baseline | Optimistic | Source |
| :--- | ---: | ---: | ---: | :--- |
| Expected return per allocation | | | | |
| Volatility | | | | |
| Inflation | | | | |

## 4. Scenario Comparison
| Scenario | Target | Spending | Allocation | Real Estate | P50 Retire Age | Success % | P10 Terminal Wealth |
| :--- | ---: | ---: | :--- | :--- | ---: | ---: | ---: |

## 5. Accumulation & Longevity Percentiles
| Age | P10 | P50 | P90 |
| :--- | ---: | ---: | ---: |

## 6. Government Pension Claim Timing
| Benefit | Claim Age Options | Annual Amount | Break-even Age | Recommendation |
| :--- | :--- | ---: | ---: | :--- |

## 7. Decumulation Schedule (Baseline, Median Path)
| Year | Age | Tax-Deferred Draw | Taxable Draw | Tax-Free Draw | Pensions | Tax | Net Spending |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |

## 8. Recommendations & Observations

## 9. Assumptions & Disclaimers
- All modeled assumptions, statutory parameters with tax year and source
- Standard financial advice disclaimer
```

### 4.2 Data Deliverables
- `scenario_comparison_matrix.csv`: `scenario,target,spending,allocation,real_estate_strategy,p10_retire_age,p50_retire_age,p90_retire_age,success_probability_pct,p10_terminal_wealth,p50_terminal_wealth,currency,return_basis`
- `yearly_decumulation_schedule.csv`: `scenario,year,age,start_balance_<bucket>,withdrawal_<bucket>,pension_income,rental_income,tax_paid,net_spending,end_balance_total,currency,return_basis`
