import numpy as np
import pandas as pd
import pytest

from cvrp.data import parse_expiry
from cvrp.hedging import HedgeConfig, hedge_paths
from cvrp.pricing import (black_delta, black_gamma, black_price, black_vega, implied_vol,
                          interpolate_variance, model_free_variance)
from cvrp.vrp import HOURS_PER_YEAR, build_daily_panel, realized_variance

F, K, T, SIG = 50_000.0, 55_000.0, 30 / 365, 0.6


def test_put_call_parity_and_greeks():
    c, p = black_price(F, K, T, SIG, True), black_price(F, K, T, SIG, False)
    assert c - p == pytest.approx(F - K, abs=1e-8)
    h = 1.0
    fd_delta = (black_price(F + h, K, T, SIG, True) - black_price(F - h, K, T, SIG, True)) / (2 * h)
    fd_gamma = (black_delta(F + h, K, T, SIG, True) - black_delta(F - h, K, T, SIG, True)) / (2 * h)
    fd_vega = (black_price(F, K, T, SIG + 1e-5, True) - black_price(F, K, T, SIG - 1e-5, True)) / 2e-5
    assert black_delta(F, K, T, SIG, True) == pytest.approx(fd_delta, rel=1e-6)
    assert black_gamma(F, K, T, SIG) == pytest.approx(fd_gamma, rel=1e-5)
    assert black_vega(F, K, T, SIG) == pytest.approx(fd_vega, rel=1e-6)


def test_implied_vol_roundtrip():
    for is_call in (True, False):
        px = float(black_price(F, K, T, SIG, is_call))
        assert implied_vol(px, F, K, T, is_call) == pytest.approx(SIG, abs=1e-8)
    assert np.isnan(implied_vol(-1.0, F, K, T, True))


def test_model_free_variance_recovers_flat_vol():
    """On a flat Black smile the VIX-style strip recovers sigma^2 (up to strike-grid error)."""
    strikes = np.arange(10_000, 150_001, 500.0)
    k0 = strikes[strikes <= F].max()
    q = np.where(strikes < k0, black_price(F, strikes, T, SIG, False), black_price(F, strikes, T, SIG, True))
    q[strikes == k0] = 0.5 * (black_price(F, k0, T, SIG, True) + black_price(F, k0, T, SIG, False))
    assert np.sqrt(model_free_variance(strikes, q, F, T)) == pytest.approx(SIG, rel=2e-3)


def test_variance_interpolation_is_linear_in_total_variance():
    assert interpolate_variance(0.05, 0.36, 0.10, 0.36, 30 / 365) == pytest.approx(0.36)
    v = interpolate_variance(20 / 365, 0.25, 40 / 365, 0.49, 30 / 365)
    assert v == pytest.approx((0.5 * 20 * 0.25 + 0.5 * 40 * 0.49) / 30)


def test_realized_variance_annualisation_and_no_lookahead():
    idx = pd.date_range("2024-01-01", periods=2000, freq="1h", tz="UTC")
    a = 0.002
    spot = pd.Series(100 * np.exp(a * np.arange(2000)), index=idx)
    rv = realized_variance(spot, window=720)
    assert rv.dropna().iloc[0] == pytest.approx(HOURS_PER_YEAR * a**2)
    # a jump at hour 1000 must appear in the forward window starting at 999, not at 1000
    jumped = spot.copy()
    jumped.iloc[1000:] *= 1.10
    rv_j = realized_variance(jumped, window=720)
    assert rv_j.iloc[999] > rv.iloc[999] * 2
    assert rv_j.iloc[1000] == pytest.approx(rv.iloc[1000])
    trail = realized_variance(jumped, window=720, forward=False)
    assert trail.iloc[999] == pytest.approx(realized_variance(spot, 720, forward=False).iloc[999])


def test_daily_panel_uses_only_past_implied_vol():
    idx = pd.date_range("2024-01-01", periods=24 * 80, freq="1h", tz="UTC")
    rng = np.random.default_rng(0)
    spot = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(idx)))), index=idx)
    hourly = pd.DataFrame({"spot": spot, "dvol": np.arange(len(idx), dtype=float)})
    panel = build_daily_panel(hourly)
    assert (panel.index.hour == 0).all()
    assert np.allclose(100 * panel["iv"], hourly.loc[panel.index, "dvol"])


def _gbm(n, steps, sigma, seed=7):
    rng = np.random.default_rng(seed)
    dt = 1 / HOURS_PER_YEAR
    z = rng.standard_normal((n, steps))
    logs = np.cumsum((-0.5 * sigma**2 * dt) + sigma * np.sqrt(dt) * z, axis=1)
    return 50_000 * np.exp(np.concatenate([np.zeros((n, 1)), logs], axis=1))


