"""Hand-calculated from the spec section 6 toy basket (cu = 1,000, iNAV = 35)."""
from pytest import approx

from pricing.risk import risk_summary

BASKET = {"AAPL": 50, "MSFT": 30, "NVDA": 100}
PX = {"AAPL": 200.0, "MSFT": 400.0, "NVDA": 120.0}


def test_round_lot_leaves_only_cash():
    # 20,000 LABX = 20 CUs -> worth 700,000; sell 1,000/600/2,000 shares = 680,000
    r = risk_summary(BASKET, PX, 1_000, 20_000, cu=1_000)
    assert r["position_usd"] == approx(700_000)
    assert r["hedge_usd"] == approx(-680_000)
    assert r["residual_usd"] == approx(20_000)           # = 20 x 1,000 cash
    assert r["of_which_rounding"] == approx(0)


def test_odd_lot_adds_rounding_residual():
    # 12,345 LABX: exact hedge would be 617.25 / 370.35 / 1,234.5 shares -> 617 / 370 / 1,234
    r = risk_summary(BASKET, PX, 1_000, 12_345, cu=1_000)
    assert r["hedge_orders"] == {"AAPL": -617, "MSFT": -370, "NVDA": -1_234}
    assert r["residual_usd"] == approx(432_075 - 419_480)   # 12,595
    assert r["of_which_cash"] == approx(12_345)
    assert r["of_which_rounding"] == approx(250)            # 0.25x200 + 0.35x400 + 0.5x120


def test_missing_price_is_not_ok():
    assert risk_summary(BASKET, {"AAPL": 200.0}, 1_000, 20_000, cu=1_000)["ok"] is False
