import MetaTrader5 as mt5
import pandas as pd
import sys

if not mt5.initialize():
    print(f"ERROR: mt5.initialize() failed, error code = {mt5.last_error()}")
    sys.exit(1)

symbol = "XAUUSDm"
rates = mt5.copy_rates_from_pos(symbol, mt5.TIMEFRAME_M1, 0, 10)
if rates is None or len(rates) == 0:
    print(f"Failed to fetch data for {symbol}")
else:
    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    print(df[['time', 'open', 'high', 'low', 'close']])
    
mt5.shutdown()
