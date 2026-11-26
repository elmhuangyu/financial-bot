# Portfolio Monte Carlo Simulation Report Specification

This specification defines the objective and scope, user-provided inputs, mathematical modeling methodologies, standard operating procedure (SOP), and deliverable output templates for generating the Monte Carlo Simulation Report within `financial-bot`.

---

## 1. Objective & Scope

- **Business Purpose**: Provide stochastic forward-looking projections for multi-asset portfolios using empirical real-market return and covariance distributions calibrated from historical market data.
- **Target Audience & Use Case**: Long-term asset allocation assessment, multi-horizon stress testing, sequence-of-returns risk, interim peak-to-trough drawdown evaluation, and probabilistic loss assessment for portfolios containing equities, index funds, and digital assets.
- **Target Deliverables**:
  - Markdown Report: `data/output/monte_carlo_report.md`
  - Structured Data Deliverables:
    - `data/output/monte_carlo_summary.csv`
    - `data/output/monte_carlo_horizon_risks.csv`
    - `data/output/monte_carlo_percentile_trajectories.csv`
    - `data/output/monte_carlo_asset_stats.csv`
    - `data/output/monte_carlo_asset_correlations.csv`
  - Interactive dashboard: **only when the user explicitly requests one** (AGENTS.md §7.3; see the `html-dashboard` skill). Never produced by default.

---

## 2. Required Input

Defines what the **user** must provide to the system prior to simulation execution.

### 2.1 Source Statement / Portfolio Description (in `data/input/`)
- **Portfolio Configuration File**: Text or CSV format (e.g. `data/input/portfolio.txt` or `data/output/normalized_holdings.csv`).
- **Required Fields**:
  - Total portfolio baseline capital and its currency (e.g. `<V0> <CCY>`).
  - Target asset allocation weights (e.g. `<w1>% <TICKER_1>, <w2>% <TICKER_2>, ...`).

