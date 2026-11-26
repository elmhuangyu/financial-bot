# Canadian Retirement, Pension & Tax Jurisdiction Rules

This document gives the data-retrieval protocol, statutory formulas, projection rules, and tax mechanics for Canadian tax residents (with Ontario as the worked province) during accumulation and decumulation.

> **Zero Hardcoding Policy**: Statutory numbers (brackets, credits, CPP/OAS maximums, clawback thresholds, account limits) change every year. **Never** hardcode them in `src/core/`. For each run, fetch the active tax year's values from the official sources in Section 1 (or take user overrides), store them in `data/input/params/<tax_year>.yaml` with source URLs, and apply the projection rules below in `data/tmp/` scripts.
>
> **About example values in this file**: any number shown here is labeled with its tax year and source and marked **"verify"**. It only helps sanity-check fetched data. Never use it as a run input without confirming it against the current official publication.

---

## 1. Statutory Data Lookup Guide

### 1.1 Parameters to Retrieve for Base Year $T_0$
1. **CPP**: YMPE, YAMPE, Year's Basic Exemption, maximum retirement pension at 65, contribution rates (base, first and second additional).
2. **OAS / GIS**: maximum OAS (ages 65–74 and 75+), OAS recovery-tax threshold (net income, line 23600), GIS maximums and income test.
3. **Federal & Ontario income tax**: brackets and rates, basic personal amounts (the federal BPA phases down at high income), age amount and its income threshold, pension income amount, dividend gross-up and dividend tax credit (DTC) rates, Ontario surtax thresholds, Ontario Health Premium schedule.
4. **Registered accounts**: TFSA annual limit, RRSP dollar limit (18% of prior-year earned income up to the cap), FHSA annual and lifetime limits, RESP/CESG grant rules, RRIF minimum withdrawal factors.
5. **Capital gains inclusion rate** in force for the year.

### 1.2 Official Sources (preferred over news articles)
- CRA "Tax rates and income brackets for individuals" and the "Indexation adjustment for personal income tax and benefit amounts" page.
- CRA "CPP contribution rates, maximums and exemptions"; Canada.ca "CPP retirement pension: how much you could receive".
- Canada.ca "Old Age Security payment amounts" and "OAS pension recovery tax".
- Ontario Ministry of Finance personal income tax pages (rates, surtax, Ontario Health Premium).
- CRA RRIF minimum factors (Income Tax Regulations s. 7308).

### 1.3 Search Hygiene
- Search with generic queries only, e.g. `"CRA indexation adjustment <YEAR>"`, `"Ontario surtax thresholds <YEAR>"`, `"OAS recovery tax threshold <YEAR>"`. **Never include the user's income, balances, or account details in a search query** (AGENTS.md §9).
- If an official figure can't be found, write down the assumed value and its source in the report's Assumptions section. Do not present an assumed value as fact.

---

## 2. Government Pensions

### 2.1 CPP Retirement Pension
CPP benefits depend on **contributory earnings relative to the YMPE/YAMPE**, not just years contributed. Prefer the user's *Statement of Contributions* (My Service Canada Account), which has the actual earnings record. Otherwise estimate as follows.

- **Base CPP**: $\text{Base}_{65} \approx 25\% \times \overline{\text{AMPE}}$, where each year's earnings ratio $\min(E_y, \text{YMPE}_y)/\text{YMPE}_y$ is averaged over the contributory period (age 18 to start of pension) and scaled by the average YMPE of the final 5 years.
  - **General drop-out**: drop the lowest 17% of contributory months (about 8 years of a 47-year period).
  - **Child-rearing drop-out**: months with low or no earnings while caring for a child under 7 may be excluded.
  - Months after 65 with low earnings may also be dropped.
  - Equivalently: $\text{Base}_{65} \approx \text{Base Max}_{T_0} \times \overline{\text{ratio}}_{\text{after drop-outs}}$.
- **CPP enhancement (since 2019)**:
  - The first additional tier raises the replacement rate on earnings up to the YMPE from 25% toward 33.33%.
  - The second additional tier (since 2024) adds 33.33% replacement on earnings between the YMPE and the YAMPE.
  - Enhancement accrues **per year of enhanced contributions** and matures after about 40 years. It is computed over a fixed 40-year divisor with **no drop-out**, so estimate it from the user's actual earnings ratios for each year from 2019 onward, not from a flat year count.
- **Claim-age adjustment** (statutory, stable since 2016; verify):
  - Early (60–64): −0.6% per month before 65, so −36% at 60. $F = 1 - 0.006 \times \text{months early}$.
  - Late (65–70): +0.7% per month after 65, so +42% at 70. $F = 1 + 0.007 \times \text{months late}$.
