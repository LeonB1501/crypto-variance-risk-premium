"""Variance risk premium: DVOL (30-day implied) versus subsequent 30-day realised variance.

For each day t (sampled at 00:00 UTC):

.. math::
    IV_t^2 = (\\mathrm{DVOL}_t / 100)^2, \\qquad
    RV_{t,t+30} = \\frac{8760}{720} \\sum_{h=1}^{720} r_{t+h}^2, \\quad r_h = \\ln(S_h / S_{h-1})

Crypto trades 24/7, so variance is annualised with 365 x 24 hourly
observations (the same 365-day convention DVOL uses). The variance risk
premium is ``VRP_t = IV_t^2 - RV_{t,t+30}`` (Carr & Wu, 2009). It is the payoff,
per unit variance notional, of a short 30-day variance swap struck at the
model-free implied variance. We report it in volatility points via the
vega-notional convention::

    short var-swap P&L (vol pts) = 100 * (IV_t^2 - RV_{t,t+30}) / (2 IV_t)

``IV_t`` uses only information at t, and ``RV_{t,t+30}`` only returns strictly
after t. Consecutive daily observations overlap by 29 days, so all t-statistics
use Newey-West standard errors with 30 lags.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

HOURS_PER_YEAR = 365 * 24
TENOR_HOURS = 30 * 24
NW_LAGS = 30


def realized_variance(spot: pd.Series, window: int = TENOR_HOURS, forward: bool = True) -> pd.Series:
    """Annualised realised variance from hourly log returns.

    ``forward=True`` returns, at time t, the variance of returns over (t, t+window];
    ``forward=False`` the trailing variance over (t-window, t]. Windows with any
    missing hourly return are NaN.
    """
    r2 = np.log(spot).diff() ** 2
    trailing = r2.rolling(window, min_periods=window).sum() * HOURS_PER_YEAR / window
    return trailing.shift(-window) if forward else trailing


def build_daily_panel(hourly: pd.DataFrame) -> pd.DataFrame:
    """Daily (00:00 UTC) panel of implied and realised variance."""
    rv_fwd = realized_variance(hourly["spot"], forward=True)
    rv_trail = realized_variance(hourly["spot"], forward=False)
    df = pd.DataFrame({
        "spot": hourly["spot"],
        "iv": hourly["dvol"] / 100.0,
        "rv_fwd": rv_fwd,
        "rv_trail": rv_trail,
    })
    df = df[df.index.hour == 0].dropna()
    # robustness: the same forward window measured with 30 daily (00:00 UTC) returns
    daily = hourly["spot"][hourly.index.hour == 0].asfreq("1D")
    r2_daily = np.log(daily).diff() ** 2
    rv_daily = (r2_daily.rolling(30, min_periods=30).sum() * 365 / 30).shift(-30)
    df["rv_fwd_daily"] = rv_daily.reindex(df.index)
    df["iv2"] = df["iv"] ** 2
    df["rvol_fwd"] = np.sqrt(df["rv_fwd"])
    df["rvol_trail"] = np.sqrt(df["rv_trail"])
    df["vrp_var"] = df["iv2"] - df["rv_fwd"]
    df["vrp_vol"] = df["iv"] - df["rvol_fwd"]
    df["varswap_pnl_vp"] = 100.0 * df["vrp_var"] / (2.0 * df["iv"])
    return df


def hac_mean(x: pd.Series | np.ndarray, lags: int = NW_LAGS) -> tuple[float, float]:
    """Sample mean and its Newey-West t-statistic."""
    x = np.asarray(x, dtype=float)
    res = sm.OLS(x, np.ones_like(x)).fit(cov_type="HAC", cov_kwds={"maxlags": lags})
    return float(res.params[0]), float(res.tvalues[0])


def summarize_vrp(panel: pd.DataFrame) -> dict[str, float]:
    mean_vp, t_vp = hac_mean(panel["varswap_pnl_vp"])
    pnl = panel["varswap_pnl_vp"]
    return {
        "start": panel.index.min().strftime("%Y-%m-%d"),
        "end": panel.index.max().strftime("%Y-%m-%d"),
        "n_days": int(len(panel)),
        "mean_iv_pct": 100 * panel["iv"].mean(),
        "mean_rvol_fwd_pct": 100 * panel["rvol_fwd"].mean(),
        "mean_vrp_vol_pts": 100 * panel["vrp_vol"].mean(),
        "share_iv_above_rv": float((panel["vrp_var"] > 0).mean()),
        "varswap_pnl_mean_vp": mean_vp,
        "varswap_pnl_nw_t": t_vp,
        "varswap_pnl_median_vp": float(pnl.median()),
        "varswap_pnl_p05_vp": float(pnl.quantile(0.05)),
        "varswap_pnl_worst_vp": float(pnl.min()),
        "mean_vrp_vol_pts_daily_rv": float(100 * (panel["iv"] - np.sqrt(panel["rv_fwd_daily"])).mean()),
    }


def forecast_regression(panel: pd.DataFrame) -> pd.DataFrame:
    """Information content of implied vol (Christensen & Prabhala, 1998 style).

    ``RVol_{t,t+30} = a + b IV_t + c RVol_{t-30,t} + e`` with Newey-West errors.
    An unbiased, efficient implied vol would have a = 0, b = 1, c = 0.
    """
    rows = []
    for name, cols in {"IV only": ["iv"], "Trailing RV only": ["rvol_trail"],
                       "IV + trailing RV": ["iv", "rvol_trail"]}.items():
        X = sm.add_constant(panel[cols])
        res = sm.OLS(panel["rvol_fwd"], X).fit(cov_type="HAC", cov_kwds={"maxlags": NW_LAGS})
        row = {"model": name, "r2": res.rsquared, "a": res.params["const"]}
        for c in cols:
            row[f"b_{c}"] = res.params[c]
            row[f"se_{c}"] = res.bse[c]
        rows.append(row)
    return pd.DataFrame(rows)


def by_regime(panel: pd.DataFrame, n_bins: int = 3) -> pd.DataFrame:
    """VRP conditional on the level of implied vol at trade inception (full-sample terciles)."""
    labels = ["Low IV", "Mid IV", "High IV"][:n_bins]
    bins = pd.qcut(panel["iv"], n_bins, labels=labels)
    rows = []
    for lab, g in panel.groupby(bins, observed=True):
        m, t = hac_mean(g["varswap_pnl_vp"])
        rows.append({"regime": lab, "iv_range_pct": f"{100*g['iv'].min():.0f}-{100*g['iv'].max():.0f}",
                     "n_days": len(g), "mean_vp": m, "nw_t": t,
                     "p05_vp": g["varswap_pnl_vp"].quantile(0.05),
                     "share_positive": (g["vrp_var"] > 0).mean()})
    return pd.DataFrame(rows)


def by_year(panel: pd.DataFrame) -> pd.DataFrame:
    g = panel.groupby(panel.index.year.rename("year"))
    return pd.DataFrame({
        "mean_iv_pct": 100 * g["iv"].mean(),
        "mean_rvol_fwd_pct": 100 * g["rvol_fwd"].mean(),
        "mean_varswap_pnl_vp": g["varswap_pnl_vp"].mean(),
        "share_positive": g["vrp_var"].apply(lambda s: (s > 0).mean()),
        "n_days": g.size(),
    })
