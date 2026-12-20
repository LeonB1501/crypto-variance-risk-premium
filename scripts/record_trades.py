"""Grow the local sample of Deribit option trades: ``python scripts/record_trades.py``.

Deribit's public API only serves about the last 24-30 hours of trades. Running
this at least once a day appends the new trades (deduplicated on trade id) to
``data/<ccy>_option_trades.csv.gz``; ``scripts/run_all.py`` then computes
markouts on the whole accumulated sample.
"""

import pandas as pd

from cvrp.markouts import load_trades

for ccy in ("BTC", "ETH"):
    trades, _ = load_trades(ccy, refresh=True)
    t = pd.to_datetime(trades["timestamp"], unit="ms", utc=True)
    gaps = t.sort_values().diff().max()
    print(f"{ccy}: {len(trades):,} trades from {t.min():%Y-%m-%d %H:%M} to {t.max():%Y-%m-%d %H:%M} UTC "
          f"(largest gap between trades: {gaps})")
