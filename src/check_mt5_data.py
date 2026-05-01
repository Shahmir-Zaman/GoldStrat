import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime

if not mt5.initialize():
    print("initialize failed")
    quit()

symbol = "XAUUSDm"
print(f"Checking {symbol} around 2026-04-28 21:03...")

# Fetch data around that time
target_time = datetime(2026, 4, 28, 21, 3)
rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, 3000)

if rates is None:
    print("No rates found")
else:
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    
    # Filter for the specific time
    mask = (df['time'] >= '2026-04-28 20:50:00') & (df['time'] <= '2026-04-28 21:10:00')
    print(df[mask])

mt5.shutdown()
