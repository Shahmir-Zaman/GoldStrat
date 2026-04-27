# diagnose.py — Analyze trade patterns to find what's going wrong
import pandas as pd
import numpy as np
from config import StrategyConfig
from data_loader import load_data
from strategy import run_strategy

config = StrategyConfig()
df = load_data(config)
processed = run_strategy(df, config)

# Look at the setups 
setups = processed[processed["Setup_Active"] == True].copy()

# For each unique BOS, get the first row to see the fib geometry
first_rows = setups.groupby("BOS_ID").first()

# Calculate key ratios for each setup
first_rows["SL_to_Entry1_dist"] = abs(first_rows["SL"] - first_rows["Entry_1"])
first_rows["SL_to_Entry2_dist"] = abs(first_rows["SL"] - first_rows["Entry_2"])
first_rows["Entry1_to_TP1_dist"] = abs(first_rows["Entry_1"] - first_rows["TP1"])
first_rows["Entry1_to_TP2_dist"] = abs(first_rows["Entry_1"] - first_rows["TP2"])
first_rows["RR_entry1_tp1"] = first_rows["Entry1_to_TP1_dist"] / first_rows["SL_to_Entry1_dist"]
first_rows["RR_entry1_tp2"] = first_rows["Entry1_to_TP2_dist"] / first_rows["SL_to_Entry1_dist"]
first_rows["move_size_pips"] = first_rows["SL"] - first_rows["TP1"]  # total range from SL to TP1

print("=" * 60)
print("  SETUP DIAGNOSTICS")
print("=" * 60)
print(f"\nTotal unique setups: {len(first_rows)}")
print(f"\n--- Fib Geometry Stats ---")
print(f"SL-to-Entry1 distance (avg): {first_rows['SL_to_Entry1_dist'].mean():.2f}")
print(f"SL-to-Entry1 distance (median): {first_rows['SL_to_Entry1_dist'].median():.2f}")
print(f"Entry1-to-TP1 distance (avg): {first_rows['Entry1_to_TP1_dist'].mean():.2f}")
print(f"R:R Entry1->TP1 (avg): {first_rows['RR_entry1_tp1'].mean():.2f}")
print(f"R:R Entry1->TP1 (median): {first_rows['RR_entry1_tp1'].median():.2f}")
print(f"R:R Entry1->TP2 (avg): {first_rows['RR_entry1_tp2'].mean():.2f}")
print(f"\n--- Move Size Distribution ---")
print(first_rows["SL_to_Entry1_dist"].describe())

print(f"\n--- Tiny setups (SL-to-Entry < $2) ---")
tiny = first_rows[first_rows["SL_to_Entry1_dist"] < 2]
print(f"Count: {len(tiny)} out of {len(first_rows)} ({100*len(tiny)/len(first_rows):.1f}%)")

print(f"\n--- Very small setups (SL-to-Entry < $5) ---")
small = first_rows[first_rows["SL_to_Entry1_dist"] < 5]
print(f"Count: {len(small)} out of {len(first_rows)} ({100*len(small)/len(first_rows):.1f}%)")

# Check how many setups have the entry ABOVE current price (already past entry)
# meaning the retracement already happened or never will
print(f"\n--- Setup Duration (bars with active flag) ---")
setup_durations = setups.groupby("BOS_ID").size()
print(setup_durations.describe())
