"""Unit tests for pricing/engine.py.
Expected values are hand-calculated from docs/pricing_spec.md section 6,
never copied from the code's output."""
import pytest
from pytest import approx

from pricing.engine import block_price, hedge_orders, inav, premium_bps, quote

BASKET = {"AAPL": 50, "MSFT": 30, "NVDA": 100}
PX = {"AAPL": 200.0, "MSFT": 400.0, "NVDA": 120.0}
CASH, CU = 1_000, 1_000


# ---- spec section 6: worked example ----------------------------------------
def test_inav():
    assert inav(BASKET, PX, CASH, cu=CU) == approx(35.0)          # 35,000 / 1,000


def test_premium():
    assert premium_bps(35.07, 35.0) == approx(20.0)                # 0.07 / 35 x 10,000


def test_quote_flat():
    assert quote(35.0, 0) == approx((34.9825, 35.0175))            # half = 0.0175


def test_quote_long_skew():
    assert quote(35.0, 20_000) == approx((34.9685, 35.0035))       # skew = -0.014


def test_block_client_buy():
    assert block_price(35.0, 0, 125_000, "client_buy") == approx(35.0175 * 1.00075)  # 7.5 bp


def test_hedge_long():
    assert hedge_orders(BASKET, 20_000, cu=CU) == {"AAPL": -1_000, "MSFT": -600, "NVDA": -2_000}


# ---- spec section 4: sign checks ---------------------------------------------
def test_long_inventory_moves_both_sides_down():
    bid0, ask0 = quote(35.0, 0)
    bid1, ask1 = quote(35.0, 20_000)
    assert bid1 < bid0 and ask1 < ask0


def test_block_prices_sit_outside_the_quote():
    bid, ask = quote(35.0, 0)
    assert block_price(35.0, 0, 125_000, "client_buy") > ask
    assert block_price(35.0, 0, 125_000, "client_sell") < bid


# ---- spec section 5: missing prices; plus bad inputs --------------------------
def test_missing_constituent_returns_none():
    assert inav(BASKET, {"AAPL": 200.0, "MSFT": 400.0}, CASH, cu=CU) is None


@pytest.mark.parametrize("qty, side", [(0, "client_buy"), (-5, "client_buy"), (100, "buy")])
def test_block_rejects_bad_input(qty, side):
    with pytest.raises(ValueError):
        block_price(35.0, 0, qty, side)
