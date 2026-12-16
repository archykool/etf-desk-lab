"""LABX pricing engine. Implements docs/pricing_spec.md (v1).

Prices are dollars as floats and are never rounded here; rounding to cents
happens when a quote is sent out. Anything named *_bps is in basis points.
"""

import logging
import math

log = logging.getLogger(__name__)

# Parameters (spec section 3)
CU = 50_000                 # LABX shares per creation unit
SPREAD_BPS = 10             # full bid-ask spread around fair value
SKEW_BPS_PER_10K = 2        # quote shift per 10,000 shares of inventory
IMPACT_K = 15               # market impact coefficient, in bp
ADV = 500_000               # average daily volume of LABX, in shares

BPS = 10_000


def inav(basket: dict[str, int], px: dict[str, float], cash: float, cu: int = CU) -> float | None:
    """Indicative NAV per LABX share: (sum shares_i * px_i + cash) / cu.

    `px` should hold the last known price of each constituent (stale prices are
    the caller's to carry forward). If any constituent has no price at all,
    returns None and logs a MISSING_CONSTITUENT alert; a missing price is never
    treated as 0.
    """
    total = cash
    missing = []
    for ticker, shares in basket.items():
        p = px.get(ticker)
        if p is None:
            missing.append(ticker)
            continue
        total += shares * p
    if missing:
        log.warning("MISSING_CONSTITUENT: no price for %s; iNAV not computed", ", ".join(sorted(missing)))
        return None
    return total / cu


def premium_bps(mkt: float, fair: float) -> float:
    """Premium of the market price over fair value, in bp. Positive = rich."""
    return (mkt - fair) / fair * BPS


def quote(fair: float, inventory: int) -> tuple[float, float]:
    """Two-sided (bid, ask) around fair, skewed against inventory.

    Long inventory shifts both sides down (we want to sell).
    """
    half = fair * SPREAD_BPS / 2 / BPS
    skew = -fair * SKEW_BPS_PER_10K * (inventory / 10_000) / BPS
    return fair - half + skew, fair + half + skew


def block_price(fair: float, inventory: int, qty: int, side: str) -> float:
    """Price for a client block of `qty` shares.

    side "client_buy" prices above our ask; "client_sell" prices below our bid.
    Impact grows with the square root of qty / ADV.
    """
    if qty <= 0:
        raise ValueError(f"qty must be positive, got {qty}")
    bid, ask = quote(fair, inventory)
    impact = IMPACT_K * math.sqrt(qty / ADV) / BPS
    if side == "client_buy":
        return ask * (1 + impact)
    if side == "client_sell":
        return bid * (1 - impact)
    raise ValueError(f"side must be 'client_buy' or 'client_sell', got {side!r}")


def hedge_orders(basket: dict[str, int], inventory: int, cu: int = CU) -> dict[str, int]:
    """Shares of each constituent to trade to offset a LABX position.

    Long LABX gives negative quantities (sell the stocks). Uses Python's round(),
    which rounds exact halves to even.
    """
    orders = {}
    for ticker, shares in basket.items():
        orders[ticker] = -round(shares * inventory / cu)
    return orders
