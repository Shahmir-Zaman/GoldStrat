from config import StrategyConfig
from data_loader import load_data
from strategy import run_strategy
from backtesting import Backtest
from main import SMCGoldBOS

config = StrategyConfig()
df = load_data(config)
df = df.iloc[:1000] # just a subset
processed = run_strategy(df, config)
bt = Backtest(processed, SMCGoldBOS, cash=config.cash, margin=1/config.leverage, commission=config.commission)
stats = bt.run()
trades_df = stats['_trades']
print(trades_df.columns)
if not trades_df.empty:
    print(trades_df.head(1).to_dict('records'))
print(processed.columns)
