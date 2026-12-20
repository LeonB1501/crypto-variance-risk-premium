"""Black-76 pricing, Greeks, implied volatility and model-free implied variance.

All prices are *forward* (undiscounted) USD values on a forward ``F``. Crypto
options are short-dated and the USD discount factor is close to one, so we set
r = 0 throughout; the perpetual-funding cost of the hedge is accounted for
separately in :mod:`cvrp.hedging`.

Black-76 with ``d1 = [ln(F/K) + sigma^2 T / 2] / (sigma sqrt(T))``, ``d2 = d1 - sigma sqrt(T)``::

    C = F N(d1) - K N(d2),   P = K N(-d2) - F N(-d1)
    Delta_C = N(d1),  Delta_P = N(d1) - 1,  Gamma = n(d1) / (F sigma sqrt(T)),  Vega = F n(d1) sqrt(T)
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike
from scipy.optimize import brentq
from scipy.stats import norm


def _d1(F, K, T, sigma):
    return (np.log(F / K) + 0.5 * sigma**2 * T) / (sigma * np.sqrt(T))


def black_price(F: ArrayLike, K: ArrayLike, T: ArrayLike, sigma: ArrayLike, is_call: ArrayLike) -> np.ndarray:
    F, K, T, sigma = map(np.asarray, (F, K, T, sigma))
    d1 = _d1(F, K, T, sigma)
    d2 = d1 - sigma * np.sqrt(T)
    call = F * norm.cdf(d1) - K * norm.cdf(d2)
    put = K * norm.cdf(-d2) - F * norm.cdf(-d1)
    return np.where(is_call, call, put)


def black_delta(F, K, T, sigma, is_call) -> np.ndarray:
    d1 = _d1(np.asarray(F), K, T, sigma)
    return np.where(is_call, norm.cdf(d1), norm.cdf(d1) - 1.0)


def black_gamma(F, K, T, sigma) -> np.ndarray:
    F = np.asarray(F)
    return norm.pdf(_d1(F, K, T, sigma)) / (F * sigma * np.sqrt(T))


def black_vega(F, K, T, sigma) -> np.ndarray:
    """dPrice/dsigma per 1.00 of volatility (divide by 100 for one vol point)."""
    F = np.asarray(F)
    return F * norm.pdf(_d1(F, K, T, sigma)) * np.sqrt(T)


def straddle_price(F, K, T, sigma) -> np.ndarray:
    return black_price(F, K, T, sigma, True) + black_price(F, K, T, sigma, False)


def straddle_delta(F, K, T, sigma) -> np.ndarray:
    """Delta of call + put = 2 N(d1) - 1."""
    return 2.0 * norm.cdf(_d1(np.asarray(F), K, T, sigma)) - 1.0


def implied_vol(price: float, F: float, K: float, T: float, is_call: bool) -> float:
    """Black-76 implied volatility by Brent root finding; NaN outside no-arbitrage bounds."""
    intrinsic = max(F - K, 0.0) if is_call else max(K - F, 0.0)
    upper = F if is_call else K
    if not (intrinsic < price < upper) or T <= 0:
        return float("nan")
    f = lambda s: float(black_price(F, K, T, s, is_call)) - price
    try:
        return brentq(f, 1e-4, 10.0, xtol=1e-10)
    except ValueError:
        return float("nan")


def model_free_variance(strikes: ArrayLike, otm_prices: ArrayLike, F: float, T: float) -> float:
    """Model-free implied variance of one expiry (Demeterfi et al. 1999; CBOE VIX white paper).

    .. math::
        \\sigma^2 = \\frac{2}{T} \\sum_i \\frac{\\Delta K_i}{K_i^2} Q(K_i) - \\frac{1}{T}\\Big(\\frac{F}{K_0}-1\\Big)^2

    ``Q(K_i)`` are forward prices of out-of-the-money options (puts below the
    first strike under the forward, ``K_0``, calls above; the average of both at
    ``K_0``), and ``Delta K_i`` is half the distance between neighbouring strikes.
    The caller is responsible for choosing ``Q`` and truncating the strip.
    """
    K = np.asarray(strikes, dtype=float)
    Q = np.asarray(otm_prices, dtype=float)
    order = np.argsort(K)
    K, Q = K[order], Q[order]
    dK = np.empty_like(K)
    dK[1:-1] = 0.5 * (K[2:] - K[:-2])
    dK[0], dK[-1] = K[1] - K[0], K[-1] - K[-2]
    K0 = K[K <= F].max()
    return float(2.0 / T * np.sum(dK / K**2 * Q) - (F / K0 - 1.0) ** 2 / T)


def interpolate_variance(t1: float, var1: float, t2: float, var2: float, target: float) -> float:
    """Linear interpolation in total variance to a constant maturity (VIX convention).

    Returns the annualised variance at ``target`` (all maturities in years).
    """
    w = (t2 - target) / (t2 - t1)
    return (w * t1 * var1 + (1.0 - w) * t2 * var2) / target
