# Crypto variance risk premium on Deribit

BTC and ETH options on Deribit, 2021–2026. Is implied volatility too high, and how much of the difference does a hedged options book actually keep?

The study compares Deribit's 30-day implied volatility index (DVOL) with the volatility that subsequently realised. It then runs the trade a desk would put on: sell 30-day straddles, hedge delta in the perpetual, and pay spreads, fees and funding. Two further tests look at when to re-hedge, and at what market makers keep on real fills.

<p align="center"><img src="results/figures/implied_vs_realized.png" width="88%"></p>

## Summary

| | BTC | ETH |
|---|---:|---:|
| Sample (daily, 00:00 UTC) | 2021-04-24 → 2026-11-20, 2,037 days | same |
| Mean DVOL / mean subsequent 30d realised vol | 59.0% / 51.7% | 73.1% / 67.9% |
| Days with implied > realised | 73% | 66% |
| Short 30d variance swap at DVOL, mean P&L in vol pts [Newey-West t] | +5.2 [3.6] | +2.5 [1.2] |
| 5th percentile / worst (vol pts) | −22.5 / −76.5 | −33.9 / −158.5 |
| Short ATM straddle sold at DVOL, daily hedge, no costs [t] | +9.7 [6.4] | +6.1 [2.9] |
| Same, sold at the measured ATM bid, with fees and funding, 8h hedge [t] | +5.5 [4.0] | +1.0 [0.5] |
| Break-even discount to DVOL at sale (daily hedge, all costs) | 7.7 vol pts | 4.1 vol pts |
| Discount measured on the live surface (DVOL − ATM IV + half-spread) | 3.3 vol pts | 6.2 vol pts |

1. BTC implied vol exceeded realised vol on 73% of days, and the short variance swap earned +5.2 vol pts per month (t = 3.6). ETH's median outcome is also positive, but crashes such as May 2021 (implied 89%, realised 190%) pull its mean to zero.
2. The premium comes from high-vol periods. In the top third of DVOL readings, BTC earned +11.6 vol pts; in the bottom third (DVOL below 48%), nothing. A regression of realised on implied vol has a slope of 0.62 (s.e. 0.08).
3. Options are sold below DVOL. The ATM options a desk actually sells trade 2.9 (BTC) and 5.6 (ETH) vol pts under the index, because DVOL also prices the wings. BTC stays profitable up to a 7.7-point discount. ETH's break-even, 4.1, is below the discount it actually faces.
4. Perpetual funding costs about 24 bp of notional per trade, roughly 1 vol pt and as much as the daily hedging fees, even though the average hedge delta is +0.04. The hedge is long perps after rallies, which is when funding is high (correlation 0.24).
5. Hedging more often than every 8 hours barely reduces risk. Going from 8h to 1h cuts the BTC P&L standard deviation from 15.6 to 14.5 vol pts and adds 41 bp of fees.
6. Hedging on a band beats hedging on a clock. The Whalley–Wilmott band reaches a 15.4 vol-pt standard deviation for 22 bp of fees, against 15.6 for 29 bp at 8h. ETH is the exception during the May 2021 crash, where frequent re-hedging lost money on the whipsaw.
7. On about 4,700 real Deribit fills over one day, the passive side earned 0.40 (BTC) and 0.32 (ETH) vol pts per unit vega against the mark price. BTC kept most of it for 15 minutes; large ETH trades gave back more than half (0.43 → 0.16). One day is not enough to call this a result.

## Background

The variance risk premium is the gap between the variance priced into options and the variance that follows. Carr & Wu (2009) measure it as the payoff of a short variance swap. Bakshi & Kapadia (2003) show the same premium in the P&L of delta-hedged options, which earn implied variance and pay realised variance. Alexander & Imeraj (2021) built a VIX-style Bitcoin index from Deribit quotes and found a large, time-varying premium. Deribit now publishes that index as DVOL.

This repository reproduces the Carr & Wu measurement on BTC and ETH and checks DVOL against live option quotes. It adds three extensions: a hedged short-straddle backtest with real costs, a comparison of hedging rules (Whalley & Wilmott, 1997), and a markout study of real trades (Huang & Stoll, 1997).

