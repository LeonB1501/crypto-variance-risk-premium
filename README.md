# crypto-variance-risk-premium

Crypto options usually price in more volatility than actually shows up. I wanted to know two things: how big that gap is on Deribit, and how much of it you'd keep if you sold options for real, hedging in the perp and paying the spread, fees and funding.

Data is 2021–2026 for BTC and ETH, all from Deribit's public API (no key needed).

<p align="center"><img src="results/figures/implied_vs_realized.png" width="88%"></p>

## Results

| | BTC | ETH |
|---|---:|---:|
| Implied above realised (share of days) | 73% | 66% |
| Short 30d variance swap at DVOL, vol pts [t] | +5.2 [3.6] | +2.5 [1.2] |
| Hedged short straddle, no costs, sold at DVOL | +9.7 [6.4] | +6.1 [2.9] |
| Same, sold at the real ATM bid, with fees and funding (8h hedge) | +5.5 [4.0] | +1.0 [0.5] |
| Worst month (var swap) | −76.5 | −158.5 |

BTC options are rich, and you keep a decent chunk after costs. ETH looks rich most of the time too, but crashes like May 2021 (implied 89%, realised 190%) wipe out the average.

Some things I didn't expect:

- **DVOL overstates what you can sell.** It's a VIX-style index that includes the wings, while the ATM options you'd actually sell sit 2.9 vol points lower for BTC and 5.6 for ETH. BTC stays profitable up to a 7.7-point discount. ETH breaks even at 4.1, which is less than the discount it actually faces.
- **Funding costs about 1 vol point a month,** even though the average hedge delta is basically zero (+0.04). After a rally the hedge is long perps, which is exactly when funding is expensive.
- **The premium only shows up when vol is high.** When BTC DVOL is in its top third, the trade made +11.6 vol pts. In the bottom third (under 48%) it made nothing.

<p align="center"><img src="results/figures/vrp_by_regime.png" width="62%"></p>

## How often to hedge

Hedging more often than every 8h barely reduces risk, because most of the P&L noise comes from realised vs implied vol, not from hedging error. Going from 8h to 1h only cuts the BTC std from 15.6 to 14.5 vol pts but costs an extra 41 bp in fees.

A Whalley–Wilmott band, which re-hedges only when delta drifts far enough, does better than any fixed schedule for BTC: 15.4 std for 22 bp of fees, against 15.6 for 29 bp at 8h.

<p align="center"><img src="results/figures/hedging_band_frontier.png" width="98%"></p>

ETH is the exception, and it's all May 2021. ETH moved up to 24% within six hours and kept reversing, so hedging every hour meant selling every dip and buying every bounce. If you drop trades opened in April–June 2021, ETH looks like BTC again.

| BTC | Net (vol pts) | Std | 5% CVaR | Perp fees (bp) |
|---|---:|---:|---:|---:|
| Every 24h | 4.3 | 18.2 | −32.6 | 19.2 |
| Every 8h | 5.5 | 15.6 | −24.0 | 28.8 |
| Every 1h | 3.3 | 14.5 | −22.6 | 69.4 |
| Whalley–Wilmott (γ′=100) | 5.2 | 15.4 | −22.9 | 21.9 |

## Markouts

Deribit only keeps about a day of trade history, so this part is a small sample: around 4,700 trades from 19–20 Dec 2026. For each fill I measured how much the passive side made against the mark price, and how much was left after 1 minute to 1 hour, delta-hedged.

<p align="center"><img src="results/figures/trade_markouts.png" width="92%"></p>

Fills earn about 0.3–0.4 vol pts per unit vega, which is roughly the half-spread. BTC holds onto it. The biggest ETH trades lose more than half within 15 minutes (0.43 → 0.16), which looks like informed flow. With one day of data the error bars overlap, so I wouldn't put much weight on it yet. `scripts/record_trades.py` adds a day each time you run it.

## Method

$$
\text{VRP}_t = IV_t^2 - RV_{t,t+30}, \qquad
RV_{t,t+30} = \frac{8760}{720}\sum_{h=1}^{720} r_{t+h}^2
$$

$IV_t$ is DVOL at $t$ and $RV$ uses hourly index returns strictly after $t$. The year is 8,760 hours because crypto never closes. Days overlap, so t-stats are Newey-West with 30 lags.

The straddle backtest sells a 30-day ATM straddle every day, hedges with Black-76 deltas in the perp and holds to expiry:

$$
\Pi = V_0 - |S_T-K| + \sum_j q_j (S_{j+1}-S_j) - \sum_j q_j S_j f_{j+1} - \text{fees}
$$

$f$ is hourly funding. Fees: 5 bp on perp trades, 3 bp per option leg (capped at 12.5% of premium), 1.5 bp delivery. The sale price is DVOL minus the ATM gap minus half the spread, both measured from a live snapshot on 20 Dec 2026. The Whalley–Wilmott band has half-width $H = (\tfrac{3}{2}\lambda S\Gamma^2/\gamma)^{1/3}$.

Sanity checks:

- Put-call parity holds inside the spread for all 817 strike pairs. Deribit options are coin-settled, so parity is $C - P = (F-K)/F$ in BTC terms.
- Rebuilding DVOL from raw quotes gives 76.2 vs the published 71.8 for BTC. Deribit prices at depth and smooths, and I used top-of-book mids, so I wouldn't expect an exact match.
- On simulated GBM paths, the hedging error matches Derman's $\sqrt{\pi/4}\,\sigma\,\text{vega}/\sqrt N$ within 15%.

## Caveats

- The ATM discount comes from a single day's snapshot applied to five years. I couldn't find free historical option quotes, so the break-even numbers are more trustworthy than the point estimates.
- Fills are assumed at the hourly index price. No slippage, size or margin.
- 2,037 overlapping days is only about 68 independent months.
- P&L is in USD; a desk margined in BTC also carries coin exposure.

## Running it

```bash
pip install -e ".[dev]"
python scripts/run_all.py --haircuts BTC=3.30,ETH=6.16
pytest
```

Takes about two minutes and pulls ~5 MB from Deribit. The history results reproduce exactly. The snapshot and markout parts use whatever the market looks like when you run it. More tables are in `results/tables.md` and every number is in `results/summary.json`.

## References

Carr & Wu (2009), *Variance Risk Premiums*, RFS · Bakshi & Kapadia (2003), *Delta-Hedged Gains and the Negative Market Volatility Risk Premium*, RFS · Alexander & Imeraj (2021), *The Bitcoin VIX and Its Variance Risk Premium*, JAI · Whalley & Wilmott (1997), Mathematical Finance · Huang & Stoll (1997), RFS · Derman (1999), Risk · Demeterfi, Derman, Kamal & Zou (1999), J. Derivatives

Market data © Deribit, fetched from the public API and not redistributed. MIT License.
