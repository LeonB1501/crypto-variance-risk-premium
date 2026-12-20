# Crypto Variance Risk Premium: Can You Keep It?

**BTC and ETH implied volatility (Deribit DVOL) versus subsequent realised volatility, 2021–2026, and how much of the premium survives a realistically hedged short-option book.**

Crypto options are persistently priced above the volatility that later realises. For an options market maker or volatility seller, the question is not whether that premium exists on paper, but how much remains once you sell listed options below the index level, pay the bid-ask spread, hedge delta discretely in the perpetual, pay exchange fees, and pay perpetual funding. This repository measures both: the theoretical variance risk premium (VRP) and the P&L of a delta-hedged short-straddle book built from the same data.

<p align="center"><img src="results/figures/implied_vs_realized.png" width="88%"></p>

## Key findings

| | BTC | ETH |
|---|---:|---:|
| Sample (daily, 00:00 UTC) | 2021-04-24 → 2026-11-20, 2,037 days | same |
| Mean DVOL / mean subsequent 30d realised vol | 59.0% / 51.7% | 73.1% / 67.9% |
| Days with implied > realised | 73% | 66% |
| **Short 30d variance swap at DVOL**, mean P&L (vol pts) [Newey-West t] | **+5.2 [3.6]** | +2.5 [1.2] |
| ... 5th percentile / worst outcome (vol pts) | −22.5 / −76.5 | −33.9 / −158.5 |
| Short ATM straddle sold *at DVOL*, daily hedge, no costs (vol pts) [t] | +9.7 [6.4] | +6.1 [2.9] |
| **Same, sold at measured ATM bid, with fees and funding**, best interval (8h) | **+5.5 [4.0]** | +1.0 [0.5] |
| Break-even haircut below DVOL at sale (daily hedge, all costs) | 7.7 vol pts | 4.1 vol pts |
| Haircut measured on the live surface (DVOL − 30d ATM IV + half-spread) | 3.3 vol pts | 6.2 vol pts |

1. **The premium is real in BTC, marginal in ETH.** DVOL exceeds subsequent realised vol on 73% of days for BTC, and the short variance-swap P&L is significant after correcting for overlapping windows (t = 3.6). For ETH the median outcome is positive, but fatter crash tails (May 2021: implied 89%, realised 190%) leave the mean statistically indistinguishable from zero.
2. **The premium is a high-IV phenomenon.** Sorting by DVOL at inception, the BTC premium is +11.6 vol pts in the top tercile and roughly zero in the bottom tercile (DVOL below 48%). Implied vol is an upward-biased forecast: regressing realised on implied vol gives a slope of 0.62 (s.e. 0.08), well below 1.
3. **Most of the edge is in the execution, not the forecast.** DVOL is a model-free, wing-inclusive index; the at-the-money options a desk sells trade below it (on the snapshot, by 2.9 vol pts for BTC and 5.6 for ETH). BTC keeps a positive net edge up to a 7.7-vol-point haircut; ETH's break-even (4.1) is below its measured haircut.
4. **Funding is a hidden, crypto-specific cost of hedging short gamma.** The average hedge delta is close to zero (+0.04), yet funding costs ~24 bp of notional per 30-day trade. That is ≈1 vol pt, as much as daily rebalancing fees. Cause: after rallies the hedge is long the perpetual, which is exactly when funding is high (correlation 0.24).
5. **Beyond ~8h, faster hedging buys little risk reduction.** P&L dispersion is dominated by realised-vs-implied variance mismatch, not discretisation noise (the dashed lines below). Going from 8h to 1h rebalancing cuts the BTC standard deviation from 15.6 to 14.5 vol pts, but adds 41 bp of perpetual fees per trade.

## Research background