## Method

**Implied and realised variance.** DVOL is in vol points; $S_h$ is the hourly index price.

$$
IV_t^2 = \left(\frac{\mathrm{DVOL}_t}{100}\right)^2,
\qquad
RV_{t,t+30} = \frac{8760}{720}\sum_{h=1}^{720} r_{t+h}^2,
\qquad r_h = \ln\frac{S_h}{S_{h-1}} .
$$

Crypto trades around the clock, so the year has 365 × 24 hours, as in DVOL. $RV_{t,t+30}$ uses only returns after $t$; a test checks this.

**Variance swap P&L**, in vol points:

$$
\Pi^{\text{var}}_t = 100 \cdot \frac{IV_t^2 - RV_{t,t+30}}{2\,IV_t}.
$$

Daily observations overlap by 29 of 30 days, so t-statistics use Newey-West errors with 30 lags.

**Model-free implied variance.** DVOL follows the CBOE VIX method (Demeterfi et al., 1999). It sums out-of-the-money option prices $Q(K_i)$ over all strikes and interpolates to 30 days:

$$
\sigma^2_T = \frac{2}{T}\sum_i \frac{\Delta K_i}{K_i^2}\,Q(K_i) - \frac{1}{T}\left(\frac{F}{K_0}-1\right)^2 .
$$

Deribit options are inverse: they are quoted and settled in BTC or ETH. The USD value of a quote is $p_{\text{coin}} \cdot F$, and put-call parity is $C_{\text{coin}} - P_{\text{coin}} = (F-K)/F$.

**Hedged short straddle.** Each day, sell a 30-day ATM straddle at $\sigma = IV_t - \text{discount}$. Hold $q_j = 2N(d_{1,j})-1$ perpetuals (Black-76 delta at the sale vol) and settle at expiry:

$$
\Pi = V_0 - |S_T-K| + \sum_j q_j (S_{j+1}-S_j) - \sum_j q_j S_j f_{j+1} - \text{fees}
\;\approx\; \sum_j \tfrac12 \Gamma_j S_j^2 \left(\sigma^2 \Delta t - r_{j+1}^2\right) - \text{costs}.
$$

$f$ is the hourly funding rate. With $N$ rebalances and realised vol equal to implied, the hedging error has standard deviation of about $\sqrt{\pi/4}\,\sigma\,\mathcal{V}/\sqrt N$, where $\mathcal{V}$ is vega (Derman, 1999); the simulation matches this within 15% on simulated paths. P&L is in vol points of initial vega; one vol point is about 23 bp of notional.

**Hedging bands.** Check the hedge every hour and trade only when it drifts outside a band around the target delta. A fixed band re-hedges fully once $|\Delta - q| > b$. The Whalley–Wilmott band trades to the band edge and has half-width

$$
H = \left(\frac{3}{2}\,\frac{\lambda\, S\, \Gamma^2}{\gamma}\right)^{1/3},
$$

where $\lambda$ is the proportional cost and $\gamma = \gamma'/S_0$ the risk aversion.

**Markouts.** For a trade at price $P$, with $s = +1$ if the taker bought and Deribit's mark $V_t$ as fair value:

$$
\text{edge} = s\,(P - V_t), \qquad
\text{markout}(\tau) = \text{edge} - s\big(V_{t+\tau} - V_t - \Delta_t (F_{t+\tau} - F_t)\big).
$$

$V_{t+\tau}$ reprices the option at the new forward, with its IV moved by the change in DVOL and expiry held fixed. Averages are weighted by vega traded; standard errors are clustered by hour.

### Assumptions