- **CPP pension sharing**: spouses or common-law partners who are both receiving CPP can share (assign) the portion of their retirement pensions earned during cohabitation. This can equalize taxable income. Model it as an option.
- **Survivor benefit**: model when the user requests estate or survivor analysis.

### 2.2 Old Age Security (OAS)
- **Residency proration**: full OAS needs 40 years of Canadian residence after age 18; the minimum is 10 years. $\text{OAS}_{65} = \text{Max}_{T_0} \times \min(1, N/40)$.
- **Deferral**: +0.6% per month after 65, up to +36% at 70.
- **Age 75+**: the maximum is 10% higher (fetch the 75+ maximum directly rather than multiplying).
- **Recovery tax (clawback)**: $\text{Clawback}_t = \min\left(\text{OAS}_t,\; 0.15 \times \max(0, \text{NetIncome}_t - \text{Threshold}_t)\right)$.
  - Net income here **includes the grossed-up amount of dividends** and **taxable capital gains**, which affects asset-location and withdrawal choices (Section 4.3).

### 2.3 Guaranteed Income Supplement (GIS)
Income-tested, non-taxable. It is reduced by roughly 50% of non-OAS income (higher reduction rates apply in some bands; fetch the current schedule). This matters for low-income or early-RRSP-meltdown scenarios.

---

## 3. Projection & Indexation Rules

### 3.1 Cumulative Inflation Index
$$I_t = \prod_{k=T_0+1}^{t} (1 + i_k)$$

