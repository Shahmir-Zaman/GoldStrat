"""
compare_direction.py
Runs the SMC backtest twice across the 85-day CSV dataset:
  1. direction_filter = "short_only"
  2. direction_filter = "both"
Prints a clean side-by-side comparison table.
"""

import warnings
warnings.filterwarnings("ignore")

import pandas as pd
from backtesting import Backtest, Strategy

from config import StrategyConfig
from data_loader import load_data
from strategy import run_strategy, run_strategy
from main import SMCGoldBOS, _passthrough


METRICS = [
    "# Trades",
    "Win Rate [%]",
    "Return [%]",
    "Max. Drawdown [%]",
    "Avg. Trade [%]",
    "Best Trade [%]",
    "Worst Trade [%]",
    "Profit Factor",
    "Expectancy [%]",
    "SQN",
    "Exposure Time [%]",
    "Avg. Trade Duration",
]


def run_with_filter(direction: str) -> dict:
    # Build config with the chosen direction
    cfg = StrategyConfig(direction_filter=direction)

    # Load 85-day CSV data
    df_raw = load_data(cfg)

    # Run signal engine
    df_signals = run_strategy(df_raw.copy(), cfg)

    # Patch the class-level config so backtesting.py sees it
    SMCGoldBOS.config = cfg

    bt = Backtest(
        df_signals,
        SMCGoldBOS,
        cash=cfg.cash,
        commission=cfg.commission,
        trade_on_close=False,
        exclusive_orders=False,
    )

    stats = bt.run(config=cfg)
    return stats


def fmt(val):
    if isinstance(val, float):
        return f"{val:>12.2f}"
    if isinstance(val, pd.Timedelta):
        hours = int(val.total_seconds() // 3600)
        mins  = int((val.total_seconds() % 3600) // 60)
        return f"  {hours:3d}h {mins:02d}m"
    return f"{str(val):>12}"


print("\n" + "=" * 62)
print("  DIRECTION FILTER COMPARISON  --  85-Day CSV Dataset")
print("=" * 62)

print("\nRunning [1/2] -> short_only ...")
stats_short = run_with_filter("short_only")

print("Running [2/2] -> both ...")
stats_both  = run_with_filter("both")

# ── Results Table ──────────────────────────────────────────────────────
print("\n" + "=" * 62)
print(f"{'Metric':<28} {'short_only':>14} {'both':>14}")
print("-" * 62)
for m in METRICS:
    try:
        v_short = stats_short[m]
        v_both  = stats_both[m]
        print(f"{m:<28} {fmt(v_short)} {fmt(v_both)}")
    except KeyError:
        pass
print("=" * 62)

# ── Verdict ────────────────────────────────────────────────────────────
ret_short = stats_short["Return [%]"]
ret_both  = stats_both["Return [%]"]
pf_short  = float(stats_short["Profit Factor"]) if stats_short["Profit Factor"] != float("inf") else 9999
pf_both   = float(stats_both["Profit Factor"])  if stats_both["Profit Factor"]  != float("inf") else 9999
wr_short  = stats_short["Win Rate [%]"]
wr_both   = stats_both["Win Rate [%]"]
dd_short  = abs(stats_short["Max. Drawdown [%]"])
dd_both   = abs(stats_both["Max. Drawdown [%]"])

score_short = sum([ret_short > ret_both, pf_short > pf_both, wr_short > wr_both, dd_short < dd_both])
score_both  = 4 - score_short

print("\n  VERDICT  (scored on: Return, PF, Win Rate, lower Drawdown)")
print("-" * 62)
print(f"  short_only : {score_short}/4 metrics")
print(f"  both       : {score_both}/4 metrics")
if score_short >= 3:
    print("\n  -> RECOMMENDATION: Keep direction_filter = \"short_only\"")
elif score_both >= 3:
    print("\n  -> RECOMMENDATION: Switch direction_filter = \"both\"")
else:
    print("\n  -> RECOMMENDATION: Tied — review table above manually")
print("=" * 62 + "\n")
