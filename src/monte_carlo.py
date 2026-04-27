import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import os
import json

def run_all_monte_carlo(num_simulations=1000, trades_per_sim=100, starting_balance=1000.0):
    swing_lengths = list(range(10, 110, 10))
    
    all_results = {}
    
    for slen in swing_lengths:
        csv_path = os.path.join(os.path.dirname(__file__), "..", "outputs", "journals", f"trade_journal_swing_{slen}.csv")
        if not os.path.exists(csv_path):
            print(f"File not found: {csv_path}. Skipping.")
            continue
            
        df = pd.read_csv(csv_path)
        if 'PnL' not in df.columns:
            print(f"Error: 'PnL' column not found in {csv_path}. Skipping.")
            continue
            
        pnl_values = df['PnL'].values
        
        if len(pnl_values) == 0:
            print(f"No trades found in {csv_path}. Skipping.")
            continue
            
        print(f"\nRunning {num_simulations} simulations for Swing Length {slen}...")
        
        equity_curves = np.zeros((num_simulations, trades_per_sim + 1))
        equity_curves[:, 0] = starting_balance
        
        for i in range(num_simulations):
            random_trades = np.random.choice(pnl_values, size=trades_per_sim, replace=True)
            equity_curves[i, 1:] = starting_balance + np.cumsum(random_trades)
            
        final_equities = equity_curves[:, -1]
        median_final = np.median(final_equities)
        pct_5 = np.percentile(final_equities, 5)
        pct_95 = np.percentile(final_equities, 95)
        
        ruin_count = np.sum(np.any(equity_curves <= (starting_balance * 0.5), axis=1))
        risk_of_ruin_pct = (ruin_count / num_simulations) * 100
        
        all_results[str(slen)] = {
            "median": round(median_final, 2),
            "pct_5": round(pct_5, 2),
            "pct_95": round(pct_95, 2),
            "risk_ruin": round(risk_of_ruin_pct, 2)
        }
        
        # Plotting
        plt.figure(figsize=(12, 7))
        num_to_plot = min(200, num_simulations)
        for i in range(num_to_plot):
            plt.plot(equity_curves[i], color='gray', alpha=0.1, linewidth=1)
            
        median_curve = np.median(equity_curves, axis=0)
        pct5_curve = np.percentile(equity_curves, 5, axis=0)
        pct95_curve = np.percentile(equity_curves, 95, axis=0)
        
        plt.plot(median_curve, color='blue', linewidth=3, label='Median')
        plt.plot(pct5_curve, color='red', linewidth=2, linestyle='--', label='5th Percentile')
        plt.plot(pct95_curve, color='green', linewidth=2, linestyle='--', label='95th Percentile')
        
        plt.axhline(y=starting_balance, color='black', linestyle=':', linewidth=2, label='Starting Balance')
        
        plt.title(f"Monte Carlo Equity Simulation: Swing Length {slen}")
        plt.xlabel("Number of Trades")
        plt.ylabel("Account Equity ($)")
        plt.legend(loc="upper left")
        plt.grid(True, linestyle='--', alpha=0.6)
        
        out_file = os.path.join(os.path.dirname(__file__), "..", "outputs", "charts", f"mc_swing_{slen}.png")
        plt.savefig(out_file, dpi=300, bbox_inches='tight')
        plt.close() # Close figure to free memory
        print(f"Saved graph to {out_file}")

    # Save metrics to JSON for the dashboard
    json_path = os.path.join(os.path.dirname(__file__), "..", "outputs", "metrics", "mc_results.json")
    with open(json_path, 'w') as f:
        json.dump(all_results, f, indent=4)
    print("\n[SUCCESS] Saved metrics to mc_results.json")

if __name__ == "__main__":
    run_all_monte_carlo()
