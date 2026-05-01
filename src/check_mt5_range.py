import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime, timedelta

if not mt5.initialize():
    print("initialize failed")
    quit()

symbol = "XAUUSDm"
print(f"Fetching {symbol} by time range...")

utc_from = datetime(2026, 4, 28, 20, 0)
utc_to = datetime(2026, 4, 28, 23, 0)

rates = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_M1, utc_from, utc_to)

if rates is None:
    print("No rates found")
else:
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    print(df)

mt5.shutdown()
