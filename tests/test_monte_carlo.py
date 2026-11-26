"""Unit tests for Monte Carlo simulation engine."""

import numpy as np
import pandas as pd
import pytest

from src.core.monte_carlo import (
  MonteCarloEngine,
  annual_to_step_transition,
  cholesky_with_pd_fallback,
  nearest_positive_definite_correlation,
)


def _single_asset_engine(mu=0.07, sigma=0.05, seed=123, corr=None, assets=("X",)):
  weights = {a: 1.0 / len(assets) for a in assets}
  return MonteCarloEngine(
    initial_value=1000.0,
    asset_weights=weights,
    custom_asset_returns={a: mu for a in assets},
    custom_asset_volatilities={a: sigma for a in assets},
    custom_correlation_matrix=corr,
    seed=seed,
  )


def test_seed_reproducibility():
  e1 = _single_asset_engine(seed=99)
  e2 = _single_asset_engine(seed=99)
  r1 = e1.simulate_portfolio_gbm(num_simulations=50, time_horizon_years=2, steps_per_year=12)
  r2 = e2.simulate_portfolio_gbm(num_simulations=50, time_horizon_years=2, steps_per_year=12)
  r3 = _single_asset_engine(seed=100).simulate_portfolio_gbm(
    num_simulations=50, time_horizon_years=2, steps_per_year=12
  )
  np.testing.assert_array_equal(r1.trajectories, r2.trajectories)
  assert not np.array_equal(r1.trajectories, r3.trajectories)


def test_mean_growth_matches_simple_expected_return():
  mu, sigma, years = 0.07, 0.05, 30
  res = _single_asset_engine(mu=mu, sigma=sigma).simulate_portfolio_gbm(
    num_simulations=4000, time_horizon_years=years, steps_per_year=12
  )
  # E[S_T] = S_0 (1 + mu)^T  (simple expected return, no double variance drag)
  expected_mean = 1000.0 * (1 + mu) ** years
  assert res.summary_metrics["mean_final_value"] == pytest.approx(expected_mean, rel=0.02)
  assert res.summary_metrics["mean_cagr"] == pytest.approx(mu, abs=0.003)
  # Median CAGR carries exactly one -0.5 sigma^2 drag.
  assert res.summary_metrics["median_cagr"] == pytest.approx(
    (1 + mu) * np.exp(-0.5 * sigma**2) - 1, abs=0.003
  )


def test_log_returns_input_converted():
  rng = np.random.default_rng(0)
  log_r = pd.DataFrame({"X": rng.normal(0.0003, 0.01, 2000), "Y": rng.normal(0.0002, 0.01, 2000)})
  e_log = MonteCarloEngine(1.0, {"X": 0.5, "Y": 0.5}, returns_df=log_r, returns_type="log")
  e_simple = MonteCarloEngine(1.0, {"X": 0.5, "Y": 0.5}, returns_df=np.expm1(log_r))
  np.testing.assert_allclose(e_log.ann_returns_arr, e_simple.ann_returns_arr)
  with pytest.raises(ValueError, match="returns_type"):
    MonteCarloEngine(1.0, {"X": 0.5, "Y": 0.5}, returns_df=log_r, returns_type="pct")  # type: ignore[arg-type]


def test_annual_to_step_transition_composes_to_annual():
  p_cc, p_xx = 0.9, 0.5
  for steps in (12, 52, 252):
    a, b = annual_to_step_transition(p_cc, p_xx, 1.0 / steps)
    step = np.array([[a, 1 - a], [1 - b, b]])
    annual = np.linalg.matrix_power(step, steps)
    np.testing.assert_allclose(annual, [[p_cc, 1 - p_cc], [1 - p_xx, p_xx]], atol=1e-9)
  with pytest.raises(ValueError):
    annual_to_step_transition(0.3, 0.4, 1 / 12)


def test_regime_occupancy_is_dt_invariant():
  fractions = {}
  for steps in (12, 252):
    res = _single_asset_engine(seed=5).simulate_portfolio_gbm(
      num_simulations=1000,
      time_horizon_years=20,
      steps_per_year=steps,
      distribution="regime_switching",
      regime_p_calm_to_calm=0.9,
      regime_p_crisis_to_crisis=0.5,
    )
    fractions[steps] = res.summary_metrics["crisis_time_fraction"]
  # Stationary crisis occupancy = 0.1 / 0.6 ~ 0.167 for both step sizes.
  assert fractions[12] == pytest.approx(fractions[252], abs=0.02)
  assert fractions[12] == pytest.approx(1 / 6, abs=0.03)


def test_nearest_pd_fallback():
  bad = np.array([[1.0, 0.9, -0.9], [0.9, 1.0, 0.9], [-0.9, 0.9, 1.0]])
  with pytest.raises(np.linalg.LinAlgError):
    np.linalg.cholesky(bad)
  fixed = nearest_positive_definite_correlation(bad)
  assert np.all(np.linalg.eigvalsh(fixed) > 0)
  np.testing.assert_allclose(np.diag(fixed), 1.0)
  L, adjusted = cholesky_with_pd_fallback(bad)
  assert adjusted
  np.testing.assert_allclose(L @ L.T, fixed, atol=1e-8)

  assets = ("A", "B", "C")
  corr = pd.DataFrame(bad, index=list(assets), columns=list(assets))
  res = _single_asset_engine(corr=corr, assets=assets).simulate_portfolio_gbm(
    num_simulations=5, time_horizon_years=1, steps_per_year=12
  )
  assert res.correlation_adjusted
  assert np.all(np.isfinite(res.final_values))


