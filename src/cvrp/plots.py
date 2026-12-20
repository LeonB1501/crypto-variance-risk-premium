"""Figures (static PNG, one consistent style)."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

COLORS = {"BTC": "#257de0", "ETH": "#f47230"}
ACCENT = "#00b894"
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "figure.dpi": 150, "savefig.dpi": 150, "savefig.bbox": "tight",
    "font.size": 9.5, "axes.titlesize": 10.5, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "axes.labelcolor": INK, "axes.edgecolor": "#bbbbbb", "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "xtick.color": MUTED, "ytick.color": MUTED,
    "legend.frameon": False, "lines.linewidth": 1.4, "font.family": "DejaVu Sans",
})


def _save(fig, path: Path) -> None:
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def implied_vs_realized(panels: dict[str, pd.DataFrame], path: Path) -> None:
    fig, axes = plt.subplots(len(panels), 1, figsize=(9, 5.4), sharex=True)
    for ax, (ccy, p) in zip(axes, panels.items()):
        iv, rv = 100 * p["iv"], 100 * p["rvol_fwd"]
        ax.fill_between(p.index, iv, rv, where=rv > iv, color="#ec4647", alpha=0.18, lw=0,
                        label="Realised > implied (short vol loses)")
        ax.plot(p.index, iv, color=COLORS[ccy], label="DVOL at t (30d implied)")
        ax.plot(p.index, rv, color=INK, lw=1.0, alpha=0.8, label="Realised vol over (t, t+30d]")
        ax.set_ylabel("Annualised vol (%)")
        ax.set_title(f"{ccy}: implied volatility vs subsequent realised volatility")
        ax.legend(loc="upper right", ncol=3, fontsize=8)
    fig.tight_layout()
    _save(fig, path)


def iv_rv_scatter(panels: dict[str, pd.DataFrame], path: Path) -> None:
    fig, axes = plt.subplots(1, len(panels), figsize=(9, 4.2), sharey=True)
    for ax, (ccy, p) in zip(axes, panels.items()):
        x, y = 100 * p["iv"], 100 * p["rvol_fwd"]
        ax.scatter(x, y, s=8, color=COLORS[ccy], alpha=0.35, lw=0)
        lim = [min(x.min(), y.min()) * 0.9, max(x.max(), y.max()) * 1.02]
        ax.plot(lim, lim, color=INK, lw=1, ls="--", label="Realised = implied")
        ax.legend(loc="upper left", fontsize=8)
        share = (p["vrp_var"] > 0).mean()
        ax.set_title(f"{ccy}: implied above realised on {share:.0%} of days")
        ax.set_xlabel("DVOL at t (%)")
        ax.set_xlim(lim), ax.set_ylim(lim)
    axes[0].set_ylabel("Realised vol over next 30 days (%)")
    fig.tight_layout()
    _save(fig, path)


def regime_bars(regimes: dict[str, pd.DataFrame], path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7, 3.8))
    labels = regimes[next(iter(regimes))]["regime"].astype(str).tolist()
    x = np.arange(len(labels))
    w = 0.38
    for i, (ccy, r) in enumerate(regimes.items()):
        se = r["mean_vp"] / r["nw_t"]
        xs = x + (i - 0.5) * w
        ax.bar(xs, r["mean_vp"], width=w - 0.03, color=COLORS[ccy], label=ccy)
        ax.errorbar(xs, r["mean_vp"], yerr=1.96 * se, fmt="none", ecolor=INK, capsize=3, lw=1)
    ax.axhline(0, color=INK, lw=0.8)
    ticks = [f"{lab}\n" + " | ".join(f"{c} {r['iv_range_pct'].iloc[i]}%" for c, r in regimes.items())
             for i, lab in enumerate(labels)]
    ax.set_xticks(x, ticks, fontsize=8.5)
    ax.set_ylabel("Mean short var-swap P&L (vol pts)")
    ax.set_title("Variance risk premium by implied-vol regime at inception (95% Newey-West CI)")
    ax.legend()
    ax.margins(y=0.15)
    fig.tight_layout()
    _save(fig, path)


def hedged_distributions(trades: dict[str, pd.DataFrame], ccy: str, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.5, 4))
    palette = [COLORS["BTC"], ACCENT, COLORS["ETH"]]
    hedged = {k: v for k, v in trades.items() if k != "Unhedged"}
    allx = pd.concat([t["total_vp"] for t in hedged.values()])
    bins = np.linspace(allx.quantile(0.005), allx.quantile(0.995), 80)
    for (label, t), c in zip(hedged.items(), palette):
        x = t["total_vp"]
        ax.hist(x, bins=bins, histtype="step", lw=1.6, color=c, density=True,
                label=f"Hedged every {label}: mean {x.mean():+.1f}, sd {x.std():.1f}, 5% CVaR {x[x <= x.quantile(.05)].mean():.0f}")
    if "Unhedged" in trades:
        u = trades["Unhedged"]["total_vp"]
        ax.plot([], [], " ", label=f"Unhedged (not drawn): mean {u.mean():+.1f}, sd {u.std():.1f}")
    ax.axvline(0, color=INK, lw=0.8)
    ax.set_xlabel("P&L of short 30d ATM straddle, net of costs (vol points of initial vega; central 99% shown)")
    ax.set_ylabel("Density")
    ax.set_title(f"{ccy}: distribution of hedged short-straddle P&L by rebalancing interval")
    ax.legend(loc="upper left", fontsize=8)
    fig.tight_layout()
    _save(fig, path)


def frequency_tradeoff(freq_tables: dict[str, pd.DataFrame], path: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 3.6))
    for ccy, t in freq_tables.items():
        t = t[t["strategy"] != "Unhedged"]
        hrs = t["strategy"].str.rstrip("h").astype(int)
        kw = dict(color=COLORS[ccy], marker="o", ms=4, label=ccy)
        axes[0].plot(hrs, t["std_vp"], **kw)
        axes[0].plot(hrs, t["dk_noise_vp"], color=COLORS[ccy], ls="--", lw=1,
                     label=f"{ccy} discretisation noise only (Derman 1999)")
        axes[1].plot(hrs, t["perp_fees_bps"], **kw)
        axes[2].plot(hrs, t["mean_vp"], **kw)
    titles = ["P&L std dev (vol pts)", "Perpetual hedge fees (bp of notional)", "Mean net P&L (vol pts)"]
    for ax, title in zip(axes, titles):
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 2, 4, 8, 12, 24], ["1h", "2h", "4h", "8h", "12h", "24h"])
        ax.set_title(title, fontsize=9.5)
        ax.set_xlabel("Rebalancing interval")
    axes[2].axhline(0, color=INK, lw=0.8)
    axes[0].set_ylim(bottom=0)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.suptitle("Delta-hedging frequency trade-off: noise vs costs", x=0.01, ha="left", fontweight="bold")
    fig.tight_layout()
    fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 0.0), ncol=4, fontsize=8)
    _save(fig, path)


def breakeven(curves: dict[str, pd.DataFrame], measured: dict[str, float], path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7, 3.8))
    for ccy, c in curves.items():
        ax.plot(c["haircut"], c["mean_vp"], color=COLORS[ccy], marker="o", ms=3, label=ccy)
        ax.axvline(measured[ccy], color=COLORS[ccy], ls=":", lw=1.2)
        ax.text(measured[ccy], c["mean_vp"].max(),
                f" {ccy} measured\n haircut", color=COLORS[ccy], fontsize=7.5, va="top")
    ax.axhline(0, color=INK, lw=0.8)
    ax.set_xlabel("Vol haircut at sale: DVOL minus volatility actually received (vol pts)")
    ax.set_ylabel("Mean net P&L (vol pts)")
    ax.set_title("How much edge is left after selling below DVOL (daily hedge, all costs)")
    ax.legend()
    fig.tight_layout()
    _save(fig, path)


def trade_pnl_timeline(trades: dict[str, pd.DataFrame], path: Path) -> None:
    fig, ax = plt.subplots(figsize=(9, 3.4))
    for ccy, t in trades.items():
        ax.plot(t.index, t["total_vp"].rolling(30, min_periods=1).mean(), color=COLORS[ccy], label=ccy)
    ax.axhline(0, color=INK, lw=0.8)
    ax.set_ylabel("Vol pts (30-day avg by start date)")
    ax.set_title("Net P&L of daily-hedged short straddles by inception date")
    ax.legend()
    fig.tight_layout()
    _save(fig, path)


def live_smiles(snap: pd.DataFrame, ccy: str, dvol: float, recon: float, atm: float, path: Path) -> None:
    taus = snap.groupby("expiry")["tau"].first()
    picks = [taus.index[np.argmin(np.abs(taus.values - d / 365))] for d in (7, 30, 90)]
    fig, ax = plt.subplots(figsize=(7.5, 4))
    palette = [ACCENT, COLORS["BTC"], COLORS["ETH"]]
    for exp, c in zip(picks, palette):
        g = snap[(snap["expiry"] == exp)].copy()
        g["x"] = np.log(g["strike"] / g["forward"])
        otm = g[((g["kind"] == "call") & (g["x"] >= 0)) | ((g["kind"] == "put") & (g["x"] < 0))]
        otm = otm[otm["x"].between(-0.6, 0.6)].sort_values("x")
        q = otm.dropna(subset=["bid_iv", "ask_iv"])
        days = taus[exp] * 365
        ax.fill_between(q["x"], q["bid_iv"], q["ask_iv"], color=c, alpha=0.18, lw=0)
        ax.plot(otm["x"], otm["mark_iv"], color=c, label=f"{exp:%d %b %Y} ({days:.0f}d): mark, bid-ask band")
    ax.set_xlabel("Log-moneyness ln(K/F)")
    ax.set_ylabel("Implied vol (%)")
    t0 = snap["snapshot_time"].iloc[0]
    ax.set_title(f"{ccy} smiles, Deribit snapshot {pd.Timestamp(t0):%Y-%m-%d %H:%M} UTC")
    ax.text(0.99, 0.97, f"DVOL {dvol:.1f}  |  rebuilt from quotes {recon:.1f}  |  30d ATM {atm:.1f}",
            transform=ax.transAxes, ha="right", va="top", fontsize=8, color=INK)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=3, fontsize=7.5)
    fig.tight_layout()
    _save(fig, path)


def hedging_frontier(frontiers: dict[str, pd.DataFrame], path: Path) -> None:
    """P&L dispersion vs perpetual fees for fixed-interval, fixed-band and Whalley-Wilmott hedging."""
    fig, axes = plt.subplots(1, len(frontiers), figsize=(4.2 * len(frontiers), 4))
    styles = {"Fixed interval": (COLORS["BTC"], "o"), "Fixed delta band": (COLORS["ETH"], "s"),
              "Whalley-Wilmott band": (ACCENT, "^")}
    for ax, (ccy, f) in zip(axes, frontiers.items()):
        for fam, (c, mk) in styles.items():
            g = f[f["family"] == fam].sort_values("perp_fees_bps")
            ax.plot(g["perp_fees_bps"], g["std_vp"], color=c, marker=mk, ms=4.5, label=fam)
            for _, r in g.iterrows():
                ax.annotate(r["param"], (r["perp_fees_bps"], r["std_vp"]), textcoords="offset points",
                            xytext=(4, 3), fontsize=6.5, color=MUTED)
        ax.set_xlabel("Perpetual hedge fees per trade (bp of notional)")
        ax.set_title(ccy, fontsize=9.5)
    axes[0].set_ylabel("Std dev of net P&L (vol pts)")
    axes[0].legend(fontsize=8)
    fig.suptitle("Hedging risk vs hedging cost: fixed intervals, fixed delta bands, Whalley-Wilmott bands",
                 x=0.01, ha="left", fontweight="bold")
    fig.tight_layout()
    _save(fig, path)


def markout_curves(summaries: dict[str, pd.DataFrame], horizons: list[int], path: Path) -> None:
    """Delta-hedged markouts (vega-weighted) by trade-size bucket, with 95% clustered CIs."""
    fig, axes = plt.subplots(1, len(summaries), figsize=(10, 4), sharey=True)
    palette = {"screen: small": COLORS["BTC"], "screen: medium": ACCENT,
               "screen: large (top 10%)": COLORS["ETH"]}
    xs = [0] + list(range(1, len(horizons) + 1))
    for ax, (ccy, s) in zip(axes, summaries.items()):
        for _, r in s.iterrows():
            if r["bucket"] not in palette:
                continue
            y = np.array([r["edge_vp"]] + [r[f"hedged_{h}m_vp"] for h in horizons])
            se = np.array([r["edge_se"]] + [r[f"hedged_{h}m_se"] for h in horizons])
            c = palette[r["bucket"]]
            ax.plot(xs, y, color=c, marker="o", ms=4, label=f"{r['bucket']} (n={int(r['n_trades'])})")
            ax.fill_between(xs, y - 1.96 * se, y + 1.96 * se, color=c, alpha=0.12, lw=0)
        ax.axhline(0, color=INK, lw=0.8)
        ax.set_xticks(xs, ["at fill"] + [f"{h}m" if h < 60 else f"{h // 60}h" for h in horizons])
        ax.set_xlabel("Horizon after the trade")
        ax.set_title(f"{ccy}: passive side's edge vs mark, delta-hedged")
        ax.legend(fontsize=7.5, loc="lower left")
    axes[0].set_ylabel("Vol pts per unit vega traded")
    fig.tight_layout()
    _save(fig, path)
