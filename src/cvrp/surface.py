"""Checks on a live Deribit option snapshot.

* Rebuild DVOL from quotes with the model-free variance formula (validates our
  reading of DVOL as a 30-day VIX-style implied volatility, and the inverse-option
  price conventions).
* Put-call parity relative to the quoted spread.
* The DVOL - ATM implied vol gap and the ATM half-spread in vol points: the two
  costs a straddle seller pays relative to the DVOL benchmark.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .pricing import black_vega, implied_vol, interpolate_variance, model_free_variance

TARGET_T = 30 / 365


def add_quote_ivs(snap: pd.DataFrame) -> pd.DataFrame:
    """Add USD mids and Black-76 IVs implied by bid and ask (prices are quoted in coin)."""
    df = snap.copy()
    df["mid"] = np.where((df["bid_price"] > 0) & (df["ask_price"] > 0),
                         0.5 * (df["bid_price"] + df["ask_price"]), np.nan)
    for side in ("bid", "ask"):
        df[f"{side}_iv"] = [
            100 * implied_vol(p * f, f, k, t, kind == "call") if p > 0 else np.nan
            for p, f, k, t, kind in zip(df[f"{side}_price"], df["forward"], df["strike"], df["tau"], df["kind"])
        ]
    return df


def _expiry_variance(g: pd.DataFrame) -> tuple[float, float, int]:
    """Model-free variance of one expiry from OTM mid quotes (VIX strike-selection rules)."""
    F = float(g["forward"].median())
    T = float(g["tau"].iloc[0])
    calls = g[g["kind"] == "call"].set_index("strike")
    puts = g[g["kind"] == "put"].set_index("strike")
    strikes = np.array(sorted(set(calls.index) & set(puts.index)))
    K0 = strikes[strikes <= F].max()

    def strip(ks, book):
        out, zeros = [], 0
        for k in ks:
            bid = book.at[k, "bid_price"]
            if not bid > 0:
                zeros += 1
                if zeros == 2:
                    break
                continue
            zeros = 0
            out.append((k, book.at[k, "mid"] * F))
        return out

    below = strip(strikes[strikes < K0][::-1], puts)
    above = strip(strikes[strikes > K0], calls)
    at = [(K0, 0.5 * (puts.at[K0, "mid"] + calls.at[K0, "mid"]) * F)]
    pts = sorted(below + at + above)
    k, q = map(np.array, zip(*pts))
    return model_free_variance(k, q, F, T), T, len(pts)


def reconstruct_dvol(snap: pd.DataFrame) -> dict[str, float]:
    """30-day model-free implied vol from the two expiries bracketing 30 days."""
    taus = snap.groupby("expiry")["tau"].first().sort_values()
    near = taus[taus < TARGET_T].index.max()
    nxt = taus[taus >= TARGET_T].index.min()
    v1, t1, n1 = _expiry_variance(snap[snap["expiry"] == near])
    v2, t2, n2 = _expiry_variance(snap[snap["expiry"] == nxt])
    var30 = interpolate_variance(t1, v1, t2, v2, TARGET_T)
    return {"near_expiry": str(near.date()), "next_expiry": str(nxt.date()),
            "near_vol": 100 * np.sqrt(v1), "next_vol": 100 * np.sqrt(v2),
            "n_strikes": n1 + n2, "model_free_30d_vol": 100 * np.sqrt(var30)}


def atm_30d_vol(snap: pd.DataFrame) -> float:
    """30-day ATM-forward implied vol: mark IV interpolated at K = F, then in total variance."""
    taus = snap.groupby("expiry")["tau"].first().sort_values()
    out = []
    for exp in (taus[taus < TARGET_T].index.max(), taus[taus >= TARGET_T].index.min()):
        g = snap[(snap["expiry"] == exp) & (snap["kind"] == "call")].sort_values("strike")
        F, T = g["forward"].median(), g["tau"].iloc[0]
        x = np.log(g["strike"] / F)
        iv = np.interp(0.0, x, g["mark_iv"]) / 100
        out.append((T, iv**2))
    (t1, v1), (t2, v2) = out
    return 100 * np.sqrt(interpolate_variance(t1, v1, t2, v2, TARGET_T))


def atm_half_spread_vol(snap: pd.DataFrame, max_log_moneyness: float = 0.05,
                        tau_range: tuple[float, float] = (20 / 365, 45 / 365)) -> float:
    """Median half bid-ask spread of near-ATM, ~1-month options, in vol points."""
    g = snap[(snap["bid_price"] > 0) & (snap["ask_price"] > 0)
             & (np.abs(np.log(snap["strike"] / snap["forward"])) < max_log_moneyness)
             & snap["tau"].between(*tau_range)]
    half_usd = 0.5 * (g["ask_price"] - g["bid_price"]) * g["forward"]
    vega_vp = black_vega(g["forward"], g["strike"], g["tau"], g["mark_iv"] / 100) / 100
    return float(np.median(half_usd / vega_vp))


def parity_check(snap: pd.DataFrame) -> dict[str, float]:
    """Put-call parity for inverse options: (C - P) [coin] = (F - K) / F.

    Reports the median deviation of the mid-quote parity in bp of the forward, and
    the share of strikes where a parity trade cannot be executed at a profit
    (|deviation| <= combined half-spreads).
    """
    df = snap[(snap["bid_price"] > 0) & (snap["ask_price"] > 0)]
    piv = df.pivot_table(index=["expiry", "strike"], columns="kind",
                         values=["bid_price", "ask_price", "forward"], aggfunc="first").dropna()
    F = piv[("forward", "call")]
    K = piv.index.get_level_values("strike")
    mid_c = 0.5 * (piv[("bid_price", "call")] + piv[("ask_price", "call")])
    mid_p = 0.5 * (piv[("bid_price", "put")] + piv[("ask_price", "put")])
    dev = (mid_c - mid_p) - (F - K) / F
    half = 0.5 * (piv[("ask_price", "call")] - piv[("bid_price", "call")]
                  + piv[("ask_price", "put")] - piv[("bid_price", "put")])
    return {"n_pairs": int(len(dev)), "median_abs_dev_bp": float(1e4 * np.median(np.abs(dev))),
            "share_within_spread": float((np.abs(dev) <= half).mean())}
