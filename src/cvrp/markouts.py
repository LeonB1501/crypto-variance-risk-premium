"""Markouts of Deribit option trades: spread captured vs adverse selection.

For every public option trade we take the view of the passive side (the
market maker who was hit). With ``s = +1`` when the taker bought (maker sold)
and ``s = -1`` when the taker sold, and fair value ``V_t`` = Deribit mark price:

.. math::
    \\text{edge}_i = s\\,(P_i - V_{t_i}),
    \\qquad
    \\text{markout}_i(\\tau) = \\text{edge}_i - s\\,\\big(V_{t_i+\\tau} - V_{t_i}\\big),

the effective half-spread earned at the fill, and what is left after the
option's fair value has moved over the next ``tau``. Their difference,
``s (V_{t+tau} - V_t)``, is the price impact (adverse selection) of the trade.
This is the effective/realised-spread decomposition of Huang & Stoll (1997),
applied with a model fair value.

``V_{t+tau}`` reprices the option with Black-76 at the later forward and with
its mark IV shifted in parallel by the change in DVOL; time to expiry is held
fixed, so markouts measure information rather than theta. The *delta-hedged*
markout removes ``Delta_t (F_{t+tau} - F_t)``, i.e. assumes the maker hedges delta
at the fill, and isolates the volatility component of adverse selection.

Deribit's public API only serves roughly the last 24-30 hours of trades, so a
single run is a one-day sample; ``scripts/record_trades.py`` appends to a local
cache each time it is run to build a longer one.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import statsmodels.api as sm

from .data import DATA_DIR, _get, parse_expiry
from .pricing import black_delta, black_price, black_vega, implied_vol

HORIZONS_MIN = [1, 5, 15, 60, 240]


def fetch_recent_trades(currency: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    """All public option trades in ``[start_ms, end_ms]`` (pages of 1000, ascending)."""
    rows: dict[str, dict] = {}
    cursor = start_ms
    while cursor < end_ms:
        res = _get("get_last_trades_by_currency_and_time", currency=currency, kind="option",
                   start_timestamp=cursor, end_timestamp=end_ms, count=1000, sorting="asc")
        trades = res["trades"]
        for t in trades:
            rows[t["trade_id"]] = t
        if not res["has_more"] or not trades:
            break
        last = trades[-1]["timestamp"]
        cursor = last if last > cursor else cursor + 1
    df = pd.DataFrame(list(rows.values()))
    for col in ("block_trade_id", "combo_id", "liquidation"):
        if col not in df:
            df[col] = np.nan
    return df


def fetch_minute_series(currency: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    """1-minute perpetual close (forward proxy) and DVOL, indexed by minute (UTC)."""
    closes, ticks = [], []
    lo = start_ms
    while lo < end_ms:
        hi = min(lo + 4000 * 60_000, end_ms)
        res = _get("get_tradingview_chart_data", instrument_name=f"{currency}-PERPETUAL",
                   start_timestamp=lo, end_timestamp=hi, resolution=1)
        ticks += res["ticks"]
        closes += res["close"]
        lo = hi
    perp = pd.Series(closes, index=pd.to_datetime(ticks, unit="ms", utc=True), name="perp")
    perp = perp[~perp.index.duplicated()].sort_index()

    rows, cursor = [], end_ms
    while cursor and cursor > start_ms:
        res = _get("get_volatility_index_data", currency=currency, start_timestamp=start_ms,
                   end_timestamp=cursor, resolution=60)
        rows += res["data"]
        cursor = res.get("continuation")
    dv = pd.DataFrame(rows, columns=["t", "o", "h", "l", "c"]).drop_duplicates("t").sort_values("t")
    dvol = pd.Series(dv["o"].to_numpy(float), index=pd.to_datetime(dv["t"], unit="ms", utc=True), name="dvol")
    return pd.concat([perp, dvol], axis=1).sort_index().ffill()


def load_trades(currency: str, refresh: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Merge newly available trades into the local cache; return (trades, minute series)."""
    DATA_DIR.mkdir(exist_ok=True)
    tpath = DATA_DIR / f"{currency.lower()}_option_trades.csv.gz"
    old = pd.read_csv(tpath) if tpath.exists() else pd.DataFrame()
    if refresh:
        end = int(pd.Timestamp.now(tz="UTC").timestamp() * 1000)
        start = end - 36 * 3_600_000
        if not old.empty:
            start = max(start, int(old["timestamp"].max()) - 60_000)
        new = fetch_recent_trades(currency, start, end)
        old = pd.concat([old, new], ignore_index=True)
        old["trade_id"] = old["trade_id"].astype(str)
        old = old.drop_duplicates("trade_id").sort_values("timestamp")
        old.to_csv(tpath, index=False)
    t0, t1 = int(old["timestamp"].min()) - 3_600_000, int(old["timestamp"].max()) + 5 * 3_600_000
    t1 = min(t1, int(pd.Timestamp.now(tz="UTC").timestamp() * 1000))
    mpath = DATA_DIR / f"{currency.lower()}_minute_series.csv.gz"
    if refresh or not mpath.exists():
        minute = fetch_minute_series(currency, t0, t1)
        minute.to_csv(mpath)
    else:
        minute = pd.read_csv(mpath, index_col=0, parse_dates=[0])
    return old, minute


