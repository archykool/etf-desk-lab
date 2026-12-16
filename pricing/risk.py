"""Lab 1 · Step 1.7  Risk summary: what the desk holds, how it is hedged, and what is left.

Residual exposure = LABX position value + hedge value.
After a perfect hedge it is only the cash component (cash does not move with the market)
plus a few dollars from rounding hedge orders to whole shares.
"""
from pricing.engine import CU, hedge_orders, inav


def risk_summary(basket: dict[str, int], px: dict[str, float], cash: float,
                 inventory: int, cu: int = CU) -> dict:
    fair = inav(basket, px, cash, cu)
    if fair is None:
        return {"ok": False, "reason": "MISSING_CONSTITUENT"}
    orders = hedge_orders(basket, inventory, cu)
    position_usd = inventory * fair                                  # value of our LABX
    hedge_usd = sum(q * px[t] for t, q in orders.items())            # value of stocks we sold (negative)
    cash_usd = cash * inventory / cu                                 # cash inside our LABX: unhedgeable
    residual_usd = position_usd + hedge_usd
    return {
        "ok": True,
        "inventory": inventory,
        "position_usd": round(position_usd, 2),
        "hedge_orders": orders,
        "hedge_usd": round(hedge_usd, 2),
        "residual_usd": round(residual_usd, 2),
        "of_which_cash": round(cash_usd, 2),
        "of_which_rounding": round(residual_usd - cash_usd, 2),
    }