The variance risk premium is the difference between risk-neutral and physical expected variance. It is the expected payoff of a short variance swap (Carr & Wu, 2009). Bakshi & Kapadia (2003) showed that its sign and size are visible in the P&L of delta-hedged options: a hedged short option earns the implied variance and pays the realised variance, weighted by dollar gamma. For crypto, Alexander & Imeraj (2021) built a model-free Bitcoin implied volatility index from Deribit quotes and documented a sizeable and time-varying VRP. Deribit now publishes such an index, **DVOL**, computed with the CBOE VIX methodology on its BTC and ETH option books.

This project:

* **reproduces the VRP methodology** (Carr & Wu, 2009) on 5.5 years of Deribit DVOL and hourly index data for BTC and ETH, with Newey-West inference for overlapping windows, a Christensen & Prabhala (1998) forecasting regression and regime splits;
* **validates the inputs** against a live option snapshot: DVOL rebuilt from raw quotes, put-call parity for inverse options, and the DVOL-to-ATM gap and quoted spreads;
* **extends it (independent contribution)** with a discretely delta-hedged short-straddle backtest. It measures how much of the paper premium survives execution haircuts, rebalancing frequency, Deribit fees and perpetual funding.

## Mathematical formulation

**Implied and realised variance.** With $\mathrm{DVOL}_t$ in vol points and hourly index prices $S_h$:

$$
IV_t^2 = \left(\frac{\mathrm{DVOL}_t}{100}\right)^2,
\qquad
RV_{t,t+30} = \frac{8760}{720}\sum_{h=1}^{720} r_{t+h}^2,
\qquad r_h = \ln\frac{S_h}{S_{h-1}} .
$$

Crypto trades 24/7, so annualisation uses 365 × 24 hours, the same 365-day convention as DVOL. $IV_t$ is observed at $t$; $RV_{t,t+30}$ uses only returns strictly after $t$ (tested in `tests/`).

**Variance risk premium and variance-swap P&L.** The short variance swap struck at $IV_t^2$ pays $VRP_t = IV_t^2 - RV_{t,t+30}$ per unit variance notional. In vega-notional (vol-point) terms:

$$
\Pi^{\text{var}}_t = 100 \cdot \frac{IV_t^2 - RV_{t,t+30}}{2\,IV_t}.
$$

Consecutive daily observations share 29 of 30 days, so means are tested with Newey-West standard errors (30 lags).

**Model-free implied variance** (Demeterfi et al., 1999; CBOE). DVOL is built from OTM option forward prices $Q(K_i)$ across all strikes:

$$
\sigma^2_T = \frac{2}{T}\sum_i \frac{\Delta K_i}{K_i^2}\,Q(K_i) - \frac{1}{T}\left(\frac{F}{K_0}-1\right)^2 ,
$$

interpolated linearly in total variance to 30 days. Deribit options are **inverse** (quoted and settled in BTC/ETH), so the USD forward value of a quote is $Q = p_{\text{coin}} \cdot F$, and put-call parity reads $C_{\text{coin}} - P_{\text{coin}} = (F-K)/F$.

**Delta-hedged short straddle.** Sell a 30-day ATM straddle at $\sigma = IV_t - \text{haircut}$, hold $q_j = \Delta^{\text{straddle}}_j = 2N(d_{1,j})-1$ perpetuals (Black-76 at the sale vol, reset every $h$ hours), and settle at expiry:

$$
\Pi = V_0 - |S_T-K| + \sum_j q_j (S_{j+1}-S_j) - \sum_j q_j S_j f_{j+1} - \text{fees}
\;\approx\; \sum_j \tfrac12 \Gamma_j S_j^2 \left(\sigma^2 \Delta t - r_{j+1}^2\right) - \text{costs},
$$

where $f$ is the hourly perpetual funding rate. With $N$ rebalances and realised = implied, the discretisation error has standard deviation $\approx \sqrt{\pi/4}\,\sigma\,\mathcal{V}/\sqrt N$ (Derman, 1999), where $\mathcal{V}$ is vega. The simulation reproduces this within 15% on GBM paths (`tests/test_core.py`). P&L is reported in **vol points of initial vega** (1 vol pt ≈ 23 bp of underlying notional for a 30-day ATM straddle).