@pytest.fixture
def sample_returns_df():
  # Generate deterministic synthetic returns for 3 assets
  rng = np.random.default_rng(42)
  dates = pd.date_range("2021-01-01", periods=500, freq="B")
  # 3 assets with known means and correlated noise
  means = [0.0005, 0.0008, 0.0012]
  cov = [
    [0.0001, 0.00005, 0.00002],
    [0.00005, 0.0002, 0.00006],
    [0.00002, 0.00006, 0.0005],
  ]
  data = rng.multivariate_normal(means, cov, size=500)
  df = pd.DataFrame(data, index=dates, columns=["ASSET_A", "ASSET_B", "ASSET_C"])
  return df


def test_monte_carlo_engine_init(sample_returns_df):
  weights = {"ASSET_A": 0.5, "ASSET_B": 0.3, "ASSET_C": 0.2}
  engine = MonteCarloEngine(
    initial_value=100000.0,
    asset_weights=weights,
    returns_df=sample_returns_df,
    seed=42,
  )

  assert engine.initial_value == 100000.0
  assert len(engine.assets) == 3
  assert engine.portfolio_ann_return > 0
  assert engine.portfolio_ann_vol > 0
  assert engine.corr_matrix.shape == (3, 3)


def test_monte_carlo_engine_weight_validation(sample_returns_df):
  weights = {"ASSET_A": 0.5, "ASSET_B": 0.3}  # Sums to 0.8 != 1.0
  with pytest.raises(ValueError, match="Asset weights must sum to 1.0"):
    MonteCarloEngine(
      initial_value=100000.0,
      asset_weights=weights,
      returns_df=sample_returns_df,
    )


def test_monte_carlo_simulation_run(sample_returns_df):
  weights = {"ASSET_A": 0.5, "ASSET_B": 0.3, "ASSET_C": 0.2}
  engine = MonteCarloEngine(
    initial_value=100000.0,
    asset_weights=weights,
    returns_df=sample_returns_df,
    seed=42,
  )

  num_sims = 10
  years = 5
  res = engine.simulate_portfolio_gbm(
    num_simulations=num_sims,
    time_horizon_years=years,
    steps_per_year=252,
  )

  assert res.num_simulations == num_sims
  assert res.time_horizon_years == years
  assert res.trajectories.shape == (num_sims, years * 252 + 1)
  assert len(res.final_values) == num_sims
  assert len(res.max_drawdowns) == num_sims
  assert np.all(res.max_drawdowns >= 0.0)
  assert np.all(res.trajectories[:, 0] == 100000.0)
  assert np.all(res.final_values > 0)
  assert "p50" in res.percentiles
  assert "mean_final_value" in res.summary_metrics
  assert "mean_max_drawdown" in res.summary_metrics
  assert "year_1" in res.horizon_loss_probabilities
  assert "year_1" in res.horizon_cvar_95
  assert "cvar_95_final_value" in res.summary_metrics


def test_monte_carlo_t_student_simulation(sample_returns_df):
  weights = {"ASSET_A": 0.5, "ASSET_B": 0.3, "ASSET_C": 0.2}
  engine = MonteCarloEngine(
    initial_value=100000.0,
    asset_weights=weights,
    returns_df=sample_returns_df,
    seed=42,
  )

  res = engine.simulate_portfolio_gbm(
    num_simulations=10,
    time_horizon_years=3,
    steps_per_year=252,
    distribution="t_student",
    degrees_of_freedom=5.0,
  )

  assert res.num_simulations == 10
  assert res.trajectories.shape == (10, 3 * 252 + 1)
  assert np.all(res.final_values > 0)
  assert "cvar_95_final_value" in res.summary_metrics
  assert res.summary_metrics["cvar_95_final_value"] <= res.percentiles["p5"] + 1e-5


def test_monte_carlo_regime_switching_simulation(sample_returns_df):
  weights = {"ASSET_A": 0.5, "ASSET_B": 0.3, "ASSET_C": 0.2}
  engine = MonteCarloEngine(
    initial_value=100000.0,
    asset_weights=weights,
    returns_df=sample_returns_df,
    seed=42,
  )

  res = engine.simulate_portfolio_gbm(
    num_simulations=10,
    time_horizon_years=3,
    steps_per_year=252,
    distribution="regime_switching",
    regime_p_calm_to_calm=0.90,
    regime_p_crisis_to_crisis=0.70,
  )

  assert res.num_simulations == 10
  assert res.trajectories.shape == (10, 3 * 252 + 1)
  assert np.all(res.final_values > 0)
  assert "year_1" in res.horizon_loss_probabilities
