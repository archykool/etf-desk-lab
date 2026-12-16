"""Lab 0 · Step 1.2
Pull 1-minute bars for 20 constituents, write the basket (PCF),
and simulate a market price for our fictional ETF, LABX.

Run from the project root:  python replayer/load_data.py
"""
from pathlib import Path

import numpy as np
import pandas as pd

# ---- settings -------------------------------------------------------------
TICKERS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSLA", "JPM", "V",
           "UNH", "XOM", "MA", "HD", "PG", "COST", "JNJ", "LLY", "WMT", "NFLX"]
CU = 50_000                  # one creation unit = 50,000 LABX shares
CASH = 25_000                # cash component per CU, in dollars
TARGET_PER_STOCK = 100_000   # roughly $100k of each stock per CU
NOISE_BPS = 2.0              # normal day-to-day premium noise (std, in bp)
EPISODE_BPS = 30.0           # injected premium episode for the Lab 2 alert
DATA = Path("data")
ET = "America/New_York"


def fetch_bars() -> pd.DataFrame:
    """Download minute bars -> long table: ts (UTC), ticker, px, vol."""
    import yfinance as yf
    raw = yf.download(TICKERS, period="5d", interval="1m", group_by="ticker",
                      auto_adjust=False, progress=False, threads=True)
    return to_long(raw)


def to_long(raw: pd.DataFrame) -> pd.DataFrame:
    """Wide yfinance frame (columns = ticker x field) -> one row per ticker per minute."""
    bars = (raw.stack(level=0, future_stack=True)
               .rename_axis(["ts", "ticker"]).reset_index()
               [["ts", "ticker", "Close", "Volume"]]
               .rename(columns={"Close": "px", "Volume": "vol"})
               .dropna(subset=["px"]))                      # minute with no trade -> no row
    bars["ts"] = pd.to_datetime(bars["ts"]).dt.tz_convert("UTC")
    return bars.sort_values(["ts", "ticker"]).reset_index(drop=True)


def build_basket(bars: pd.DataFrame) -> pd.DataFrame:
    """Fixed share count per stock, sized so each stock is about $100k of one CU."""
    last_px = bars.groupby("ticker")["px"].last()
    basket = ((TARGET_PER_STOCK / last_px).round().astype(int)
              .rename("shares_per_cu").reset_index())
    return basket


def simulate_labx(bars: pd.DataFrame, basket: pd.DataFrame) -> pd.DataFrame:
    """LABX is fictional, so it has no real trades. Market price = iNAV x (1 + small noise),
    plus one injected +30 bp premium episode so the premium alert has something to catch."""
    wide = bars.pivot(index="ts", columns="ticker", values="px")
    wide = wide.ffill().dropna()                  # reference iNAV only: carry last price forward
    shares = basket.set_index("ticker")["shares_per_cu"].reindex(wide.columns)
    inav = (wide @ shares + CASH) / CU

    rng = np.random.default_rng(42)               # fixed seed -> same data every run
    prem = pd.Series(rng.normal(0, NOISE_BPS, len(inav)), index=inav.index)

    et = inav.index.tz_convert(ET)
    episode = pd.Series(False, index=inav.index)
    for day in sorted(set(et.date), reverse=True):     # latest day that has a 14:00-14:20 window
        mask = (et.date == day) & (et.strftime("%H:%M") >= "14:00") & (et.strftime("%H:%M") < "14:20")
        if mask.any():
            episode[:] = mask
            break
    prem[episode] += EPISODE_BPS

    return pd.DataFrame({
        "ts": inav.index,
        "px": (inav * (1 + prem / 1e4)).round(2).values,   # ETF prices trade in cents
        "sim_premium_bps": prem.round(2).values,           # answer key, not used by pricing
        "episode": episode.values,
    })


def report(bars, basket, labx):
    et = bars["ts"].dt.tz_convert(ET)
    per_ticker = bars.groupby("ticker").size()
    print(f"bars: {len(bars):,} rows | {bars.ticker.nunique()} tickers | "
          f"{et.dt.date.nunique()} days: {sorted(et.dt.date.unique())}")
    print(f"minutes per ticker: min {per_ticker.min()} ({per_ticker.idxmin()}), max {per_ticker.max()}")
    print(f"basket value per CU: ${(basket.shares_per_cu * bars.groupby('ticker').px.last().reindex(basket.ticker).values).sum() + CASH:,.0f}")
    print(f"LABX px range: {labx.px.min():.2f} - {labx.px.max():.2f} | "
          f"episode minutes: {int(labx.episode.sum())}")


def main():
    DATA.mkdir(exist_ok=True)
    bars = fetch_bars()
    missing = sorted(set(TICKERS) - set(bars.ticker))
    if missing:
        raise SystemExit(f"no data for {missing}; check ticker spelling or try again later")

    basket = build_basket(bars)
    labx = simulate_labx(bars, basket)

    bars.to_parquet(DATA / "bars.parquet", index=False)
    pd.concat([basket, pd.DataFrame([{"ticker": "CASH", "shares_per_cu": CASH}])]) \
      .to_csv(DATA / "basket.csv", index=False)
    labx.to_parquet(DATA / "labx_px.parquet", index=False)
    report(bars, basket, labx)


if __name__ == "__main__":
    main()