## Methodology and assumptions

| Item | Choice |
|---|---|
| Data | Deribit public API, no key: hourly DVOL (`get_volatility_index_data`), hourly spot index and 1h funding (`get_funding_rate_history`), live book summary of all listed options |
| Sampling | One observation per day at 00:00 UTC; 30-day (720h) horizon |
| Interest rate | 0 (forward-based Black-76; USD discounting over 30 days is second-order and funding is modelled explicitly) |
| Hedge instrument | Perpetual at the index price, taker fee 5 bp per trade; hourly funding paid/received |
| Option costs | 3 bp of underlying per option, capped at 12.5% of premium; delivery 1.5 bp on ITM leg |
| Execution haircut | DVOL − 30d ATM IV (2.9 BTC / 5.6 ETH) + median ATM half-spread (0.39 / 0.58 vol pts), measured on a snapshot taken 2026-12-20 |
| Hedging vol | Constant sale volatility (implied-vol hedging); no smile-adjusted delta |
| Settlement | Held to expiry, cash-settled; P&L in USD with the premium converted at inception |

**Validation on the live surface** (`cvrp/surface.py`, snapshot of 998 BTC / 798 ETH options):

| Check | BTC | ETH |
|---|---:|---:|
| Published DVOL | 71.8 | 76.2 |
| Rebuilt from top-of-book mids (VIX method, all strikes) | 76.2 | 81.4 |
| 30d ATM implied vol (mark) | 68.8 | 70.7 |
| Put-call parity, median \|deviation\| | 3.0 bp of F | 3.4 bp of F |
| Parity pairs within the quoted spread | 452 / 452 | 365 / 365 |

The rebuilt index sits above the published value by 4–5 vol points. Deribit's DVOL uses depth-weighted prices at a fixed size rather than top-of-book mids, filters illiquid instruments and smooths the raw value. The deep wings, whose top-of-book mids are inflated by the minimum tick, carry substantial weight in the variance strip. The reconstruction confirms the ordering that matters for the trade (model-free > ATM) and the inverse-price conventions, but not DVOL to the decimal.

<p align="center"><img src="results/figures/btc_live_smiles.png" width="70%"></p>

## Results

### The theoretical premium

<p align="center"><img src="results/figures/iv_vs_realized_scatter.png" width="80%"></p>

<p align="center"><img src="results/figures/vrp_by_regime.png" width="68%"></p>

Forecasting regressions of 30-day realised vol (Newey-West s.e. in parentheses):

| | BTC slope on IV | BTC R² | ETH slope on IV | ETH R² |
|---|---:|---:|---:|---:|
| IV only | 0.62 (0.08) | 0.43 | 0.68 (0.10) | 0.39 |
| Trailing 30d RV only | 0.57 (0.08) | 0.34 | 0.58 (0.09) | 0.36 |
| IV + trailing RV | 0.51 (0.09) | 0.43 | 0.44 (0.10) | 0.41 |

Implied vol carries more information than trailing realised vol, but it is biased upward, and more so when it is high. The calendar-year split (`results/tables.md`) shows the BTC premium shrinking from +13.4 vol pts in 2021 to −3.8 in 2026. The second-worst BTC window in the sample is also the most recent, and it started from a *low*-IV regime: in November 2026 DVOL was 39% and realised vol 82%.

### Extension: what survives execution

<p align="center"><img src="results/figures/hedging_frequency_tradeoff.png" width="95%"></p>

BTC, short 30-day ATM straddle sold 3.3 vol pts below DVOL, all costs (one trade per day, 2,067 overlapping trades):