| | |
|---|---|
| Data | Deribit public API, no key: hourly DVOL, hourly index and funding, a live snapshot of all options, the last ~24h of trades |
| Rates | Zero (Black-76 on the forward); funding modelled separately |
| Hedge | Perpetual at the index price, 5 bp taker fee, hourly funding |
| Option fees | 3 bp of underlying per option (capped at 12.5% of premium), 1.5 bp delivery on the ITM leg |
| Sale discount | DVOL − 30d ATM IV (2.9 BTC / 5.6 ETH) + median ATM half-spread (0.39 / 0.58), from a 2026-12-20 snapshot |
| Hedge delta | Black-76 at the sale vol, no smile adjustment |
| Settlement | Held to expiry, cash-settled, P&L in USD |
| Bands | Hourly checks; fixed bands 0.02–0.3; Whalley–Wilmott $\gamma'$ 1–100 |
| Markouts | Combo legs and options within a day of expiry dropped; buckets under 30 trades not shown |

### Checks on the live surface

Snapshot of 998 BTC and 798 ETH options:

| | BTC | ETH |
|---|---:|---:|
| Published DVOL | 71.8 | 76.2 |
| Rebuilt from best bid/ask mids | 76.2 | 81.4 |
| 30d ATM implied vol | 68.8 | 70.7 |
| Put-call parity, median \|deviation\| | 3.0 bp | 3.4 bp |
| Parity pairs inside the spread | 452 / 452 | 365 / 365 |

The rebuilt index is 4–5 points above the published one. Deribit's index prices options at a fixed depth rather than at the best bid and ask, filters illiquid strikes and smooths the result. Deep-wing mids are inflated by the minimum tick, which pushes the rebuilt number up. The check confirms the price conventions and that DVOL sits above ATM vol. It does not reproduce DVOL exactly.

<p align="center"><img src="results/figures/btc_live_smiles.png" width="70%"></p>

## Results

### Implied vs realised

<p align="center"><img src="results/figures/iv_vs_realized_scatter.png" width="80%"></p>

<p align="center"><img src="results/figures/vrp_by_regime.png" width="68%"></p>

Regressions of 30-day realised vol (Newey-West s.e.):

| | BTC slope on IV | BTC R² | ETH slope on IV | ETH R² |
|---|---:|---:|---:|---:|
| IV only | 0.62 (0.08) | 0.43 | 0.68 (0.10) | 0.39 |
| Trailing 30d RV only | 0.57 (0.08) | 0.34 | 0.58 (0.09) | 0.36 |
| IV + trailing RV | 0.51 (0.09) | 0.43 | 0.44 (0.10) | 0.41 |

Implied vol predicts better than trailing realised vol, but it runs high. The BTC premium fell from +13.4 vol pts in 2021 to −3.8 in 2026. The second-worst BTC month started at low vol: in November 2026, DVOL was 39% and realised vol came in at 82%.

### Hedged straddles after costs

<p align="center"><img src="results/figures/hedging_frequency_tradeoff.png" width="95%"></p>

BTC, sold 3.3 vol pts below DVOL, all costs, 2,067 overlapping trades:

| Rebalance | Before costs | Perp fees (bp) | Funding (bp) | Option fees (bp) | Net (vol pts) | NW t | Std | 5% CVaR | Worst |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Unhedged | 0.7 | 0 | 0 | 7.5 | 0.3 | 0.1 | 50.3 | −128.2 | −220.3 |
| 24h | 6.5 | 19.2 | −23.6 | 7.5 | 4.3 | 2.8 | 18.2 | −32.6 | −75.9 |
| 8h | 8.2 | 28.8 | −24.6 | 7.5 | 5.5 | 4.0 | 15.6 | −24.0 | −48.2 |
| 4h | 7.6 | 38.1 | −25.1 | 7.5 | 4.5 | 3.4 | 15.2 | −24.1 | −45.1 |
| 1h | 7.8 | 69.4 | −25.3 | 7.5 | 3.3 | 2.6 | 14.5 | −22.6 | −53.6 |

For ETH (sold 6.2 below DVOL), the net mean is between −2.0 and +1.0 at every frequency, and none is significant. Full tables are in [`results/tables.md`](results/tables.md) and all numbers in [`results/summary.json`](results/summary.json).

<p align="center"><img src="results/figures/breakeven_haircut.png" width="68%"></p>

<p align="center"><img src="results/figures/btc_hedged_pnl_distribution.png" width="70%"></p>

<p align="center"><img src="results/figures/hedged_pnl_timeline.png" width="88%"></p>