### 2.2 User Parameters & Assumptions
- **Return Basis (mandatory)**: declare whether $\mu_i$ are **nominal** or **real**. Real-terms modeling is recommended (convert with $r_{\text{real}} = \frac{1+r_{\text{nom}}}{1+\pi}-1$ using the user's inflation assumption); state the basis in the report header.
- **Reporting Currency**: currency of $V_0$ and all outputs (default: the household's spending currency); non-reporting-currency assets are converted via the per-currency FX map, and currency risk is noted.
- **Calibration Window(s)**: start/end date per asset. **Prefer the longest available history spanning multiple market cycles**; a short window (e.g. a single bull market) materially biases $\mu$ upward. If a short window is unavoidable (young asset), record why.
- **Return Adjustments / Haircuts** (optional, per asset): explicit user-provided or documented adjustment $h_i$ (default **0**). Typical justification: shrinking short-window or high-momentum sample means toward a long-run CMA. The report must state each $h_i$ and its rationale. Alternatively supply forward-looking CMAs directly and skip historical $\mu$.
- **Cash Flows (optional)**: periodic contributions or withdrawals (amount, frequency, start/end, real or nominal) when the run feeds retirement planning.
- **Simulation Parameters**:
  - Number of simulation paths $N$: **≥ 10,000** when reporting tail metrics (P5, CVaR, Min); fewer only for quick previews.
  - Random seed (recorded in `run_manifest.json`).
  - Time horizon $T$ in years.
  - Rebalancing frequency (e.g. annual).
  - Step frequency (daily $1/252$, monthly $1/12$, or annual $1$; see 3.2 on fat-tail frequency).

---

## 3. Process

Defines the complete end-to-end technical, mathematical, and simulation workflow executed by the system.

### 3.1 Data Ingestion & Hybrid Asset Parameter Calibration
1. Parse portfolio configuration and normalize ticker representations (e.g., `GOOG`, `SP500 -> SPY`, `NASDAQ100 -> QQQ`, `BTC -> BTC-USD`).
2. **Hybrid Historical Ingestion Strategy**:
   - **Broad-Market Anchors (SP500, Nasdaq 100)**: Query longest available historical return series (`period='max'`, ~30+ years) to incorporate full macroeconomic cycles (including the 2000 Dot-com crash, 2008 GFC, and 2020 COVID shock).
   - **Short-History Assets (e.g. single stocks, digital assets)**: Use the full available history; if the user-chosen window is short, apply the documented per-asset adjustment $h_i$ from 2.2 (default 0) rather than a fixed haircut.
   - **Cross-Asset Correlation Matrix ($\mathbf{R}$)**: Calibrate on the longest **overlapping** window; consider monthly returns to reduce asynchronous-trading noise (e.g. 24/7 crypto vs. exchange hours). Record the window in the report.
3. Compute daily discrete return series:
   $$R_{i, t} = \frac{P_{i, t} - P_{i, t-1}}{P_{i, t-1}}$$
4. Calculate individual asset statistical parameters:
   - **Annualized Expected Return ($\mu_i$)**:
     $$\mu_i = 252 \times \mathbb{E}[R_{i, t}] - h_i$$
   - **Annualized Volatility ($\sigma_i$)**:
     $$\sigma_i = \sqrt{252} \times \operatorname{Std}(R_{i, t})$$
   - **Annualized Covariance Matrix ($\boldsymbol{\Sigma}$)**:
     $$\boldsymbol{\Sigma}_{ij} = \sigma_i \sigma_j R_{ij}$$
   - **Empirical Correlation Matrix ($\mathbf{R}$)**:
     $$R_{ij} = \frac{\operatorname{Cov}(\mathbf{R}_{i, t}, \mathbf{R}_{j, t})}{\operatorname{Std}(\mathbf{R}_{i, t})\operatorname{Std}(\mathbf{R}_{j, t})}$$
   - **Portfolio Aggregate Expected Return and Volatility**:
     $$\mu_{\text{port}} = \mathbf{w}^T \boldsymbol{\mu}, \quad \sigma_{\text{port}} = \sqrt{\mathbf{w}^T \boldsymbol{\Sigma} \mathbf{w}}$$

### 3.2 Stochastic Modeling Formulations

The engine supports multiple rigorous stochastic processes to capture both baseline market growth and extreme fat-tail downside scenarios:

1. **Multivariate Correlated Geometric Brownian Motion (GBM - Baseline)**:
   - Perform Cholesky factorization on the empirical correlation matrix $\mathbf{R}$: $\mathbf{R} = \mathbf{L} \mathbf{L}^T$.
   - For each step $\Delta t$, generate uncorrelated standard normal shocks $\mathbf{Z}_{\text{uncorr}} \sim \mathcal{N}(\mathbf{0}, \mathbf{I})$ and induce correlation $\mathbf{Z}_{\text{corr}} = \mathbf{L} \mathbf{Z}_{\text{uncorr}}$.
   - Exact SDE solution under Ito's Lemma:
     $$S_{i, t+\Delta t} = S_{i, t} \exp\left( \left(\mu_i - \frac{1}{2}\sigma_i^2\right)\Delta t + \sigma_i \sqrt{\Delta t} Z_{\text{corr}, i} \right)$$

2. **Multivariate Student's $t$ Copula (Fat-Tail Stress Testing)**:
   - Addresses leptokurtosis (fat tails) and joint crash dependence without parameter overfitting.
   - For degrees of freedom $\nu \in [4, 6]$ (default $\nu = 5.0$), draw a chi-square random variable $W \sim \chi^2(\nu)$ and scale the correlated shock:
     $$\mathbf{X}_{\text{corr}} = \sqrt{\frac{\nu - 2}{W}} \mathbf{L} \mathbf{Z}_{\text{uncorr}}$$
   - Scaling by $\sqrt{\frac{\nu - 2}{W}}$ ensures $\operatorname{Var}(\mathbf{X}_{\text{corr}}) = 1.0$, injecting pure excess kurtosis and joint tail risk without artificially inflating the underlying calibrated volatility $\sigma_i$.
   - **Aggregation caveat**: i.i.d. fat-tailed *daily* shocks sum to a near-normal *annual* distribution (central limit theorem), so a daily-step $t$ model understates annual tail risk. Draw $t$ shocks at **monthly or annual** frequency for tail analysis, or rely on the regime-switching model (below) to carry the tail via volatility clustering. State which approach was used.

3. **Two-State Markov Regime-Switching Model (Macro Economic Cycles)**:
   - State 0 (Calm / Expansion, ~85% probability): Standard volatility $\sigma_i$ and baseline drift $\mu_i$.
   - State 1 (Crisis / Liquidity Shock, ~15% probability): Volatility scaled by factor (e.g. $2.0 \times \sigma_i$) and drift reduced (e.g. $\mu_i - 15\%$).
   - Transition probabilities are specified as **annual** probabilities (user inputs, with defaults documented by the engine) and converted to the simulation step internally (e.g. $p_{\text{step}} = 1 - (1 - p_{\text{annual,switch}})^{\Delta t}$ for the probability of switching). Expected regime duration is $1/(1 - p_{ii})$ years. Report the annual probabilities, crisis vol multiplier and drift shift used.

4. **Periodic Rebalancing**:
   - Restore target allocation weights $\mathbf{w}$ at designated step intervals (e.g. annual rebalancing at $\text{step} \pmod{252} = 0$).

### 3.3 Risk, Loss Probabilities & Downside Analytics
1. **Multi-Horizon Loss Probability Matrix**:
   For investment horizons $h \in \{1, 2, 3, 5, 7, 10, 15, 20, 25, 30\}$ years:
   $$\mathbb{P}(\text{Loss}_h) = \frac{1}{N} \sum_{k=1}^N \mathbb{I}\left( V_k(h) < V_0 \right)$$
2. **Conditional Value at Risk (CVaR / Expected Shortfall at 95% Confidence)**:
   Quantifies the average loss severity conditional on the outcome falling into the worst 5% tail:
   $$\text{CVaR}_{95\%}(t) = \mathbb{E}\left[ V(t) \;\Big|\; V(t) \le P_5(t) \right]$$
   **Practical Applications in Wealth Management**:
   - **Emergency Buffer Sizing**: Establish liquid cash/short-term bond buffers sized to $V_0 - \text{CVaR}_{95\%}(1Y)$ to avoid forced liquidation during market bottoms.
   - **Sleep-at-Night Risk Tolerance**: Test whether the investor can emotionally and financially withstand the average bottom-5% portfolio drawdown without panic-selling.
   - **Rebalancing Trigger**: Use the CVaR boundary as a signal for aggressive mean-reversion rebalancing into undervalued risky assets.
   - **Retirement Safe Withdrawal Stress-Testing**: Ensure safe withdrawal schedules do not cause premature portfolio ruin under sequence-of-returns shocks reaching CVaR depths.
3. **Worst-Case & Extreme Downside Tail Tracking**:
   - At each milestone year and at terminal horizon $T$, record both the **5th percentile downside tail ($P_5$)** and the **simulated minimum path ($\text{Min}$)**:
     $$\text{Min}(t) = \min_{1 \le k \le N} V_k(t), \quad P_5(t) = \text{Percentile}(V(t), 5)$$
4. **Maximum Drawdown (MDD) Tracking**:
   For each trajectory $k$, track running peak $M_k(t) = \max_{0 \le \tau \le t} V_k(\tau)$ and peak-to-trough drop:
   $$\text{MDD}_k = \max_{0 \le t \le T} \left( \frac{M_k(t) - V_k(t)}{M_k(t)} \right)$$
5. **Compound Annual Growth Rate (CAGR) Percentiles**:
   For any milestone year $t \ge 1$ and across all tracked percentiles $p \in \{\text{Min}, P_5, P_{10}, P_{25}, P_{50}, P_{75}, P_{90}, P_{95}, \text{Mean}, \text{Max}\}$:
   $$\text{CAGR}_p(t) = \left(\frac{V_p(t)}{V_0}\right)^{1/t} - 1$$
   For $t = 0$, $\text{CAGR} = 0.0\%$.

### 3.4 Standard Operating Procedure (SOP)
1. **Model Execution**: Run `src.core.monte_carlo.MonteCarloEngine` (seeded NumPy `Generator`) across both Baseline (GBM) and Fat-Tail Stress Testing (Student's $t$, $\nu=5$). If cash flows are required and not supported by the engine, generate return paths with the engine and apply cash flows in the ad-hoc script.
2. **Output CSV Generation**: Export summary statistics, horizon risk matrices (with CVaR 95%), and trajectory tables (including wealth values and corresponding annualized compound growth rates: `min_usd`, `min_cagr_pct`, `p5_usd`, `p5_cagr_pct`, `p10_usd`, `p10_cagr_pct`, `p25_usd`, `p25_cagr_pct`, `p50_median_usd`, `p50_cagr_pct`, `p75_usd`, `p75_cagr_pct`, `p90_usd`, `p90_cagr_pct`, `p95_usd`, `p95_cagr_pct`, `mean_usd`, `mean_cagr_pct`, `max_usd`, `max_cagr_pct`) to `data/output/`.
3. **Markdown Report Generation**: Render `data/output/monte_carlo_report.md` following Section 4 (including Baseline vs Fat-Tail Stress Test scenario comparison), and write `data/output/run_manifest.json` (AGENTS.md §8).
4. **Interactive Dashboard Manifest (only if the user explicitly requested an HTML dashboard; see the `html-dashboard` skill)**:
   - **Zero Hardcoding Rule**: All KPI values, badges, and card subtexts MUST be dynamically derived from the generated output CSVs.
   - **Correct CSV Source Binding**:
     - `table-milestones`: MUST bind `sourceCsv` to `"monte_carlo_percentile_trajectories.csv"` (contains milestone percentiles and annualized CAGR metrics).
     - `table-horizon-risks`: MUST bind `sourceCsv` to `"monte_carlo_horizon_risks.csv"` matching exact column keys (`horizon_years`, `prob_of_principal_loss_pct`, `p5_worst_case_value_usd`, `cvar_95_worst_case_value_usd`, `p5_cumulative_return_pct`, `cvar_95_cumulative_return_pct`, `median_portfolio_value_usd`, `median_cagr_pct`).
   - **Full-Width Table Layout (`colSpan: 2`)**:
     - In `"grid-2"` tabs, wide tables MUST specify `"colSpan": 2` to occupy full container width and eliminate horizontal scrolling.

---

## 4. Output Template

Defines the publication-grade deliverables generated in `data/output/`.

### 4.1 Report Deliverable (`data/output/monte_carlo_report.md`)

```markdown
# Portfolio Monte Carlo Simulation Report (<N> Paths, <T>-Year Horizon)

**Portfolio Baseline**: <Initial_Value> <CCY>  
**Return Basis**: <Real|Nominal> (inflation assumption: <Inflation>%)  
**Historical Calibration Window(s)**: <Start_Date> to <End_Date> (per-asset windows and adjustments in Section 5)  
**Paths / Seed / Step**: <N> / <Seed> / <Step_Frequency>  
**Simulation Scale**: <N> Iterations $\times$ <T> Years with Correlated GBM (Cholesky), Student's t ($\nu=5$) Stress Testing & Annual Rebalancing  
**Deliverable CSVs**:
- [`monte_carlo_summary.csv`](monte_carlo_summary.csv)
- [`monte_carlo_horizon_risks.csv`](monte_carlo_horizon_risks.csv)
- [`monte_carlo_percentile_trajectories.csv`](monte_carlo_percentile_trajectories.csv)
- [`monte_carlo_asset_stats.csv`](monte_carlo_asset_stats.csv)
- [`monte_carlo_asset_correlations.csv`](monte_carlo_asset_correlations.csv)

---

## 1. Executive Summary
- **Initial Portfolio Value**: <Initial_Value> <CCY>
- **Expected Annual Return & Volatility**: <Ann_Return>% / <Ann_Vol>%
- **Short-Term Downside Risk (1-Year Loss Probability)**: <1Y_Loss_Prob>% (5th percentile: $<1Y_P5_USD>, <1Y_P5_Return>%; $CVaR_{95\%}$: $<1Y_CVaR_USD>, <1Y_CVaR_Return>%)
- **Maximum Drawdown Exposure (Median / Worst Crash)**: <Median_MDD>% / <Worst_MDD>%
- **Terminal Outcomes (Median P50 / Conservative P10)**: $<Median_Final_USD> (<Median_CAGR>%) / $<P10_Final_USD> (<P10_CAGR>%)

---

## 2. Baseline (GBM) vs Fat-Tail Stress Testing (Student's t, $\nu=5$) Comparison
| Metric / Stress Scenario | Gaussian Baseline (GBM) | Student's t Fat-Tail ($\nu=5$) | Stress Impact / Delta |
| :--- | :---: | :---: | :---: |
<!-- Dynamically compare baseline vs fat-tail stress metrics -->

---

## 3. Multi-Horizon Loss Probability & Downside Analysis (with CVaR Expected Shortfall)
| Investment Horizon | Loss Probability (< $V_0) | 5th Percentile ($P_5$ VaR) | $CVaR_{95\%}$ (Expected Shortfall) | Downside Cum. Return | Median Value (USD) | Median CAGR |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
<!-- Dynamically render horizon matrix -->

---

## 4. Growth Milestones (Trajectory Percentiles & Annualized CAGRs)
| Milestone | Simulated Worst (Min) | Downside Tail (P5) | Conservative (P10) | Median (P50) | Optimistic (P90) | Mean |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
<!-- Dynamically render milestones including dollar values and annualized CAGR percentages -->

---

## 5. Asset Allocation & Empirical Covariance Matrix
### 5.1 Asset Parameters (<Calibration_Window>)
| Symbol | Asset Name | Target Weight | Starting Capital (USD) | Annualized Expected Return ($\mu_i$) | Annualized Volatility ($\sigma_i$) | Calibration Rationale |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
<!-- Dynamically iterate assets -->
| **<Symbol>** | <Asset_Name> | <Weight>% | $<Starting_USD> | **<Expected_Return>%** | **<Volatility>%** | <Rationale> |
| **Total** | **Portfolio Weighted** | **100.0%** | **$<Total_USD>** | **<Portfolio_Return>%** | **<Portfolio_Vol>%** | Composite Calibration |

### 5.2 Empirical Asset Correlation Matrix ($\mathbf{R}$)
| Asset | <Symbol_1> | <Symbol_2> | ... |
| :--- | :---: | :---: | :---: |
<!-- Dynamically render correlation matrix -->

```mermaid
pie title Initial Target Portfolio Allocation
    "<Asset_1>" : <Weight_1>
    "<Asset_2>" : <Weight_2>
```

---

## 6. Critical Risk & Fat-Tail Downside Takeaways
- Discussion on short-term loss probabilities vs long-term compounding.
- Comparison between Gaussian normal shocks vs Student's t heavy-tailed shocks.
- Importance of $CVaR_{95\%}$ (Expected Shortfall) for tail-risk budgeting.
- Rebalancing volatility harvesting benefits.

---

## 7. Model Assumptions & Disclaimers
- Correlated Multivariate Geometric Brownian Motion & Student's t copula formulation.
- Standard financial simulation disclaimer.
```

### 4.2 Data Deliverables & Schemas
> Column suffixes `_usd` are retained for compatibility with existing consumers; their values are in the run's **reporting currency**, which must be recorded in `monte_carlo_summary.csv` (metric `reporting_currency`) and `run_manifest.json`.

- **`data/output/monte_carlo_summary.csv`**: `metric,baseline_gbm,t_student_stress,difference`
- **`data/output/monte_carlo_horizon_risks.csv`**: `horizon_years,prob_of_principal_loss_pct,p5_worst_case_value_usd,cvar_95_worst_case_value_usd,p5_cumulative_return_pct,cvar_95_cumulative_return_pct,median_portfolio_value_usd,median_cagr_pct`
- **`data/output/monte_carlo_percentile_trajectories.csv`**: `year,p5_usd,p5_cagr_pct,p10_usd,p10_cagr_pct,p25_usd,p25_cagr_pct,p50_median_usd,p50_cagr_pct,p75_usd,p75_cagr_pct,p90_usd,p90_cagr_pct,p95_usd,p95_cagr_pct,mean_usd,mean_cagr_pct,min_usd,min_cagr_pct,max_usd,max_cagr_pct`
- **`data/output/monte_carlo_asset_stats.csv`**: `symbol,asset_name,target_weight_pct,starting_capital_usd,expected_return_pct,volatility_pct,haircut_applied_pct,calibration_rationale`
- **`data/output/monte_carlo_asset_correlations.csv`**: Empirical cross-asset correlation matrix ($R_{ij}$)
- **`data/output/ui_manifest.json`** (opt-in only, on explicit user request): A2UI interactive dashboard manifest (with dynamic KPIs, growth fan line chart, and `colSpan: 2` wide data tables)
