import matplotlib.pyplot as plt
from backtesting import Backtest
import pandas as pd
import warnings

# Suppress warnings for cleaner output
warnings.filterwarnings("ignore")

from config import StrategyConfig
from data_loader import load_data
from strategy import run_strategy
from main import SMCGoldBOS

def test_swing_lengths():
    config = StrategyConfig()
    
    print("Loading data...")
    df_raw = load_data(config)
    
    results = []
    # Test swing lengths from 10 to 100 in steps of 10
    swing_lengths = list(range(10, 110, 10))
    
    print("\nStarting optimization loop. This may take a moment...")
    for slen in swing_lengths:
        print(f"\n--- Testing swing_length = {slen} ---")
        
        # Create a fresh config and update the swing_length
        current_config = StrategyConfig()
        current_config.swing_length = slen
        
        # Run strategy to get signals (using a copy of the raw data)
        df_signals = run_strategy(df_raw.copy(), current_config)
        
        # Run backtest
        bt = Backtest(
            df_signals,
            SMCGoldBOS,
            cash=current_config.cash,
            margin=1 / current_config.leverage,
            commission=current_config.commission,
            exclusive_orders=False,
        )
        
        stats = bt.run()
        
        # Calculate scaled net profit (as main.py does)
        # Assuming Equity Final is in cents or similar unit as main.py scales by 100
        equity_final = stats['Equity Final [$]'] / 100.0
        equity_start = current_config.cash / 100.0
        net_profit = equity_final - equity_start
        
        win_rate = stats['Win Rate [%]']
        profit_factor = stats['Profit Factor']
        max_dd = stats['Max. Drawdown [%]']
        
        # Handle nan values for profit factor if no losing trades
        if pd.isna(profit_factor):
            profit_factor = 0.0
            
        results.append({
            'Swing_Length': slen,
            'Net_Profit_$': round(net_profit, 2),
            'Win_Rate_%': round(win_rate, 2),
            'Profit_Factor': round(profit_factor, 2),
            'Max_Drawdown_%': round(max_dd, 2),
            'Total_Trades': stats['# Trades']
        })
        
        # ── Export Trade Journal for this iteration ─────────────────────
        try:
            trades_df = stats['_trades']
            if not trades_df.empty:
                trades_df = trades_df.copy()
                
                trades_df['Type'] = trades_df.apply(lambda row: 'Long' if row['Entry_Stop Loss'] < row['EntryPrice'] else 'Short', axis=1)
                
                def get_bos_time(entry_bar):
                    bos_id = df_signals['BOS_ID'].iloc[entry_bar]
                    if bos_id > 0:
                        return (df_signals['BOS_ID'] == bos_id).idxmax()
                    return None
                    
                trades_df['BOS_Occurred_At'] = trades_df['EntryBar'].apply(get_bos_time)
                
                base_journal = pd.DataFrame()
                base_journal['Type'] = trades_df['Type']
                base_journal['BOS_Occurred_At'] = trades_df['BOS_Occurred_At']
                base_journal['Size'] = (trades_df['Size'].abs() / 100.0)
                base_journal['Entry_Price'] = trades_df['EntryPrice']
                base_journal['SL_Price'] = trades_df['Entry_Stop Loss']
                base_journal['TP1_Price'] = trades_df['Entry_TP1']
                base_journal['TP2_Price'] = trades_df['Entry_TP2']
                base_journal['Risk_Amount_$'] = ((trades_df['Size'].abs() * (trades_df['EntryPrice'] - trades_df['Entry_Stop Loss']).abs()) / 100.0)
                base_journal['PnL'] = (trades_df['PnL'] / 100.0)
                base_journal['Fib_50_Price'] = trades_df['Entry_Entry_50']
                base_journal['Fib_75_Price'] = trades_df['Entry_Entry_75']
                
                journal = base_journal.groupby(['BOS_Occurred_At', 'Entry_Price', 'Type'], as_index=False, dropna=False).agg({
                    'Size': 'sum',
                    'SL_Price': 'first',
                    'TP1_Price': 'first',
                    'TP2_Price': 'first',
                    'Risk_Amount_$': 'sum',
                    'PnL': 'sum',
                    'Fib_50_Price': 'first',
                    'Fib_75_Price': 'first'
                })
                
                ordered_cols = ['Type', 'BOS_Occurred_At', 'Size', 'Entry_Price', 'SL_Price', 
                                'TP1_Price', 'TP2_Price', 'Risk_Amount_$', 'PnL', 
                                'Fib_50_Price', 'Fib_75_Price']
                journal = journal[ordered_cols].sort_values('BOS_Occurred_At').reset_index(drop=True)
                journal.insert(0, 'SetupID', journal.index + 1)
                
                journal['Size'] = journal['Size'].round(4)
                journal['Risk_Amount_$'] = journal['Risk_Amount_$'].round(2)
                journal['PnL'] = journal['PnL'].round(2)
                
                import os
                journal_path = os.path.join(os.path.dirname(__file__), "..", "outputs", "journals", f"trade_journal_swing_{slen}.csv")
                journal.to_csv(journal_path, index=False)
                print(f"Saved journal: {journal_path}")
        except Exception as e:
            print(f"Could not save journal for {slen}: {e}")

        
    results_df = pd.DataFrame(results)
    
    print("\n" + "="*60)
    print(" OPTIMIZATION RESULTS")
    print("="*60)
    print(results_df.to_string(index=False))
    
    # ── Plotting ───────────────────────────────────────────────
    fig, ax1 = plt.subplots(figsize=(10, 6))
    
    # Plot Net Profit on the left Y-axis
    color = 'tab:blue'
    ax1.set_xlabel('Swing Length')
    ax1.set_ylabel('Net Profit ($)', color=color)
    ax1.plot(results_df['Swing_Length'], results_df['Net_Profit_$'], marker='o', color=color, linewidth=2, label='Net Profit ($)')
    ax1.tick_params(axis='y', labelcolor=color)
    ax1.grid(True, linestyle='--', alpha=0.6)
    
    # Plot Win Rate on the right Y-axis
    ax2 = ax1.twinx()
    color = 'tab:green'
    ax2.set_ylabel('Win Rate (%)', color=color)
    ax2.plot(results_df['Swing_Length'], results_df['Win_Rate_%'], marker='s', color=color, linestyle='--', linewidth=2, label='Win Rate (%)')
    ax2.tick_params(axis='y', labelcolor=color)
    
    # Title and layout
    plt.title("Strategy Performance vs Swing Length (1-Minute Gold)")
    fig.tight_layout()
    
    # Combined legend
    lines, labels = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines + lines2, labels + labels2, loc='upper left')
    
    # Save the plot
    import os
    plot_filename = os.path.join(os.path.dirname(__file__), "..", "outputs", "charts", "swing_length_optimization.png")
    plt.savefig(plot_filename, dpi=300, bbox_inches='tight')
    print(f"\n[SUCCESS] Plot saved as {plot_filename}")

if __name__ == "__main__":
    test_swing_lengths()