| Rebalance | Mean before costs | Perp fees (bp) | Funding (bp) | Option fees (bp) | **Mean net (vol pts)** | NW t | Std | 5% CVaR | Worst |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Unhedged | 0.7 | 0 | 0 | 7.5 | 0.3 | 0.1 | 50.3 | −128.2 | −220.3 |
| 24h | 6.5 | 19.2 | −23.6 | 7.5 | 4.3 | 2.8 | 18.2 | −32.6 | −75.9 |
| 8h | 8.2 | 28.8 | −24.6 | 7.5 | **5.5** | 4.0 | 15.6 | −24.0 | −48.2 |
| 4h | 7.6 | 38.1 | −25.1 | 7.5 | 4.5 | 3.4 | 15.2 | −24.1 | −45.1 |
| 1h | 7.8 | 69.4 | −25.3 | 7.5 | 3.3 | 2.6 | 14.5 | −22.6 | −53.6 |

The ETH equivalent (haircut 6.2 vol pts) has a net mean between −2.0 and +1.0 vol pts at every frequency, and none is significant. Full tables for 1h–24h are in [`results/tables.md`](results/tables.md); every number in this README is in [`results/summary.json`](results/summary.json).

<p align="center"><img src="results/figures/breakeven_haircut.png" width="68%"></p>

<p align="center"><img src="results/figures/btc_hedged_pnl_distribution.png" width="70%"></p>

<p align="center"><img src="results/figures/hedged_pnl_timeline.png" width="88%"></p>

## Trading implications

These follow from the results above. Points marked *hypothesis* are not tested here.

* **Quote DVOL, but price against ATM.** DVOL overstates what a desk selling ATM options receives by the wing premium plus the spread. The 2.9–5.6 vol-point gap observed is of the same order as the whole premium. A strategy signal built on "DVOL vs realised" needs to be re-expressed in the instruments actually traded.
* **Condition vol supply on the level of implied vol.** The premium is concentrated in high-IV regimes, which are also when the worst losses start (May 2021, May–June 2022). Sizing short-vega inventory by the IV level, and sizing the tail by CVaR rather than standard deviation, matches the data better than a constant short-vol book.
* **Rebalance on risk, not on the clock.** Once rebalancing is more frequent than ~8h, P&L dispersion is set by realised-vs-implied variance, not by hedging noise, and extra rebalances mainly add fees. *Hypothesis:* delta bands or gamma-scaled thresholds should dominate fixed intervals. That is a natural next experiment.
* **Treat funding as a cost of short gamma.** Funding correlates with the hedge sign: the desk is long perps after rallies, when funding is richest. Monitoring funding-weighted delta (or hedging with dated futures in high-funding regimes) is worth ≈1 vol pt per month at observed rates.
* **Monitor:** DVOL − ATM IV, ATM bid-ask in vol points, trailing realised vol vs DVOL, funding rate × net perp position, and short-vega exposure by IV regime.

## Robustness and limitations

