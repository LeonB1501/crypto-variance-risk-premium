"""Reproduce every table and figure: ``python scripts/run_all.py [--refresh]``.

1. Download (or load cached) hourly Deribit index, funding and DVOL data, plus a
   live option snapshot.
2. Validate DVOL against a model-free reconstruction from the snapshot; check
   put-call parity; measure the DVOL-ATM gap and ATM half-spread.
3. Variance risk premium statistics (theoretical, frictionless benchmark).
4. Extension: discretely delta-hedged short straddles across rebalancing
   frequencies with fees and funding, plus a break-even haircut analysis.
5. Extension: fixed delta bands and Whalley-Wilmott bands vs fixed intervals.
6. Extension: markouts of recent Deribit option trades (spread vs adverse selection).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from cvrp import plots
from cvrp.data import load_history, load_snapshot
from cvrp.hedging import HedgeConfig, funding_exposure, simulate_short_straddles, summarize_trades
from cvrp.markouts import HORIZONS_MIN, compute_markouts, load_trades, summarize_markouts
from cvrp.surface import add_quote_ivs, atm_30d_vol, atm_half_spread_vol, parity_check, reconstruct_dvol
from cvrp.vrp import build_daily_panel, by_regime, by_year, forecast_regression, summarize_vrp

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FIGS = RESULTS / "figures"
START, END = "2021-03-24", "2026-12-20"
CURRENCIES = ["BTC", "ETH"]
FREQUENCIES = [None, 24, 12, 8, 4, 2, 1]
HAIRCUTS = np.arange(0, 16, 1.0)
DELTA_BANDS = [0.02, 0.05, 0.1, 0.2, 0.3]
WW_RISK_AVERSION = [1, 3, 10, 30, 100]


def main(refresh: bool, refresh_snapshot: bool, refresh_trades: bool, haircut_override: dict[str, float]) -> None:
    FIGS.mkdir(parents=True, exist_ok=True)
    summary: dict = {"sample": {"start": START, "end": END}}
    panels, regimes, freq_tables, curves, measured, daily_trades = {}, {}, {}, {}, {}, {}
    frontiers, markout_tables = {}, {}
    md: list[str] = []

    for ccy in CURRENCIES:
        hourly = load_history(ccy, START, END, refresh=refresh)
        snap, dvol_now = load_snapshot(ccy, refresh=refresh_snapshot)
        snap = add_quote_ivs(snap)

        # --- validation on the live surface ---------------------------------
        recon = reconstruct_dvol(snap)
        atm = atm_30d_vol(snap)
        half_spread = atm_half_spread_vol(snap)
        haircut = haircut_override.get(ccy, (dvol_now - atm) + half_spread)
        measured[ccy] = haircut
        summary[f"{ccy}_snapshot"] = {
            "time": str(snap["snapshot_time"].iloc[0]), "dvol": dvol_now, **recon,
            "dvol_minus_recon": dvol_now - recon["model_free_30d_vol"],
            "atm_30d_vol": atm, "dvol_minus_atm": dvol_now - atm,
            "atm_half_spread_vol_pts": half_spread, "baseline_haircut_vol_pts": haircut,
            "parity": parity_check(snap),
        }
        plots.live_smiles(snap, ccy, dvol_now, recon["model_free_30d_vol"], atm, FIGS / f"{ccy.lower()}_live_smiles.png")

        # --- variance risk premium (theoretical benchmark) -------------------
        panel = build_daily_panel(hourly)
        panels[ccy] = panel
        summary[f"{ccy}_vrp"] = summarize_vrp(panel)
        regimes[ccy] = by_regime(panel)
        reg = forecast_regression(panel)
        yearly = by_year(panel)
        md += [f"### {ccy}: VRP by IV regime\n", regimes[ccy].round(2).to_markdown(index=False), "",
               f"### {ccy}: forecasting regressions (RVol_fwd on IV / trailing RV, HAC SE)\n",
               reg.round(3).to_markdown(index=False), "",
               f"### {ccy}: by calendar year\n", yearly.round(2).to_markdown(), ""]
        summary[f"{ccy}_forecast_regression"] = reg.to_dict(orient="records")

        # --- extension: hedged short straddles ------------------------------
        rows, dists = [], {}
        for h in FREQUENCIES:
            cfg = HedgeConfig(rebalance_hours=h, vol_haircut=haircut)
            tr = simulate_short_straddles(hourly, cfg)
            gross = simulate_short_straddles(hourly, HedgeConfig(rebalance_hours=h, vol_haircut=haircut, perp_taker_fee=0,
                                                                 option_fee=0, delivery_fee=0, include_funding=False))
            row = summarize_trades(tr, cfg.label)
            row["mean_vp_before_costs"] = float(gross["total_vp"].mean())
            # Derman 1999 discretisation noise sqrt(pi/4) * sigma * Vega / sqrt(N), in vol points of vega
            row["dk_noise_vp"] = (float(np.sqrt(np.pi / 4) * 100 * tr["sigma_sold"].mean() / np.sqrt(720 / h))
                                  if h else float("nan"))
            rows.append(row)
            if h in (None, 24, 4, 1):
                dists[cfg.label] = tr
            if h == 24:
                daily_trades[ccy] = tr
        freq_tables[ccy] = pd.DataFrame(rows)
        summary[f"{ccy}_hedging"] = freq_tables[ccy].to_dict(orient="records")
        # frictionless reference: sold at DVOL, no fees, no funding, daily hedge
        ref = simulate_short_straddles(hourly, HedgeConfig(rebalance_hours=24, perp_taker_fee=0, option_fee=0,
                                                           delivery_fee=0, include_funding=False))
        summary[f"{ccy}_funding"] = funding_exposure(hourly)
        summary[f"{ccy}_straddle_frictionless_24h"] = summarize_trades(ref, "24h frictionless at DVOL")
        plots.hedged_distributions(dists, ccy, FIGS / f"{ccy.lower()}_hedged_pnl_distribution.png")

        # --- extension: no-trade bands vs fixed intervals --------------------
        f_rows = [{**r, "family": "Fixed interval", "param": r["strategy"]}
                  for r in rows if r["strategy"] != "Unhedged"]
        for b in DELTA_BANDS:
            tr = simulate_short_straddles(hourly, HedgeConfig(delta_band=b, vol_haircut=haircut))
            f_rows.append({**summarize_trades(tr, f"band {b:g}"), "family": "Fixed delta band", "param": f"{b:g}"})
        for g in WW_RISK_AVERSION:
            tr = simulate_short_straddles(hourly, HedgeConfig(ww_risk_aversion=g, vol_haircut=haircut))
            f_rows.append({**summarize_trades(tr, f"WW {g:g}"), "family": "Whalley-Wilmott band", "param": f"{g:g}"})
        frontiers[ccy] = pd.DataFrame(f_rows)
        summary[f"{ccy}_hedging_bands"] = [r for r in f_rows if r["family"] != "Fixed interval"]
        cols = ["family", "param", "mean_vp", "nw_t", "std_vp", "std_vp_ex_2021q2", "cvar05_vp",
                "perp_fees_bps", "mean_rebalances"]
        md += [f"### {ccy}: fixed intervals vs no-trade bands (hourly checks; haircut {haircut:.1f} vol pts)\n",
               frontiers[ccy][cols].round(2).to_markdown(index=False), ""]

        # --- extension: markouts of recent trades ----------------------------
        trades, minute = load_trades(ccy, refresh=refresh_trades or not (ROOT / "data" / f"{ccy.lower()}_option_trades.csv.gz").exists())
        mk = compute_markouts(trades, minute)
        markout_tables[ccy] = summarize_markouts(mk)
        summary[f"{ccy}_markouts"] = {
            "window_start": str(mk["time"].min()), "window_end": str(mk["time"].max()),
            "n_trades_raw": int(len(trades)), "n_trades_used": int(len(mk)),
            "table": markout_tables[ccy].to_dict(orient="records")}
        mcols = ["bucket", "n_trades", "median_notional_usd", "edge_vp", "edge_se"] + \
                [c for h in HORIZONS_MIN for c in (f"hedged_{h}m_vp", f"hedged_{h}m_se")]
        md += [f"### {ccy}: markouts of option trades {mk['time'].min():%Y-%m-%d %H:%M} to "
               f"{mk['time'].max():%Y-%m-%d %H:%M} UTC (vega-weighted, vol pts, SE clustered by hour)\n",
               markout_tables[ccy][mcols].round(2).to_markdown(index=False), ""]

        c_rows = []
        for hc in HAIRCUTS:
            tr = simulate_short_straddles(hourly, HedgeConfig(rebalance_hours=24, vol_haircut=hc))
            c_rows.append({"haircut": hc, "mean_vp": tr["total_vp"].mean(), "mean_bps": tr["total_bps"].mean()})
        curves[ccy] = pd.DataFrame(c_rows)
        c = curves[ccy]
        summary[f"{ccy}_breakeven_haircut_vol_pts"] = float(np.interp(0.0, -c["mean_vp"], c["haircut"]))
        md += [f"### {ccy}: hedged short 30d ATM straddle (haircut {haircut:.1f} vol pts, all costs)\n",
               freq_tables[ccy].round(2).to_markdown(index=False), ""]

    plots.implied_vs_realized(panels, FIGS / "implied_vs_realized.png")
    plots.iv_rv_scatter(panels, FIGS / "iv_vs_realized_scatter.png")
    plots.regime_bars(regimes, FIGS / "vrp_by_regime.png")
    plots.frequency_tradeoff(freq_tables, FIGS / "hedging_frequency_tradeoff.png")
    plots.breakeven(curves, measured, FIGS / "breakeven_haircut.png")
    plots.trade_pnl_timeline(daily_trades, FIGS / "hedged_pnl_timeline.png")
    eth = frontiers["ETH"]
    frontier_panels = {**frontiers, "ETH excl. Apr-Jun 2021 starts": eth.assign(std_vp=eth["std_vp_ex_2021q2"])}
    plots.hedging_frontier(frontier_panels, FIGS / "hedging_band_frontier.png")
    plots.markout_curves(markout_tables, HORIZONS_MIN, FIGS / "trade_markouts.png")

    for ccy in CURRENCIES:
        freq_tables[ccy].assign(currency=ccy).to_csv(RESULTS / f"{ccy.lower()}_hedging_frequency.csv", index=False)
        regimes[ccy].to_csv(RESULTS / f"{ccy.lower()}_vrp_by_regime.csv", index=False)
        panels[ccy].to_csv(ROOT / "data" / f"{ccy.lower()}_daily_vrp_panel.csv.gz")  # derived from Deribit data: not committed
        worst = panels[ccy].sort_values("varswap_pnl_vp")
        # keep non-overlapping worst windows
        picked = []
        for t in worst.index:
            if all(abs((t - p).days) > 30 for p in picked):
                picked.append(t)
        summary[f"{ccy}_worst_windows"] = [
            {"start": str(t.date()), "iv_pct": 100 * panels[ccy].at[t, "iv"],
             "rvol_pct": 100 * panels[ccy].at[t, "rvol_fwd"], "pnl_vp": panels[ccy].at[t, "varswap_pnl_vp"]}
            for t in picked[:5]]

    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    (RESULTS / "tables.md").write_text("\n".join(md))
    print(json.dumps(summary, indent=2, default=float))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refresh", action="store_true", help="re-download the hourly history")
    ap.add_argument("--refresh-snapshot", action="store_true", help="take a new live option snapshot")
    ap.add_argument("--refresh-trades", action="store_true",
                    help="append the latest ~24h of public option trades to the local cache")
    ap.add_argument("--haircuts", default="",
                    help="override the snapshot-measured vol haircuts, e.g. BTC=3.30,ETH=6.16 "
                         "(a new clone takes a new snapshot, so this pins the published tables)")
    args = ap.parse_args()
    override = {k: float(v) for k, v in (kv.split("=") for kv in args.haircuts.split(",") if kv)}
    main(args.refresh, args.refresh_snapshot, args.refresh_trades, override)
