import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime

if not mt5.initialize():
    print("initialize failed")
    quit()

print(f"Current MT5 Terminal Time: {datetime.fromtimestamp(mt5.symbol_info_tick('XAUUSDm').time)}")
print(f"Current System Time: {datetime.now()}")

mt5.shutdown()
