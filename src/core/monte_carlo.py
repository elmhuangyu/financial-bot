"""Monte Carlo Simulation Engine with correlated assets and drawdown analytics.

Return conventions
------------------
* ``custom_asset_returns`` are **annualized arithmetic expected simple returns**, i.e.
  ``E[S_1 / S_0] - 1`` over one year (e.g. 0.07 for 7%).
* ``returns_df`` holds **periodic simple returns** by default (``returns_type="simple"``). Pass
  ``returns_type="log"`` for log returns; they are converted to simple returns first.
* Internally each asset follows GBM with continuously compounded drift ``mu_c = ln(1 + r)`` so
  that ``E[S_t] = S_0 (1 + r)^t``. The ``-0.5 sigma^2`` Ito term is applied exactly once inside the
  step, so the median path grows at ``exp(mu_c - 0.5 sigma^2) - 1`` per year (no double drag).

Regime switching
----------------
Regime transition probabilities are **annual** (probability of being in the same regime one year
later). They are converted to a per-step chain via the matrix power ``P_step = P_annual ** dt``,
which for a two-state chain has the closed form ``P^t = Pi + lambda^t (I - Pi)`` with
``lambda = p_cc + p_xx - 1`` and stationary rows ``Pi``. This makes crisis occupancy invariant to
``steps_per_year``. It requires ``lambda > 0`` (a chain with a real fractional power).
"""

import logging
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


def nearest_positive_definite_correlation(matrix: np.ndarray, eps: float = 1e-10) -> np.ndarray:
  """Nearest (in eigenvalue-clipping sense) positive-definite correlation matrix.

  Symmetrizes, clips eigenvalues to ``eps`` and rescales back to a unit diagonal.
  """
  sym = (np.asarray(matrix, dtype=float) + np.asarray(matrix, dtype=float).T) / 2.0
  vals, vecs = np.linalg.eigh(sym)
  clipped = (vecs * np.maximum(vals, eps)) @ vecs.T
  d = np.sqrt(np.diag(clipped))
  fixed = clipped / np.outer(d, d)
  np.fill_diagonal(fixed, 1.0)
  return (fixed + fixed.T) / 2.0


def cholesky_with_pd_fallback(matrix: np.ndarray) -> tuple[np.ndarray, bool]:
  """Cholesky factor of a correlation matrix, repairing it if not positive definite.

  Returns (lower-triangular factor, adjusted flag).
  """
  try:
    return np.linalg.cholesky(matrix), False
  except np.linalg.LinAlgError:
    logger.warning("Correlation matrix is not positive definite; using nearest PD approximation")
  fixed = nearest_positive_definite_correlation(matrix)
  for eps in (1e-10, 1e-8, 1e-6):
    try:
      return np.linalg.cholesky(fixed), True
    except np.linalg.LinAlgError:
      fixed = nearest_positive_definite_correlation(fixed, eps=eps * 10)
  raise np.linalg.LinAlgError("Unable to repair correlation matrix to positive definite")


def annual_to_step_transition(
  p_calm_to_calm: float, p_crisis_to_crisis: float, dt: float
) -> tuple[float, float]:
  """Convert annual 2-state persistence probabilities to per-step probabilities (P ** dt)."""
  for name, p in (("p_calm_to_calm", p_calm_to_calm), ("p_crisis_to_crisis", p_crisis_to_crisis)):
    if not 0.0 <= p <= 1.0:
      raise ValueError(f"{name} must be in [0, 1], got {p}")
  lam = p_calm_to_calm + p_crisis_to_crisis - 1.0
  if lam <= 0.0:
    raise ValueError(
      "Annual regime probabilities must satisfy p_calm_to_calm + p_crisis_to_crisis > 1 "
      "for a per-step chain to exist"
    )
  if np.isclose(lam, 1.0):
    return 1.0, 1.0
  pi_crisis = (1.0 - p_calm_to_calm) / (2.0 - p_calm_to_calm - p_crisis_to_crisis)
  pi_calm = 1.0 - pi_crisis
  lam_step = lam**dt
  return pi_calm + (1.0 - pi_calm) * lam_step, pi_crisis + (1.0 - pi_crisis) * lam_step