* **Theoretical vs executable.** The variance-swap leg is a frictionless benchmark: Deribit lists no variance swaps, and replicating one requires the full strip, including illiquid wings. The straddle backtest assumes fills at the hourly index print and options sold at mid minus one measured half-spread. It does not model queue position, size, slippage beyond the top of book, or margin.
* **One snapshot for the haircut.** The DVOL − ATM gap and spreads come from a single surface on 2026-12-20, applied to the whole history. In reality they vary with skew and liquidity, so the break-even curves are the more robust output. Historical option quotes at hourly frequency are not freely available (Deribit's public trade history no longer serves old trades, and the free monthly Tardis samples were unavailable).
* **Overlap and sample size.** 2,037 daily observations of a 30-day horizon are about 68 independent months. Means use Newey-West errors, but the annualised Sharpe ratios in `tables.md` are per-trade means/stds scaled by √(365/30) and should be read as descriptive. The hump at 8h is within sampling error.
* **Model risk in the hedge.** Deltas use Black-76 at the sale volatility; smile-adjusted (sticky-strike/sticky-delta) or minimum-variance deltas could reduce variance. The perpetual is assumed to track the index, and its basis is ignored apart from funding.
* **Inverse settlement.** P&L is computed in USD. A coin-margined desk also carries the coin exposure of premium and margin, which is not modelled.
* **Realised-variance sampling.** Using 30 daily instead of 720 hourly returns barely changes the result (BTC mean IV − RV: 7.6 vs 7.3 vol pts; ETH 4.3 vs 5.1). The hourly/daily variance ratio is 0.98 (BTC) and 1.00 (ETH), so the premium is not an artefact of intraday mean reversion.

## Reproduction

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python scripts/run_all.py --haircuts BTC=3.30,ETH=6.16  # ~1 min; downloads ~3 MB from Deribit's public API
pytest                                                   # 9 tests: pricing, model-free variance, look-ahead, hedging error
```

The history window is fixed (2021-03-24 → 2026-12-20), so all VRP and backtest results are deterministic given the data. On first run the script also takes a *new* live option snapshot; the `--haircuts` flag pins the hedging tables to the published values, while the snapshot-validation table reflects the day you run it. Raw and derived market data are cached in `data/` and not committed. Deribit data is fetched by the user from the public API.

```
src/cvrp/
  data.py      Deribit public API client (DVOL, index + funding, option snapshot), caching
  pricing.py   Black-76 price/Greeks/implied vol, model-free variance, variance interpolation
  vrp.py       realised variance, daily VRP panel, Newey-West stats, regressions, regimes
  surface.py   snapshot checks: DVOL reconstruction, parity, DVOL-ATM gap, ATM spread
  hedging.py   delta-hedged short-straddle engine with fees and funding
  plots.py     figures
scripts/run_all.py   end-to-end reproduction
tests/               unit and property tests
results/             summary.json, tables.md, CSVs, figures/
```

## References and attribution

* Carr, P. & Wu, L. (2009). Variance Risk Premiums. *Review of Financial Studies*, 22(3), 1311–1341. [doi:10.1093/rfs/hhn038](https://doi.org/10.1093/rfs/hhn038)
* Bakshi, G. & Kapadia, N. (2003). Delta-Hedged Gains and the Negative Market Volatility Risk Premium. *Review of Financial Studies*, 16(2), 527–566. [doi:10.1093/rfs/hhg002](https://doi.org/10.1093/rfs/hhg002)
* Alexander, C. & Imeraj, A. (2021). The Bitcoin VIX and Its Variance Risk Premium. *Journal of Alternative Investments*, 23(4), 84–109. [doi:10.3905/jai.2020.1.123](https://doi.org/10.3905/jai.2020.1.123)
* Christensen, B. J. & Prabhala, N. R. (1998). The Relation Between Implied and Realized Volatility. *Journal of Financial Economics*, 50(2), 125–150.
* Demeterfi, K., Derman, E., Kamal, M. & Zou, J. (1999). A Guide to Volatility and Variance Swaps. *Journal of Derivatives*, 6(4), 9–32.
* Derman, E. (1999). When You Cannot Hedge Continuously: The Corrections of Black-Scholes. *Risk*, 12(1), 82–85.
* Newey, W. & West, K. (1987). A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix. *Econometrica*, 55(3), 703–708.
* Cboe Global Markets. *Cboe Volatility Index (VIX) White Paper*.
* Deribit. *DVOL – Deribit Implied Volatility Index* (methodology announcement and API documentation). Market data © Deribit, retrieved from the public API and not redistributed here.

**What is reused and what is new.** The implied-variance input is Deribit's published DVOL index (exchange-computed, VIX methodology); it is used as-is. The VRP measurement follows Carr & Wu (2009), and the hedged-option P&L follows Bakshi & Kapadia (2003). All code in this repository is an independent implementation of those published methods. No licensed, runnable reference implementation with redistributable crypto-options data was found: the QuantCode-Eval benchmark contains no crypto-options task, and the closest academic code release (QuantLet `hedging_cc`) carries no license. New here: the DVOL reconstruction and parity checks on inverse-option quotes; the execution-haircut, fee and funding decomposition of the hedged short-straddle book; the rebalancing-frequency comparison against Derman's (1999) discretisation bound; and the BTC/ETH comparison.

Licensed under the MIT License.