### 3.2 Escalation Rules
1. **Brackets, BPA, credit amounts, OAS threshold, Ontario surtax thresholds**: scale by $I_t$ (the federal and Ontario indexation factors can differ slightly; use each one's own factor for $T_0$).
2. **CPP & OAS benefits**: CPI-indexed. In real-terms models they stay constant apart from age adjustments; in nominal models they grow by $I_t$.
3. **YMPE**: indexed to average wage growth, not CPI. Model it as CPI plus a real-wage-growth assumption if projecting future contributions.
4. **TFSA limit**: $\text{round}\left(\frac{\text{Base}\times I_t}{500}\right)\times 500$, with \$5,000 (2009) as the indexed base under the Income Tax Act. Verify the legislated base and rounding.
5. **Non-indexed items** (in real-terms models these shrink by $1/I_t$): the \$2,000 pension income amount, Ontario Health Premium bands, the FHSA limits, and RESP/CESG amounts.

---

## 4. Income Tax Engine & Decumulation Mechanics

### 4.1 Combined Federal + Ontario Tax on Taxable Income $Y_t$
1. Federal tax: progressive brackets minus non-refundable credits (BPA, age amount, pension income amount, CPP/EI, DTC) valued at the **lowest federal rate**.
2. Ontario basic tax: Ontario brackets minus Ontario credits (at the lowest Ontario rate) and the Ontario DTC.
3. **Ontario surtax**: two tiers, each a percentage of Ontario basic tax above a threshold. Example, 2026 per KPMG/EY tables (verify): 20% of Ontario tax above \$5,818, plus 36% of Ontario tax above \$7,446.
4. **Ontario Health Premium**: a stepped amount of up to \$900 a year, based on taxable income. The bands are not indexed.
5. Example, lowest combined bracket rate (verify): **2026 is 14% federal + 5.05% Ontario = 19.05%**. For 2025, the federal lowest rate was 14.5% blended, because the cut from 15% to 14% took effect July 1, 2025. Always compute marginal rates from the fetched tables rather than quoting fixed tiers.

### 4.2 Investment Income Treatment
- **Capital gains**: the inclusion rate is **50%**. The proposed increase to two-thirds was cancelled in 2025 (verify it still applies). Principal residence exemption for the home.
- **Eligible Canadian dividends**: grossed up (example, 2025–2026: 38%; verify), then the federal DTC is applied (example: 15.0198% of the grossed-up amount; verify) along with the Ontario DTC (example: 10%; verify).
  - Non-eligible dividends have their own gross-up and DTC rates.
  - **The gross-up raises line 23600 net income**, which increases the OAS clawback and reduces the age amount even though actual tax on the dividends may be low.
- **Foreign income**: fully taxable. A foreign tax credit (FTC) is available for foreign tax withheld in **taxable** accounts.

### 4.3 US Withholding Tax (WHT) by Account Type
Model the drag on US-source dividends explicitly. Rates are under the Canada–US treaty; verify them.

| Holding structure | RRSP / RRIF | TFSA / RESP / FHSA | Taxable |
| :--- | :--- | :--- | :--- |
| US-listed stock/ETF (held directly) | 0% (treaty exemption for retirement trusts) | 15%, unrecoverable | 15%, recoverable via FTC |
| Canadian-listed ETF holding US stocks directly | 15% level-1 WHT inside the fund, unrecoverable | 15%, unrecoverable | 15%, generally recoverable (passed through on T3) |
| Canadian-listed ETF wrapping a US-listed ETF | 15% level-1, unrecoverable | 15%, unrecoverable | 15%, generally recoverable |

The FHSA's status under the treaty is not settled. Treat US WHT in an FHSA as unrecoverable unless CRA or IRS guidance says otherwise. International (non-US) funds can carry an additional level of foreign WHT inside the fund.

### 4.4 US Estate Tax Exposure (US-Situs Assets)
- Canadian residents (non-US persons) holding **US-situs assets** (US-listed stocks and ETFs, US real estate) may owe US estate tax at death, even if the assets are held in an RRSP or TFSA.
  - Under the treaty, a prorated unified credit generally eliminates the tax unless the worldwide estate exceeds the US exemption. Example: US\$15M for 2026 under current US law; verify.
  - A US filing may be required when US-situs assets exceed US\$60,000 (verify).
- Canadian-listed ETFs holding US stocks are **not** US-situs. Flag the exposure in the report when US-situs holdings are significant.

### 4.5 Credits & Splitting Relevant to Retirees
- **Pension income amount**: a federal credit on up to \$2,000 of eligible pension income (Ontario has its own amount). RRIF income qualifies from age 65.
- **Age amount** (65+): reduced by 15% of net income above an indexed threshold.
- **Pension income splitting (T1032)**: up to 50% of eligible pension income can be allocated to a spouse. RRIF and annuity income qualify from age 65; registered pension plan (RPP) income qualifies at any age. Splitting also shifts income for the OAS clawback and the age amount.
- **Investment-loan interest**: deductible as a carrying charge (line 22100) when the loan is used to earn investment income.

### 4.6 RRIF Rules
- An RRSP must be converted to a RRIF (or annuity) by the end of the year the holder turns 71. The first minimum withdrawal is due the following year.
- **Minimum factor**:
  - Before 71: $1/(90 - \text{Age})$.
  - From 71: the prescribed schedule. Example factors (Reg. 7308; verify): 71: 5.28%, 72: 5.40%, 73: 5.53%, 74: 5.67%, 75: 5.82%, 80: 6.82%, 85: 8.51%, 90: 11.92%, 95+: 20.00%. Fetch the full table rather than interpolating.
- **Younger-spouse election**: the minimum can be based on the younger spouse's age, which lowers forced withdrawals. Model it as an option.

### 4.7 Death & Estate
- **Deemed disposition**: capital property is deemed sold at fair market value on death, and the gains are taxed on the final return.
- **RRSP/RRIF**: the full fair market value is income on the final return, **unless** it rolls over tax-deferred to a surviving spouse or partner (or a financially dependent child or grandchild).
- A spousal rollover also defers capital gains on non-registered property.
- **TFSA**: name the spouse as successor holder to preserve the shelter.
- Report the after-tax estate value under both the rollover and no-rollover assumptions when estate analysis is in scope.

### 4.8 Other Registered Accounts
- **TFSA**: room is the indexed annual limit plus unused room, plus withdrawals added back the following year.
- **FHSA**: deductible contributions; tax-free qualifying home withdrawals. Example limits (verify): \$8,000 a year, \$40,000 lifetime, up to \$8,000 of carry-forward. Participation is limited to 15 years. Unused balances can transfer to an RRSP without using RRSP room.
- **RESP**: the CESG grant matches 20% of contributions. Example (verify): 20% on the first \$2,500 per beneficiary per year, \$7,200 lifetime grant, \$50,000 lifetime contribution limit, limited catch-up. Withdrawals of grants and growth (EAPs) are taxed to the student.

### 4.9 Strategic Optimization Protocols
1. **RRSP/RRIF meltdown**: draw from the RRSP/RRIF in low-income years (before CPP/OAS start, or before 71) to fill the lowest combined brackets computed from the fetched tables. This reduces forced RRIF minimums, the OAS clawback, and the tax on the RRSP/RRIF at death.
2. **TFSA refill**: move after-tax surplus from the meltdown into TFSA room.
3. **Pension splitting & CPP sharing**: equalize spouses' taxable income after 65.
4. **Asset location**: account for US WHT by account type (4.3), dividend gross-up effects on clawback (4.2), and US-situs estate exposure (4.4).
5. **Benefit timing**: compare CPP and OAS claim ages by break-even age and by success probability in the Monte Carlo framework.