def compute_markouts(trades: pd.DataFrame, minute: pd.DataFrame,
                     horizons: list[int] = HORIZONS_MIN) -> pd.DataFrame:
    """Per-trade edge and markouts (USD per contract, and in vol points of vega)."""
    df = trades.copy()
    df["time"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    parts = df["instrument_name"].str.split("-", expand=True)
    df["strike"] = parts[2].astype(float)
    df["is_call"] = parts[3] == "C"
    df["expiry"] = df["instrument_name"].map(parse_expiry)
    df["tau"] = (df["expiry"] - df["time"]).dt.total_seconds() / (365 * 24 * 3600)
    df = df[df["tau"] > 1 / 365].copy()                 # drop the last day before expiry
    df["side"] = np.where(df["direction"] == "buy", 1.0, -1.0)   # taker direction
    df["block"] = df["block_trade_id"].notna()
    df["combo"] = df["combo_id"].notna()

    F = df["index_price"].to_numpy(float)
    K, T, call = df["strike"].to_numpy(float), df["tau"].to_numpy(float), df["is_call"].to_numpy(bool)
    V = df["mark_price"].to_numpy(float) * F
    df["mark_iv"] = [implied_vol(v, f, k, t, c) for v, f, k, t, c in zip(V, F, K, T, call)]
    df = df[df["mark_iv"].notna()].copy()
    F, K, T = df["index_price"].to_numpy(float), df["strike"].to_numpy(float), df["tau"].to_numpy(float)
    call, sig, s = df["is_call"].to_numpy(bool), df["mark_iv"].to_numpy(float), df["side"].to_numpy(float)
    V = df["mark_price"].to_numpy(float) * F
    vega_vp = black_vega(F, K, T, sig) / 100.0
    delta = black_delta(F, K, T, sig, call)
    df["abs_delta"] = np.abs(delta)
    df["vega_vp"] = vega_vp
    df["notional_usd"] = df["amount"] * F
    df["edge_usd"] = s * (df["price"].to_numpy(float) * F - V)
    df["edge_vp"] = df["edge_usd"] / vega_vp

    t_min = pd.DatetimeIndex(df["time"].dt.floor("min"))
    m = minute[~minute.index.duplicated()].sort_index()

    def at(col: str, when: pd.DatetimeIndex) -> np.ndarray:
        return m[col].reindex(when, method="ffill").to_numpy(float)

    perp0, dvol0 = at("perp", t_min), at("dvol", t_min)
    last = m.index.max()
    for h in horizons:
        th = t_min + pd.Timedelta(minutes=h)
        ok = np.asarray(th <= last)
        perp1, dvol1 = at("perp", th), at("dvol", th)
        F1 = F * perp1 / perp0                        # move the forward with the perpetual
        sig1 = np.maximum(sig + (dvol1 - dvol0) / 100.0, 0.01)
        V1 = black_price(F1, K, T, sig1, call)
        impact = s * (V1 - V)
        impact_h = s * (V1 - V - delta * (F1 - F))
        df[f"mo_{h}m_vp"] = np.where(ok, (df["edge_usd"] - impact) / vega_vp, np.nan)
        df[f"mo_hedged_{h}m_vp"] = np.where(ok, (df["edge_usd"] - impact_h) / vega_vp, np.nan)
    return df


def size_bucket(df: pd.DataFrame) -> pd.Series:
    out = pd.Series("screen: small", index=df.index)
    q = df.loc[~df["block"], "notional_usd"].quantile([0.5, 0.9])
    out[(~df["block"]) & (df["notional_usd"] > q.iloc[0])] = "screen: medium"
    out[(~df["block"]) & (df["notional_usd"] > q.iloc[1])] = "screen: large (top 10%)"
    out[df["block"]] = "block trades"
    return out


def clustered_mean(x: pd.Series, times: pd.Series, weights: pd.Series) -> tuple[float, float]:
    """Vega-weighted mean and its standard error clustered by hour.

    With weights ``amount * vega`` the mean of a vol-point series equals
    ``sum(amount * USD P&L) / sum(amount * vega)``: P&L per unit of vega traded,
    so deep-OTM contracts with tiny vega do not dominate. Clustering by hour
    accounts for trades in the same hour sharing the same market moves.
    """
    ok = x.notna() & weights.notna()
    if ok.sum() < 5:
        return float("nan"), float("nan")
    groups = times[ok].dt.floor("h").astype("int64") // 10**9
    res = sm.WLS(x[ok].to_numpy(float), np.ones(ok.sum()), weights=weights[ok].to_numpy(float)).fit(
        cov_type="cluster", cov_kwds={"groups": groups.to_numpy()})
    return float(res.params[0]), float(res.bse[0])


def summarize_markouts(df: pd.DataFrame, horizons: list[int] = HORIZONS_MIN) -> pd.DataFrame:
    """Edge and hedged markouts by trade-size bucket (combo legs excluded)."""
    d = df[~df["combo"]].copy()
    d["bucket"] = size_bucket(d)
    d["w"] = d["amount"] * d["vega_vp"]
    rows = []
    order = ["screen: small", "screen: medium", "screen: large (top 10%)", "block trades", "all (ex combos)"]
    for name in order:
        g = d if name.startswith("all") else d[d["bucket"] == name]
        if len(g) < 30:  # e.g. block trades in a one-day sample: too few to report
            continue
        row = {"bucket": name, "n_trades": len(g), "median_notional_usd": g["notional_usd"].median()}
        row["edge_vp"], row["edge_se"] = clustered_mean(g["edge_vp"], g["time"], g["w"])
        for h in horizons:
            row[f"hedged_{h}m_vp"], row[f"hedged_{h}m_se"] = clustered_mean(g[f"mo_hedged_{h}m_vp"], g["time"], g["w"])
        rows.append(row)
    return pd.DataFrame(rows)
