# LABX Pricing Spec (v1)

Owner: Archy · Status: approved for Lab 1 · Code: `pricing/engine.py`

## 1. Purpose

Compute, on every tick, the fair value of LABX, the desk's two-sided quote, and the price for a client block trade.

## 2. Conventions

- Prices are in **dollars** as floats. Do not round inside the engine; rounding to cents happens when a quote is sent out.
- Anything named `*_bps` is in **basis points**: `10` means 10 bp = 0.10% = `0.001`. Convert with `/ 10_000`.
- `inventory` is the desk's LABX position in shares. **Positive = long** (we hold shares), negative = short.
- `qty` is the block size in shares, always positive. Direction is given by `side`.

## 3. Parameters

| Name | Value | Meaning |
|---|---|---|
| `CU` | 50,000 | LABX shares per creation unit |
| `SPREAD_BPS` | 10 | full bid-ask spread around fair value |
| `SKEW_BPS_PER_10K` | 2 | quote shift per 10,000 shares of inventory |
| `IMPACT_K` | 15 | market impact coefficient, in bp |
| `ADV` | 500,000 | average daily volume of LABX, in shares |

## 4. Formulas

```
iNAV        = (Σ shares_i × px_i + cash) / CU
premium_bps = (labx_px − iNAV) / iNAV × 10,000

half        = iNAV × SPREAD_BPS / 2 / 10,000
skew        = − iNAV × SKEW_BPS_PER_10K × (inventory / 10,000) / 10,000
bid         = iNAV − half + skew
ask         = iNAV + half + skew

impact_bps  = IMPACT_K × sqrt(qty / ADV)
client buys  → block_price = ask × (1 + impact_bps / 10,000)
client sells → block_price = bid × (1 − impact_bps / 10,000)

hedge_i     = − round(shares_i × inventory / CU)        # shares of stock i to trade
```

**Sign checks**

- Long inventory → `skew < 0` → both bid and ask move **down** (we want to sell).
- Client buys a block → price is **above** ask. Client sells → price is **below** bid.
- Long LABX → hedge is **negative** (sell the stocks).

## 5. Missing or stale prices

If a constituent has no new price this tick, use its **last known price** and mark it stale. Never treat a missing price as 0. If a constituent has never had a price today, iNAV is **not computed** (return `None`) and the `MISSING_CONSTITUENT` alert fires.

## 6. Worked example (expected values for tests)

Toy basket with `cu = 1,000`: AAPL 50 sh @ 200, MSFT 30 @ 400, NVDA 100 @ 120, cash 1,000.

| Case | Input | Expected |
|---|---|---|
| iNAV | as above | (10,000 + 12,000 + 12,000 + 1,000) / 1,000 = **35.0** |
| premium | labx_px = 35.07 | (35.07 − 35) / 35 × 10,000 = **20.0 bp** |
| quote, flat | inventory = 0 | half = 0.0175 → bid **34.9825**, ask **35.0175** |
| quote, long | inventory = +20,000 | skew = −35 × 2 × 2 / 10,000 = −0.014 → bid **34.9685**, ask **35.0035** |
| block buy | qty = 125,000, inventory 0 | impact = 15 × sqrt(0.25) = 7.5 bp → **35.0175 × 1.00075** |
| hedge | inventory = +20,000 | AAPL **−1,000**, MSFT **−600**, NVDA **−2,000** |

## 7. Out of scope

No VaR, no volatility model, no futures hedge, no order routing. Lab parameters are simplified and are not real desk values.