def test_discrete_hedging_error_matches_derman_1999():
    """Zero costs, realised vol = implied vol: P&L ~ 0 and sd ~ sqrt(pi/4) * sigma * Vega / sqrt(N)."""
    n, steps, sigma = 4000, 720, 0.6
    S = _gbm(n, steps, sigma)
    fund = np.zeros_like(S)
    iv = np.full(n, sigma)
    base = dict(perp_taker_fee=0, option_fee=0, delivery_fee=0, include_funding=False)
    out1 = hedge_paths(S, fund, iv, HedgeConfig(rebalance_hours=1, **base))
    out24 = hedge_paths(S, fund, iv, HedgeConfig(rebalance_hours=24, **base))
    vega = out1["vega0"].iloc[0]
    for out, n_reb in ((out1, 720), (out24, 30)):
        sd = out["total"].std()
        assert abs(out["total"].mean()) < 4 * sd / np.sqrt(n)
        assert sd == pytest.approx(np.sqrt(np.pi / 4) * sigma * vega / np.sqrt(n_reb), rel=0.15)


def test_short_vol_earns_variance_spread():
    """Selling at 80% when realised is 60% earns ~ Vega * (80 - 60) * ... > 0 on average."""
    S = _gbm(2000, 720, 0.6, seed=3)
    out = hedge_paths(S, np.zeros_like(S), np.full(2000, 0.8),
                      HedgeConfig(rebalance_hours=1, perp_taker_fee=0, option_fee=0,
                                  delivery_fee=0, include_funding=False))
    assert out["total_vp"].mean() == pytest.approx(20, rel=0.15)


def test_parse_expiry():
    assert parse_expiry("BTC-26MAR27-82000-C") == pd.Timestamp("2027-03-26 08:00", tz="UTC")
    assert parse_expiry("ETH-3JAN27-3000-P") == pd.Timestamp("2027-01-03 08:00", tz="UTC")


def test_zero_band_equals_hourly_hedging_and_ww_band_reduces_trading():
    S = _gbm(300, 720, 0.6, seed=11)
    fund, iv = np.zeros_like(S), np.full(300, 0.6)
    hourly = hedge_paths(S, fund, iv, HedgeConfig(rebalance_hours=1))
    band0 = hedge_paths(S, fund, iv, HedgeConfig(delta_band=0.0))
    assert np.allclose(hourly["total"], band0["total"])
    ww = hedge_paths(S, fund, iv, HedgeConfig(ww_risk_aversion=10))
    assert ww["perp_fees"].mean() < hourly["perp_fees"].mean()


def test_markout_signs():
    """Taker buys a call 1 vol pt above mark: edge > 0; an up-move hurts the unhedged
    maker but not the delta-hedged one (to first order); a vol rise hurts both."""
    from cvrp.markouts import compute_markouts

    t0 = pd.Timestamp("2026-12-01 12:00", tz="UTC")
    Fi, Kc, Tc = 50_000.0, 52_000.0, 30 / 365
    mark = float(black_price(Fi, Kc, Tc, 0.60, True)) / Fi
    px = float(black_price(Fi, Kc, Tc, 0.61, True)) / Fi
    trades = pd.DataFrame({
        "timestamp": [int(t0.timestamp() * 1000)], "instrument_name": ["BTC-31DEC26-52000-C"],
        "price": [px], "mark_price": [mark], "index_price": [Fi], "direction": ["buy"],
        "amount": [1.0], "block_trade_id": [np.nan], "combo_id": [np.nan]})
    idx = pd.date_range(t0 - pd.Timedelta("5min"), t0 + pd.Timedelta("5h"), freq="1min")
    flat = pd.DataFrame({"perp": Fi, "dvol": 60.0}, index=idx)
    up = flat.copy()
    up.loc[up.index > t0, "perp"] = Fi * 1.01
    volup = flat.copy()
    volup.loc[volup.index > t0, "dvol"] = 62.0
    m_flat = compute_markouts(trades, flat).iloc[0]
    assert m_flat["edge_vp"] > 0.9 and m_flat["mo_60m_vp"] == pytest.approx(m_flat["edge_vp"])
    m_up = compute_markouts(trades, up).iloc[0]
    assert m_up["mo_60m_vp"] < m_flat["mo_60m_vp"] - 1
    assert m_up["mo_hedged_60m_vp"] == pytest.approx(m_flat["edge_vp"], abs=0.25)  # residual = gamma
    m_vol = compute_markouts(trades, volup).iloc[0]
    assert m_vol["mo_hedged_60m_vp"] == pytest.approx(m_flat["edge_vp"] - 2, abs=0.1)
