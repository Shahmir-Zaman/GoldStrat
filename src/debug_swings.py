"""Quick debug: dump swing detections around Apr 28 20:00-22:00 for comparison with live bot."""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))

from config import StrategyConfig
from data_loader import load_data
from strategy import identify_swings

config = StrategyConfig()
df = load_data(config)
df = identify_swings(df, config)

# Show swings around the time period in question
mask = (df.index >= "2026-04-28 18:00") & (df.index <= "2026-04-29 02:00")
subset = df.loc[mask]

print("=== SWING HIGHS detected (raw) ===")
sh = subset[subset["Swing_High"].notna()][["Swing_High"]]
for ts, row in sh.iterrows():
    print(f"  {ts} -> SH = {row['Swing_High']:.2f}")

print("\n=== SWING LOWS detected (raw) ===")
sl = subset[subset["Swing_Low"].notna()][["Swing_Low"]]
for ts, row in sl.iterrows():
    print(f"  {ts} -> SL = {row['Swing_Low']:.2f}")

print("\n=== Last_Swing_High / Last_Swing_Low around BOS time (20:50 - 21:10) ===")
bos_mask = (df.index >= "2026-04-28 20:50") & (df.index <= "2026-04-28 21:10")
bos_df = df.loc[bos_mask, ["Close", "Last_Swing_High", "Last_Swing_Low"]]
for ts, row in bos_df.iterrows():
    close = row["Close"]
    lsh = row["Last_Swing_High"]
    lsl = row["Last_Swing_Low"]
    bos = "*** BEARISH BOS ***" if close < lsl else ""
    print(f"  {ts} | Close={close:.2f} | LSH={lsh:.2f} | LSL={lsl:.2f} {bos}")
