"""Lab 3 · Step 2.7  The same aligned-premium query as sql/premium_asof.sql, in PySpark.

Spark has no ASOF JOIN, so we build it: union LABX print times into each constituent's price
series, sort by time, and carry the last known price forward with last(..., ignorenulls=True).
Only built-in functions are used, so no Python workers are needed (works on Windows too).

Run from the project root:  python -m spark.premium_spark --day 2026-12-15
"""
import argparse
import time
from pathlib import Path

import duckdb
from pyspark.sql import SparkSession, Window, functions as F

ET = "America/New_York"
CU = 50_000

ap = argparse.ArgumentParser()
ap.add_argument("--day", default="2026-12-15")
day = ap.parse_args().day

t0 = time.perf_counter()
spark = (SparkSession.builder.master("local[*]").appName("premium")
         .config("spark.sql.session.timeZone", "UTC")
         .config("spark.sql.shuffle.partitions", "4")          # tiny data: don't make 200 empty partitions
         .config("spark.ui.showConsoleProgress", "false")
         .getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
t_start = time.perf_counter() - t0

t1 = time.perf_counter()
in_day = F.date_format(F.from_utc_timestamp("ts", ET), "yyyy-MM-dd") == day
labx = spark.read.parquet("data/labx_px.parquet").where(in_day).select("ts", F.col("px").alias("labx_px"))
bars = spark.read.parquet("data/bars.parquet").where(in_day).select("ts", "ticker", "px")
basket = spark.read.csv("data/basket.csv", header=True, inferSchema=True)
cash = basket.where("ticker = 'CASH'").first()["shares_per_cu"]
stocks = basket.where("ticker <> 'CASH'")

# 1) every (LABX print, constituent) pair, as rows with no price yet (src = 1)
grid = labx.select("ts").crossJoin(stocks.select("ticker")).withColumn("px", F.lit(None).cast("double")) \
           .withColumn("src", F.lit(1))
# 2) the real prices (src = 0, so on a tie the real price sorts first)
prices = bars.withColumn("src", F.lit(0))
# 3) hand-built ASOF: per ticker, in time order, carry the last real price forward
w = Window.partitionBy("ticker").orderBy("ts", "src").rowsBetween(Window.unboundedPreceding, 0)
asof = (prices.unionByName(grid)
        .withColumn("px_asof", F.last("px", ignorenulls=True).over(w))
        .where("src = 1"))
# 4) iNAV per LABX print, premium, rolling 30-row average
nav = (asof.join(stocks, "ticker")
       .groupBy("ts").agg(((F.sum(F.col("shares_per_cu") * F.col("px_asof")) + F.lit(cash)) / CU).alias("inav")))
w30 = Window.orderBy("ts").rowsBetween(-29, 0)        # no partitionBy: Spark warns, and moves all rows to one task
result = (labx.join(nav, "ts")
          .withColumn("premium_bps", (F.col("labx_px") - F.col("inav")) / F.col("inav") * 1e4)
          .withColumn("premium_30m_avg", F.avg("premium_bps").over(w30))
          .orderBy("ts"))

print("=== physical plan (look for Exchange = shuffle, Window, SortMergeJoin / BroadcastHashJoin) ===")
result.explain("formatted")
spark_df = result.toPandas()
t_query = time.perf_counter() - t1
spark.stop()

# compare with DuckDB on exactly the same inputs
t2 = time.perf_counter()
con = duckdb.connect()
duck_df = con.execute(Path("sql/premium_asof.sql").read_text(), {"day": day}).df()
t_duck = time.perf_counter() - t2

def to_utc(col):                                      # Spark hands back naive UTC, DuckDB tz-aware local time
    return col.dt.tz_localize("UTC") if col.dt.tz is None else col.dt.tz_convert("UTC")


spark_df["ts"], duck_df["ts"] = to_utc(spark_df["ts"]), to_utc(duck_df["ts"])
m = spark_df.merge(duck_df[["ts", "premium_bps"]], on="ts", suffixes=("_spark", "_duck"))
diff = (m["premium_bps_spark"] - m["premium_bps_duck"]).abs().max()
print(f"\nrows: spark {len(spark_df)}, duckdb {len(duck_df)}, matched {len(m)}")
print(f"max |premium spark - premium duckdb| = {diff:.2f} bp   (duckdb rounds to 0.1 bp, so <= 0.05 means identical)")
print(f"time: spark session start {t_start:.1f}s + query {t_query:.1f}s   vs   duckdb {t_duck:.2f}s")
