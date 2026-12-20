"""Discretely delta-hedged short straddles: how much of the premium a desk can keep.

The variance-swap P&L in :mod:`cvrp.vrp` is a frictionless, model-free benchmark.
A desk that sells volatility actually holds listed options and hedges delta in
the perpetual. Here each day t we:

1. sell one 30-day ATM straddle (strike ``K = S_t``) at volatility
   ``sigma = DVOL_t - haircut``, where the haircut stands for the gap between
   DVOL and ATM implied vol plus the half bid-ask spread paid to trade;
2. hold ``+Delta_straddle`` perpetuals, re-set every ``h`` hours with the
   Black-76 delta at the constant sale volatility (implied-vol hedging);
3. pay perpetual funding on the hedge, taker fees on every perpetual trade and
   Deribit's option trading and delivery fees, and settle the straddle at
   ``|S_T - K|``.

The P&L of the hedged short position is

.. math::
    \\Pi = V_0 - |S_T - K| + \\sum_j q_j (S_{j+1} - S_j)
           - \\sum_j q_j S_j f_{j+1} - \\text{fees},

which, for continuous hedging, is approximately
``sum_j 1/2 Gamma_j S_j^2 (sigma^2 dt - r_{j+1}^2)``: the short-gamma position
earns the implied variance and pays the realised variance (Bakshi & Kapadia,
2003). Discrete hedging adds noise with standard deviation of roughly
``sqrt(pi/4) * sigma * Vega / sqrt(N)`` for N rebalances (Derman, 1999).

Simplifications: Deribit options are inverse (coin-settled); the P&L is computed
in USD as if the premium were converted at inception. The perpetual is assumed
to trade at the index (basis ignored except through funding), and fills happen
at the hourly index print.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .pricing import black_gamma, black_vega, straddle_delta, straddle_price
from .vrp import HOURS_PER_YEAR, NW_LAGS, TENOR_HOURS, hac_mean


@dataclass(frozen=True)
class HedgeConfig:
    rebalance_hours: int | None = 24          # None = unhedged
    vol_haircut: float = 0.0                  # vol points subtracted from DVOL at sale
    perp_taker_fee: float = 0.0005            # 5 bp of traded notional
    option_fee: float = 0.0003                # 3 bp of underlying per option, capped
    option_fee_cap: float = 0.125             # ... at 12.5% of option price
    delivery_fee: float = 0.00015             # 1.5 bp of underlying on ITM settlement, capped
    include_funding: bool = True
    tenor_hours: int = TENOR_HOURS
    delta_band: float | None = None           # hourly check; re-hedge to target when |target - q| > band
    ww_risk_aversion: float | None = None     # hourly check; Whalley-Wilmott band, re-hedge to band edge

    @property
    def label(self) -> str:
        if self.delta_band is not None:
            return f"band {self.delta_band:g}"
        if self.ww_risk_aversion is not None:
            return f"WW {self.ww_risk_aversion:g}"
        return "Unhedged" if self.rebalance_hours is None else f"{self.rebalance_hours}h"

    @property
    def uses_band(self) -> bool:
        return self.delta_band is not None or self.ww_risk_aversion is not None


def _paths(hourly: pd.DataFrame, tenor: int) -> tuple[pd.DatetimeIndex, np.ndarray, np.ndarray, np.ndarray]:
    """Matrices of spot / funding paths starting at each 00:00 UTC with complete data."""
    spot = hourly["spot"].to_numpy(float)
    fund = hourly["funding_1h"].fillna(0.0).to_numpy(float)
    dvol = hourly["dvol"].to_numpy(float)
    starts = np.flatnonzero((hourly.index.hour == 0) & ~np.isnan(dvol))
    starts = starts[starts + tenor < len(spot)]
    idx = starts[:, None] + np.arange(tenor + 1)[None, :]
    S = spot[idx]
    ok = ~np.isnan(S).any(axis=1)
    return hourly.index[starts[ok]], S[ok], fund[idx][ok], dvol[starts[ok]] / 100.0


def simulate_short_straddles(hourly: pd.DataFrame, cfg: HedgeConfig) -> pd.DataFrame:
    """Per-trade P&L decomposition (USD per 1 unit of underlying)."""
    dates, S, F, iv = _paths(hourly, cfg.tenor_hours)
    return hedge_paths(S, F, iv, cfg, index=dates)


def hedge_paths(S: np.ndarray, funding: np.ndarray, iv: np.ndarray, cfg: HedgeConfig,
                index: pd.Index | None = None) -> pd.DataFrame:
    """Core engine on arbitrary price paths ``S[n, tenor+1]`` (also used on simulated GBM)."""
    n, m = S.shape
    tenor = m - 1
    K = S[:, 0]
    sigma = np.maximum(iv - cfg.vol_haircut / 100.0, 0.01)
    tau = (tenor - np.arange(tenor)) / HOURS_PER_YEAR          # time to expiry at hours 0..tenor-1

    premium = straddle_price(S[:, 0], K, tau[0], sigma)
    vega0 = 2.0 * black_vega(S[:, 0], K, tau[0], sigma)
    payoff = np.abs(S[:, -1] - K)

    if cfg.uses_band:
        q = _band_positions(S, K, tau, sigma, cfg)
    elif cfg.rebalance_hours is None:
        q = np.zeros((n, tenor))
    else:
        reb = np.arange(0, tenor, cfg.rebalance_hours)
        q_reb = straddle_delta(S[:, reb], K[:, None], tau[None, reb], sigma[:, None])
        # hold each rebalance position until the next rebalance
        q = np.repeat(q_reb, np.diff(np.append(reb, tenor)), axis=1)

    dS = np.diff(S, axis=1)
    hedge_pnl = np.sum(q * dS, axis=1)
    funding_pnl = -np.sum(q * S[:, :-1] * funding[:, 1:], axis=1) if cfg.include_funding else np.zeros(n)

    trades = np.diff(np.concatenate([np.zeros((n, 1)), q, np.zeros((n, 1))], axis=1), axis=1)
    perp_fees = cfg.perp_taker_fee * np.sum(np.abs(trades) * S, axis=1)  # trade j executes at S_j

    leg = premium / 2.0  # ATM call and put have equal forward value
    option_fees = 2.0 * np.minimum(cfg.option_fee * K, cfg.option_fee_cap * leg)
    option_fees += np.where(payoff > 0, np.minimum(cfg.delivery_fee * S[:, -1], cfg.option_fee_cap * payoff), 0.0)

    total = premium - payoff + hedge_pnl + funding_pnl - perp_fees - option_fees
    out = pd.DataFrame({
        "iv": iv, "sigma_sold": sigma, "premium": premium, "payoff": payoff,
        "hedge_pnl": hedge_pnl, "funding_pnl": funding_pnl,
        "perp_fees": perp_fees, "option_fees": option_fees, "total": total,
        "vega0": vega0, "spot0": S[:, 0],
        "n_rebalances": np.count_nonzero(np.abs(trades[:, :-1]) > 1e-12, axis=1),
    }, index=index)
    out["total_vp"] = out["total"] / (out["vega0"] / 100.0)       # P&L in vol points of initial vega
    out["total_bps"] = 1e4 * out["total"] / out["spot0"]          # P&L in bp of underlying notional
    return out


def funding_exposure(hourly: pd.DataFrame, tenor: int = TENOR_HOURS) -> dict[str, float]:
    """Why funding costs a short-straddle hedger money although the average delta is ~0.

    Funding cost per unit time is E[q f] = E[q] E[f] + Cov(q, f): the hedge is long
    the perpetual after rallies, which is when funding is high.
    """
    _, S, F, iv = _paths(hourly, tenor)
    tau = (tenor - np.arange(tenor)) / HOURS_PER_YEAR
    q = straddle_delta(S[:, :-1], S[:, [0]], tau[None, :], iv[:, None])
    f = F[:, 1:]
    return {"mean_hedge_delta": float(q.mean()), "mean_funding_ann_pct": float(100 * f.mean() * HOURS_PER_YEAR),
            "mean_q_times_f_ann_pct": float(100 * (q * f).mean() * HOURS_PER_YEAR),
            "corr_delta_funding": float(np.corrcoef(q.ravel(), f.ravel())[0, 1])}


def _band_positions(S: np.ndarray, K: np.ndarray, tau: np.ndarray, sigma: np.ndarray,
                    cfg: HedgeConfig) -> np.ndarray:
    r"""Hedge positions under a no-trade band around the Black-76 delta, checked every hour.

    * Fixed band: re-hedge fully to the target delta when ``|Delta - q| > b``.
    * Whalley & Wilmott (1997) asymptotically optimal band under proportional cost
      ``lambda`` and exponential utility with risk aversion ``gamma``:

      .. math:: H = \Big(\tfrac{3}{2}\,\lambda\,S\,\Gamma^2 / \gamma\Big)^{1/3},

      with ``gamma = gamma' / S_0`` so the input ``gamma'`` is scale-free; trades
      only to the nearest edge of the band.
    """
    n, tenor = S.shape[0], S.shape[1] - 1
    q = np.zeros((n, tenor))
    pos = np.zeros(n)
    for j in range(tenor):
        target = straddle_delta(S[:, j], K, tau[j], sigma)
        if j == 0:
            pos = target.copy()
        elif cfg.delta_band is not None:
            move = np.abs(target - pos) > cfg.delta_band
            pos = np.where(move, target, pos)
        else:
            gamma_s = 2.0 * black_gamma(S[:, j], K, tau[j], sigma) * S[:, j]   # dimensionless S*Gamma
            H = np.minimum((1.5 * cfg.perp_taker_fee * gamma_s**2 * (S[:, 0] / S[:, j])
                            / cfg.ww_risk_aversion) ** (1 / 3), 1.0)
            pos = np.clip(pos, target - H, target + H)
        q[:, j] = pos
    return q


def summarize_trades(trades: pd.DataFrame, label: str) -> dict[str, float]:
    x = trades["total_vp"]
    mean, t = hac_mean(x, NW_LAGS)
    tail = x[x <= x.quantile(0.05)]
    notional = trades["spot0"]
    return {
        "strategy": label,
        "n_trades": int(len(x)),
        "mean_vp": mean,
        "nw_t": t,
        "std_vp": float(x.std()),
        "cvar05_vp": float(tail.mean()),
        "worst_vp": float(x.min()),
        "hit_rate": float((x > 0).mean()),
        "mean_bps": float(trades["total_bps"].mean()),
        "sharpe_ann": float(x.mean() / x.std() * np.sqrt(365 / 30)),
        "perp_fees_bps": float((1e4 * trades["perp_fees"] / notional).mean()),
        "option_fees_bps": float((1e4 * trades["option_fees"] / notional).mean()),
        "funding_bps": float((1e4 * trades["funding_pnl"] / notional).mean()),
        "mean_rebalances": float(trades["n_rebalances"].mean()),
        # robustness: dispersion without trades started during the April-June 2021 crash
        "std_vp_ex_2021q2": float(x[(x.index < "2021-04-01") | (x.index >= "2021-07-01")].std())
        if isinstance(x.index, pd.DatetimeIndex) else float("nan"),
    }