@dataclass
class SimulationResult:
  initial_value: float
  num_simulations: int
  time_horizon_years: int
  steps_per_year: int
  asset_weights: dict[str, float]
  asset_returns: dict[str, float]
  asset_volatilities: dict[str, float]
  correlation_matrix: pd.DataFrame
  portfolio_expected_annual_return: float
  portfolio_expected_annual_volatility: float
  # Trajectories: shape (num_simulations, total_steps + 1)
  trajectories: np.ndarray
  # Final values summary
  final_values: np.ndarray
  # Max drawdown per simulation path: shape (num_simulations,)
  max_drawdowns: np.ndarray
  percentiles: dict[str, float] = field(default_factory=dict)
  summary_metrics: dict[str, float] = field(default_factory=dict)
  horizon_loss_probabilities: dict[str, float] = field(default_factory=dict)
  horizon_cvar_95: dict[str, float] = field(default_factory=dict)
  correlation_adjusted: bool = False


class MonteCarloEngine:
  """Multivariate GBM Monte Carlo simulator supporting fat-tail Student's t and regime switching."""

  def __init__(
    self,
    initial_value: float,
    asset_weights: dict[str, float],
    returns_df: pd.DataFrame | None = None,
    custom_asset_returns: dict[str, float] | None = None,
    custom_asset_volatilities: dict[str, float] | None = None,
    custom_correlation_matrix: pd.DataFrame | None = None,
    periods_per_year: int = 252,
    seed: int | None = 42,
    returns_type: Literal["simple", "log"] = "simple",
  ):
    """Initialize MonteCarloEngine.

    :param initial_value: Initial total portfolio value (e.g. in USD)
    :param asset_weights: Mapping of ticker/asset -> target weight (must sum to ~1.0)
    :param returns_df: Historical periodic returns DataFrame (see ``returns_type``)
    :param custom_asset_returns: Annualized arithmetic expected simple returns per asset
    :param custom_asset_volatilities: Annualized volatilities per asset
    :param custom_correlation_matrix: Optional explicit correlation matrix
    :param periods_per_year: Number of periods per year in ``returns_df`` (default 252)
    :param seed: Seed for ``np.random.default_rng`` (each simulate call restarts from it)
    :param returns_type: 'simple' (default) or 'log' periodic returns in ``returns_df``
    """
    self.initial_value = float(initial_value)
    self.asset_weights = asset_weights
    self.periods_per_year = periods_per_year
    self.seed = seed
    if returns_type not in ("simple", "log"):
      raise ValueError(f"returns_type must be 'simple' or 'log', got {returns_type!r}")

    # Validate assets
    self.assets = list(asset_weights.keys())
    self.weights_arr = np.array([asset_weights[a] for a in self.assets], dtype=float)
    if not np.isclose(np.sum(self.weights_arr), 1.0, atol=1e-3):
      raise ValueError(f"Asset weights must sum to 1.0, got {np.sum(self.weights_arr)}")

    if custom_asset_returns is not None and custom_asset_volatilities is not None:
      self.ann_returns_arr = np.array([custom_asset_returns[a] for a in self.assets], dtype=float)
      self.ann_vol_arr = np.array([custom_asset_volatilities[a] for a in self.assets], dtype=float)
      if custom_correlation_matrix is not None:
        self.corr_matrix = custom_correlation_matrix.loc[self.assets, self.assets]
      elif returns_df is not None:
        self.corr_matrix = returns_df[self.assets].dropna().corr()
      else:
        self.corr_matrix = pd.DataFrame(
          np.eye(len(self.assets)), index=self.assets, columns=self.assets
        )
      vol_outer = np.outer(self.ann_vol_arr, self.ann_vol_arr)
      self.ann_cov_matrix = vol_outer * self.corr_matrix.to_numpy(dtype=float)
    else:
      if returns_df is None:
        raise ValueError(
          "Either returns_df or (custom_asset_returns and custom_asset_volatilities) must be provided."
        )
      for a in self.assets:
        if a not in returns_df.columns:
          raise ValueError(f"Asset '{a}' not found in historical returns DataFrame.")
      clean = returns_df[self.assets].dropna()
      if returns_type == "log":
        clean = np.expm1(clean)
      self.clean_returns = clean
      self.mean_periodic_returns = clean.mean().values
      self.periodic_cov_matrix = clean.cov().values
      self.corr_matrix = clean.corr()

      # Compound the arithmetic mean simple return to an annual expected simple return.
      self.ann_returns_arr = (1.0 + self.mean_periodic_returns) ** self.periods_per_year - 1.0
      self.ann_cov_matrix = self.periodic_cov_matrix * self.periods_per_year
      self.ann_vol_arr = np.sqrt(np.diag(self.ann_cov_matrix))

    if np.any(self.ann_returns_arr <= -1.0):
      raise ValueError("Annual expected simple returns must be greater than -100%.")

    self.portfolio_ann_return = float(self.weights_arr @ self.ann_returns_arr)
    self.portfolio_ann_vol = float(
      np.sqrt(max(float(self.weights_arr @ self.ann_cov_matrix @ self.weights_arr), 0.0))
    )

  def simulate_portfolio_gbm(
    self,
    num_simulations: int = 1000,
    time_horizon_years: int = 30,
    steps_per_year: int = 252,
    rebalance_frequency_steps: int = 252,
    distribution: str = "gbm",
    degrees_of_freedom: float = 5.0,
    regime_p_calm_to_calm: float = 0.90,
    regime_p_crisis_to_crisis: float = 0.50,
    regime_crisis_vol_multiplier: float = 2.0,
    regime_crisis_return_shift: float = -0.15,
  ) -> SimulationResult:
    """Simulate correlated GBM paths with periodic rebalancing and optional fat tails / regimes.

    Paths are simulated vectorized across simulations (loop over time steps only).

    :param num_simulations: Number of simulation paths (e.g. 1000)
    :param time_horizon_years: Number of years to simulate (e.g. 30)
    :param steps_per_year: Steps per year (default 252)
    :param rebalance_frequency_steps: Steps between rebalancings (0 disables rebalancing)
    :param distribution: 'gbm' (Gaussian), 't_student' (fat-tail t) or 'regime_switching'
    :param degrees_of_freedom: Student's t degrees of freedom (variance-normalized shocks)
    :param regime_p_calm_to_calm: ANNUAL probability of remaining calm (default 0.90)
    :param regime_p_crisis_to_crisis: ANNUAL probability of remaining in crisis (default 0.50)
    :param regime_crisis_vol_multiplier: Volatility multiplier during crisis regime
    :param regime_crisis_return_shift: Shift added to the continuously compounded annual drift
      during the crisis regime (default -0.15)
    """
    if distribution not in ("gbm", "t_student", "regime_switching"):
      raise ValueError(f"Unknown distribution {distribution!r}")
    rng = np.random.default_rng(self.seed)

    total_steps = int(time_horizon_years * steps_per_year)
    dt = 1.0 / steps_per_year
    n_assets = len(self.assets)
    n = num_simulations

    mu_c = np.log1p(self.ann_returns_arr)
    sigma_base = self.ann_vol_arr

    L_corr, corr_adjusted = cholesky_with_pd_fallback(self.corr_matrix.to_numpy(dtype=float))

    regime = distribution == "regime_switching"
    if regime:
      p_stay_calm, p_stay_crisis = annual_to_step_transition(
        regime_p_calm_to_calm, regime_p_crisis_to_crisis, dt
      )
    nu = max(degrees_of_freedom, 2.01)

    trajectories = np.empty((n, total_steps + 1))
    trajectories[:, 0] = self.initial_value
    holdings = np.tile(self.initial_value * self.weights_arr, (n, 1))
    in_crisis = np.zeros(n, dtype=bool)
    crisis_steps = 0

    calm_drift = (mu_c - 0.5 * sigma_base**2) * dt
    calm_diff = sigma_base * np.sqrt(dt)
    crisis_sigma = sigma_base * regime_crisis_vol_multiplier
    crisis_drift = (mu_c + regime_crisis_return_shift - 0.5 * crisis_sigma**2) * dt
    crisis_diff = crisis_sigma * np.sqrt(dt)

    for step in range(1, total_steps + 1):
      z = rng.standard_normal((n, n_assets)) @ L_corr.T
      if distribution == "t_student":
        # Variance-normalized multivariate t: Var(shock) = 1 so calibrated vol is preserved.
        w = rng.chisquare(nu, size=n)
        z *= np.sqrt((nu - 2.0) / w)[:, None]

      if regime:
        u = rng.random(n)
        stay = np.where(in_crisis, p_stay_crisis, p_stay_calm)
        in_crisis = np.where(u < stay, in_crisis, ~in_crisis)
        crisis_steps += int(in_crisis.sum())
        c = in_crisis[:, None]
        log_growth = np.where(c, crisis_drift + crisis_diff * z, calm_drift + calm_diff * z)
      else:
        log_growth = calm_drift + calm_diff * z

      holdings *= np.exp(log_growth)

      if (
        rebalance_frequency_steps > 0
        and step % rebalance_frequency_steps == 0
        and step < total_steps
      ):
        holdings = holdings.sum(axis=1, keepdims=True) * self.weights_arr

      trajectories[:, step] = holdings.sum(axis=1)

    final_values = trajectories[:, -1]

    # Calculate Max Drawdown for each path: max((peak - val) / peak)
    running_max = np.maximum.accumulate(trajectories, axis=1)
    drawdowns = (running_max - trajectories) / running_max
    max_drawdowns = np.max(drawdowns, axis=1)

    # Calculate horizon-specific loss probabilities and CVaR_95
    check_years = [1, 2, 3, 5, 7, 10, 15, 20, 25, 30]
    horizon_loss_probabilities = {}
    horizon_cvar_95 = {}
    for y in check_years:
      if y <= time_horizon_years:
        step_idx = int(y * steps_per_year)
        val_at_y = trajectories[:, step_idx]
        loss_prob = float(np.mean(val_at_y < self.initial_value))
        horizon_loss_probabilities[f"year_{y}"] = loss_prob

        # CVaR at 95% (Expected Shortfall: average value of bottom 5% tail)
        p5_cutoff = np.percentile(val_at_y, 5)
        tail_vals = val_at_y[val_at_y <= p5_cutoff]
        cvar_val = float(np.mean(tail_vals)) if len(tail_vals) > 0 else float(p5_cutoff)
        horizon_cvar_95[f"year_{y}"] = cvar_val

    # Metrics
    percentiles = {
      "p5": float(np.percentile(final_values, 5)),
      "p10": float(np.percentile(final_values, 10)),
      "p25": float(np.percentile(final_values, 25)),
      "p50": float(np.percentile(final_values, 50)),
      "p75": float(np.percentile(final_values, 75)),
      "p90": float(np.percentile(final_values, 90)),
      "p95": float(np.percentile(final_values, 95)),
    }

    cagr_list = (final_values / self.initial_value) ** (1.0 / time_horizon_years) - 1.0

    # 30-Year Terminal CVaR_95
    terminal_p5 = percentiles["p5"]
    terminal_tail = final_values[final_values <= terminal_p5]
    cvar_95_final = float(np.mean(terminal_tail)) if len(terminal_tail) > 0 else float(terminal_p5)

    # Skewness and Kurtosis of terminal values
    final_std = float(np.std(final_values))
    final_mean = float(np.mean(final_values))
    skewness = (
      float(np.mean(((final_values - final_mean) / (final_std + 1e-9)) ** 3))
      if final_std > 0
      else 0.0
    )
    excess_kurtosis = (
      float(np.mean(((final_values - final_mean) / (final_std + 1e-9)) ** 4)) - 3.0
      if final_std > 0
      else 0.0
    )

    summary_metrics = {
      "mean_final_value": final_mean,
      "median_final_value": float(np.median(final_values)),
      "min_final_value": float(np.min(final_values)),
      "max_final_value": float(np.max(final_values)),
      "std_final_value": final_std,
      "cvar_95_final_value": cvar_95_final,
      "cvar_95_cagr": float(
        (cvar_95_final / self.initial_value) ** (1.0 / time_horizon_years) - 1.0
      ),
      "mean_cagr": float(np.mean(cagr_list)),
      "median_cagr": float(np.median(cagr_list)),
      "min_cagr": float(np.min(cagr_list)),
      "max_cagr": float(np.max(cagr_list)),
      "probability_of_loss": float(np.mean(final_values < self.initial_value)),
      "mean_max_drawdown": float(np.mean(max_drawdowns)),
      "median_max_drawdown": float(np.median(max_drawdowns)),
      "worst_max_drawdown": float(np.max(max_drawdowns)),
      "terminal_skewness": skewness,
      "terminal_excess_kurtosis": excess_kurtosis,
    }
    if regime:
      summary_metrics["crisis_time_fraction"] = crisis_steps / float(n * max(total_steps, 1))

    return SimulationResult(
      initial_value=self.initial_value,
      num_simulations=num_simulations,
      time_horizon_years=time_horizon_years,
      steps_per_year=steps_per_year,
      asset_weights=self.asset_weights,
      asset_returns={a: float(r) for a, r in zip(self.assets, self.ann_returns_arr, strict=False)},
      asset_volatilities={a: float(v) for a, v in zip(self.assets, self.ann_vol_arr, strict=False)},
      correlation_matrix=self.corr_matrix,
      portfolio_expected_annual_return=self.portfolio_ann_return,
      portfolio_expected_annual_volatility=self.portfolio_ann_vol,
      trajectories=trajectories,
      final_values=final_values,
      max_drawdowns=max_drawdowns,
      percentiles=percentiles,
      summary_metrics=summary_metrics,
      horizon_loss_probabilities=horizon_loss_probabilities,
      horizon_cvar_95=horizon_cvar_95,
      correlation_adjusted=corr_adjusted,
    )
