import sys
import os
import matplotlib.pyplot as plt
import pandas as pd
from backtesting import Backtest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.config import StrategyConfig
from core.data_loader import load_data
from core.mtf_strategy import run_mtf_strategy
from backtest.main import SMCGoldBOS

def run_optimization():
    config = StrategyConfig()
    
    # Ensure MTF is enabled
    config.use_mtf_strategy = True
    config.backtest_history_candles = 45000  # ~1 month of 1m data
    
    print("=" * 60)
    print("  MTF Swing Length Optimization (1 Month Data)")
    print("=" * 60)
    
    print(f"Loading data (Target: {config.backtest_history_candles} M1 candles)...")
    data_res = load_data(config)
    htf_data_orig = data_res['htf']
    ltf_data_orig = data_res['ltf']
    
    print(f"Data Loaded! LTF Candles: {len(ltf_data_orig)} | HTF Candles: {len(htf_data_orig)}\n")
    
    n_values = [5, 10, 20, 40, 60]
    results = []
    
    for n in n_values:
        print(f"Testing Swing Length (n) = {n} ...")
        config.swing_length = n
        
        # We must copy the dataframes so we don't overwrite the columns repeatedly
        htf_df = htf_data_orig.copy()
        ltf_df = ltf_data_orig.copy()
        
        processed = run_mtf_strategy(htf_df, ltf_df, config)
        
        bt = Backtest(
            processed,
            SMCGoldBOS,
            cash=config.cash,
            margin=1 / config.leverage,
            commission=config.commission,
            exclusive_orders=False
        )
        
        stats = bt.run()
        
        results.append({
            "Swing_Length": n,
            "Total_Trades": stats.get("# Trades", 0),
            "Win_Rate_%": stats.get("Win Rate [%]", 0.0),
            "Return_%": stats.get("Return [%]", 0.0),
            "Max_Drawdown_%": stats.get("Max. Drawdown [%]", 0.0)
        })
        
    # --- Generate Journal / Report ---
    results_df = pd.DataFrame(results)
    print("\n" + "=" * 60)
    print("  OPTIMIZATION RESULTS (Trading Journal)")
    print("=" * 60)
    print(results_df.to_string(index=False))
    
    # --- Plotting ---
    plt.style.use('dark_background')
    fig, ax1 = plt.subplots(figsize=(10, 6))
    
    # Plot Return %
    color = '#1ABC9C'
    ax1.set_xlabel('Swing Length (n)', fontweight='bold')
    ax1.set_ylabel('Return (%)', color=color, fontweight='bold')
    bars = ax1.bar(results_df['Swing_Length'].astype(str), results_df['Return_%'], color=color, alpha=0.7)
    ax1.tick_params(axis='y', labelcolor=color)
    
    # Annotate bars with Total Trades
    for i, bar in enumerate(bars):
        trades = results_df['Total_Trades'].iloc[i]
        height = bar.get_height()
        # Handle negative bars correctly
        y_pos = height + (1 if height >= 0 else -3)
        ax1.text(bar.get_x() + bar.get_width()/2., y_pos,
                f"{trades} trades", ha='center', va='bottom', color='white', fontsize=9)
    
    # Plot Win Rate
    ax2 = ax1.twinx()
    color = '#F39C12'
    ax2.set_ylabel('Win Rate (%)', color=color, fontweight='bold')
    ax2.plot(results_df['Swing_Length'].astype(str), results_df['Win_Rate_%'], color=color, marker='o', linewidth=2)
    ax2.tick_params(axis='y', labelcolor=color)
    
    plt.title('MTF Strategy: Performance by HTF Swing Length (1 Month Data)', fontweight='bold', pad=20)
    
    # Save Plot to outputs
    output_dir = os.path.join(os.path.dirname(__file__), "..", "..", "outputs")
    os.makedirs(output_dir, exist_ok=True)
    plot_path = os.path.join(output_dir, "mtf_optimization.png")
    plt.tight_layout()
    plt.savefig(plot_path)
    print(f"\n[SUCCESS] Optimization plot saved to: {plot_path}")
    
if __name__ == "__main__":
    run_optimization()