### When to re-hedge

<p align="center"><img src="results/figures/hedging_band_frontier.png" width="98%"></p>

| BTC | Net (vol pts) | NW t | Std | 5% CVaR | Perp fees (bp) |
|---|---:|---:|---:|---:|---:|
| Every 24h | 4.3 | 2.8 | 18.2 | −32.6 | 19.2 |
| Every 8h | 5.5 | 4.0 | 15.6 | −24.0 | 28.8 |
| Fixed band 0.1 | 4.8 | 3.6 | 15.2 | −22.4 | 29.1 |
| Whalley–Wilmott γ′ = 30 | 5.1 | 3.7 | 15.9 | −24.4 | 18.2 |
| Whalley–Wilmott γ′ = 100 | 5.2 | 3.9 | 15.4 | −22.9 | 21.9 |

For BTC the Whalley–Wilmott band beats every fixed schedule on both risk and fees. At γ′ = 30 it pays less than daily hedging (18.2 vs 19.2 bp) for nearly the risk of 8-hourly hedging (15.9 vs 15.6).

ETH differs because of May 2021. That month ETH moved up to 24% within six hours and kept reversing, with 18 hourly moves over 5%. Hedging every hour meant selling after each drop and buying after each bounce; hedging every 8 hours missed most of that. Without trades opened in April–June 2021, ETH looks like BTC: Whalley–Wilmott γ′ = 100 has a standard deviation of 16.9 at 24.6 bp, against 17.1 at 29.6 bp for 8h.

### Markouts on real trades

<p align="center"><img src="results/figures/trade_markouts.png" width="95%"></p>

Delta-hedged markouts, 2026-12-19 20:00 to 2026-12-20 20:00 UTC, vol pts per unit vega (s.e.):

| | Trades | At fill | 5m | 15m | 1h |
|---|---:|---:|---:|---:|---:|
| BTC, all (ex combos) | 2,124 | 0.40 (0.11) | 0.37 (0.10) | 0.35 (0.09) | 0.39 (0.12) |
| BTC, largest 10% | 211 | 0.29 (0.11) | 0.26 (0.10) | 0.24 (0.10) | 0.11 (0.11) |
| ETH, all (ex combos) | 1,246 | 0.32 (0.08) | 0.18 (0.09) | 0.15 (0.10) | 0.14 (0.17) |
| ETH, largest 10% | 125 | 0.43 (0.11) | 0.24 (0.11) | 0.16 (0.12) | 0.18 (0.21) |

The edge at the fill is about the ATM half-spread from the snapshot (0.39 BTC, 0.58 ETH), so trades print near the best quotes. BTC keeps nearly all of it for 15 minutes. ETH loses about half within 5 minutes, mostly on the largest trades, which suggests some of that flow is informed. The confidence bands overlap, so a longer sample is needed; `scripts/record_trades.py` adds a day each time it runs.

## What this means for a desk

- Price short-vol trades against the ATM options actually sold, not DVOL. The gap between the two (3–6 vol pts here) is about as large as the premium itself.
- Size short vega by the level of implied vol, and the tail by CVaR. The premium is earned in high-vol regimes, which is also where the worst losses begin (May 2021, May–June 2022).
- Hedge on a gamma-aware band rather than a fixed interval. Its risk-aversion parameter is a useful live setting: tighter when inventory is large, wider in crash conditions with sharp intraday reversals.
- Count funding as a cost of short gamma. Tracking funding against net perp position, or hedging with dated futures when funding is high, is worth about 1 vol pt a month at the rates seen here.
- Possibly price large orders separately from small ones. The one-day markout sample suggests large ETH trades carry information; this needs more data before acting on it.
- Worth monitoring: DVOL − ATM IV, ATM spread in vol points, trailing realised vol against DVOL, funding × perp position, short vega by vol regime, and 5–15 minute markouts by trade size.

## Limitations

