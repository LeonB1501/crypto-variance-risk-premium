"""Deribit public market data (no API key required).

Three data sets are used:

* ``DVOL``: Deribit's 30-day implied volatility index, a model-free (VIX-style)
  implied volatility computed from the full strike range of BTC / ETH options.
* Hourly index prices and perpetual funding rates, taken from
  ``public/get_funding_rate_history`` (each record carries the spot index price
  and the funding accrued over the previous hour).
* A live snapshot of every listed option (bid, ask, mark IV, forward), used to
  validate DVOL, check put-call parity and measure quoting costs.

Raw responses are cached as gzipped CSV under ``data/`` so the analysis can be
re-run offline. The cache is not committed: Deribit market data is fetched by
the user from the public API.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://www.deribit.com/api/v2/public"
DATA_DIR = Path(__file__).resolve().parents[2] / "data"
HOUR_MS = 3_600_000

_MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1)}


def _get(method: str, retries: int = 5, **params) -> dict | list:
    """GET a public Deribit endpoint with simple retry / back-off."""
    url = f"{BASE_URL}/{method}"
    for attempt in range(retries):
        try:
            resp = requests.get(url, params=params, timeout=30)
            if resp.status_code == 429:
                raise requests.HTTPError("rate limited")
            resp.raise_for_status()
            payload = resp.json()
            if "error" in payload:
                raise RuntimeError(f"Deribit error on {method}: {payload['error']}")
            return payload["result"]
        except (requests.RequestException, ValueError):
            if attempt == retries - 1:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError("unreachable")


def _to_ms(ts: str | pd.Timestamp) -> int:
    return int(pd.Timestamp(ts, tz="UTC").timestamp() * 1000)


def fetch_dvol(currency: str, start: str, end: str) -> pd.Series:
    """Hourly DVOL closes (in vol points), indexed by candle *close* time (UTC).

    The API returns ``[open_time, open, high, low, close]`` candles in pages of
    1000 and pages backwards through a ``continuation`` cursor. Labelling each
    value by its close time (open + 1h) means a value at time t is observable
    at t, which is what the no-look-ahead alignment in :mod:`cvrp.vrp` assumes.
    """
    start_ms, end_ms = _to_ms(start), _to_ms(end)
    rows: list[list[float]] = []
    cursor = end_ms
    while cursor and cursor > start_ms:
        res = _get("get_volatility_index_data", currency=currency,
                   start_timestamp=start_ms, end_timestamp=cursor, resolution=3600)
        rows.extend(res["data"])
        cursor = res.get("continuation")
    df = pd.DataFrame(rows, columns=["open_time", "open", "high", "low", "close"])
    df = df.drop_duplicates("open_time").sort_values("open_time")
    idx = pd.to_datetime(df["open_time"] + HOUR_MS, unit="ms", utc=True)
    return pd.Series(df["close"].to_numpy(float), index=idx, name="dvol")


def fetch_index_and_funding(currency: str, start: str, end: str,
                            chunk_days: int = 20) -> pd.DataFrame:
    """Hourly spot index price and 1h perpetual funding rate.

    ``interest_1h`` is the funding accrued over the hour ending at the record's
    timestamp; a long perpetual position pays ``interest_1h * notional`` when it
    is positive.
    """
    start_ms, end_ms = _to_ms(start), _to_ms(end)
    step = chunk_days * 24 * HOUR_MS
    rows: list[dict] = []
    for lo in range(start_ms, end_ms, step):
        hi = min(lo + step, end_ms)
        rows.extend(_get("get_funding_rate_history", instrument_name=f"{currency}-PERPETUAL",
                         start_timestamp=lo, end_timestamp=hi))
    df = pd.DataFrame(rows).drop_duplicates("timestamp").sort_values("timestamp")
    df.index = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    out = df[["index_price", "interest_1h"]].rename(columns={"index_price": "spot", "interest_1h": "funding_1h"})
    return out.asfreq("1h")  # expose any gaps as NaN rather than silently skipping them


def parse_expiry(instrument_name: str) -> pd.Timestamp:
    """Expiry of a Deribit option, e.g. ``BTC-26MAR27-82000-C`` -> 2027-03-26 08:00 UTC."""
    code = instrument_name.split("-")[1]
    m = re.fullmatch(r"(\d{1,2})([A-Z]{3})(\d{2})", code)
    if m is None:
        raise ValueError(f"cannot parse expiry from {instrument_name}")
    day, mon, yr = int(m.group(1)), _MONTHS[m.group(2)], 2000 + int(m.group(3))
    return pd.Timestamp(datetime(yr, mon, day, 8, tzinfo=timezone.utc))


def fetch_option_snapshot(currency: str) -> pd.DataFrame:
    """All listed options with bid/ask (in coin), mark IV and forward price.

    Deribit options are *inverse*: premium and settlement are in the coin. The
    USD value of a quote is ``price_in_coin * forward``; Deribit's mark IV is the
    Black-76 volatility of that USD value.
    """
    res = _get("get_book_summary_by_currency", currency=currency, kind="option")
    df = pd.DataFrame(res)
    now = pd.Timestamp(df["creation_timestamp"].max(), unit="ms", tz="UTC")
    parts = df["instrument_name"].str.split("-", expand=True)
    df["strike"] = parts[2].astype(float)
    df["kind"] = parts[3].map({"C": "call", "P": "put"})
    df["expiry"] = df["instrument_name"].map(parse_expiry)
    df["tau"] = (df["expiry"] - now).dt.total_seconds() / (365 * 24 * 3600)
    df["forward"] = df["underlying_price"]
    df["snapshot_time"] = now
    cols = ["instrument_name", "snapshot_time", "expiry", "tau", "kind", "strike", "forward",
            "bid_price", "ask_price", "mark_price", "mark_iv", "bid_iv", "ask_iv", "open_interest"]
    for c in ("bid_iv", "ask_iv"):  # not returned by this endpoint; filled later from prices
        if c not in df:
            df[c] = float("nan")
    return df[cols].sort_values(["expiry", "kind", "strike"]).reset_index(drop=True)


def latest_dvol(currency: str) -> float:
    now = int(time.time() * 1000)
    res = _get("get_volatility_index_data", currency=currency,
               start_timestamp=now - 120_000, end_timestamp=now, resolution=1)
    return float(res["data"][-1][4])


def load_history(currency: str, start: str, end: str, refresh: bool = False) -> pd.DataFrame:
    """Hourly panel ``[spot, funding_1h, dvol]`` with on-disk caching."""
    DATA_DIR.mkdir(exist_ok=True)
    path = DATA_DIR / f"{currency.lower()}_hourly_{start[:10]}_{end[:10]}.csv.gz"
    if path.exists() and not refresh:
        return pd.read_csv(path, index_col=0, parse_dates=[0])
    px = fetch_index_and_funding(currency, start, end)
    dvol = fetch_dvol(currency, start, end)
    panel = px.join(dvol, how="left")
    panel.to_csv(path)
    return panel


def load_snapshot(currency: str, refresh: bool = False) -> tuple[pd.DataFrame, float]:
    """Option snapshot and the DVOL value observed at the same time (cached)."""
    DATA_DIR.mkdir(exist_ok=True)
    path = DATA_DIR / f"{currency.lower()}_option_snapshot.csv.gz"
    if path.exists() and not refresh:
        snap = pd.read_csv(path, parse_dates=["snapshot_time", "expiry"])
        return snap, float(snap["dvol_at_snapshot"].iloc[0])
    snap = fetch_option_snapshot(currency)
    dvol_now = latest_dvol(currency)
    snap["dvol_at_snapshot"] = dvol_now
    snap.to_csv(path, index=False)
    return snap, dvol_now