- The variance swap is a frictionless benchmark; Deribit does not list one. The straddle backtest fills at the hourly index print and ignores size, queue position, slippage and margin.
- The sale discount comes from a single snapshot applied to five years. It moves with skew and liquidity, so the break-even curve is more reliable than any single table row. Historical option quotes are not freely available.
- 2,037 overlapping days are about 68 independent months. The annualised Sharpe ratios in `tables.md` are indicative only, and the peak at 8h is within noise.
- Deltas are plain Black-76. Smile-adjusted or minimum-variance deltas might hedge better. The perpetual's basis to the index is ignored apart from funding.
- P&L is in USD. A desk margined in BTC or ETH carries extra coin exposure.
- The band ranking for ETH depends on whether May 2021 is included.
- Markouts cover one day and use Deribit's mark price, which is itself a model. The repricing shifts IV in parallel and ignores skew moves.
- Sampling realised variance daily instead of hourly changes little (BTC mean premium 7.6 vs 7.3 vol pts, ETH 4.3 vs 5.1).

## Reproduction

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python scripts/run_all.py --haircuts BTC=3.30,ETH=6.16  # ~2 min, downloads ~5 MB from Deribit
pytest                                                   # 11 tests
python scripts/record_trades.py                          # optional, run daily to extend the trade sample
```

The history window is fixed, so the variance-premium and backtest results reproduce exactly. A first run also takes a new option snapshot and pulls the latest day of trades, so those two tables reflect the day you run it. `--haircuts` pins the backtest to the published discounts. Market data is cached in `data/` and not committed.

```
src/cvrp/
  data.py      Deribit API client and caching
  pricing.py   Black-76, implied vol, model-free variance
  vrp.py       realised variance, VRP panel, Newey-West, regressions
  surface.py   DVOL rebuild, parity, ATM gap and spread
  hedging.py   hedged straddle engine: intervals, bands, fees, funding
  markouts.py  trade download and markouts
  plots.py     figures
scripts/run_all.py        full pipeline
scripts/record_trades.py  extend the trade sample
tests/                    unit tests
results/                  tables, summary.json, figures
```

## References

- Carr, P. & Wu, L. (2009). Variance Risk Premiums. *Review of Financial Studies*, 22(3), 1311–1341. [doi:10.1093/rfs/hhn038](https://doi.org/10.1093/rfs/hhn038)
- Bakshi, G. & Kapadia, N. (2003). Delta-Hedged Gains and the Negative Market Volatility Risk Premium. *Review of Financial Studies*, 16(2), 527–566. [doi:10.1093/rfs/hhg002](https://doi.org/10.1093/rfs/hhg002)
- Alexander, C. & Imeraj, A. (2021). The Bitcoin VIX and Its Variance Risk Premium. *Journal of Alternative Investments*, 23(4), 84–109. [doi:10.3905/jai.2020.1.123](https://doi.org/10.3905/jai.2020.1.123)
- Christensen, B. J. & Prabhala, N. R. (1998). The Relation Between Implied and Realized Volatility. *Journal of Financial Economics*, 50(2), 125–150.
- Demeterfi, K., Derman, E., Kamal, M. & Zou, J. (1999). A Guide to Volatility and Variance Swaps. *Journal of Derivatives*, 6(4), 9–32.
- Derman, E. (1999). When You Cannot Hedge Continuously: The Corrections of Black-Scholes. *Risk*, 12(1), 82–85.
- Whalley, A. E. & Wilmott, P. (1997). An Asymptotic Analysis of an Optimal Hedging Model for Option Pricing with Transaction Costs. *Mathematical Finance*, 7(3), 307–324.
- Huang, R. D. & Stoll, H. R. (1997). The Components of the Bid-Ask Spread: A General Approach. *Review of Financial Studies*, 10(4), 995–1034.
- Newey, W. & West, K. (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. *Econometrica*, 55(3), 703–708.
- Cboe Global Markets. *Cboe Volatility Index (VIX) White Paper*.
- Deribit. *DVOL – Deribit Implied Volatility Index*. Market data © Deribit, fetched from the public API and not redistributed here.

DVOL is used as published by Deribit. The rest of the code implements the methods cited above. The cost and funding breakdown, the band comparison, the markout study and the DVOL checks were added here.

MIT License.
