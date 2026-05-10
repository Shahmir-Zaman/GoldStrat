# Verify step=1 approach for various SL distances
# With step=1: 1 internal unit = 1 USC per $1 gold move
# 0.01 real lots = 100 USC per $1 move = 100 internal units
# So to convert backtest size to lots: lots = size / 100 * 0.01 = size * 0.0001

cash = 10000
step = 1  # New proposed step
risk_pct = 0.10

print(f"{'SL Dist':>8} {'Full Size':>10} {'TP1(75%)':>10} {'TP2(25%)':>10} {'Risk%':>8} {'Real Lots':>10}")
print("-" * 65)

for sl_dist in [2, 5, 10, 15, 20, 30, 50]:
    half_risk = cash * risk_pct / 2
    full_size = half_risk / sl_dist
    tp1 = int(full_size * 0.75)
    tp2 = int(full_size * 0.25)
    if tp1 == 0 and full_size * 0.75 > 0: tp1 = 1
    if tp2 == 0 and full_size * 0.25 > 0: tp2 = 1
    risk = 2 * (tp1 + tp2) * sl_dist / cash * 100
    # Convert to real lots: total_internal / 100 * 0.01
    real_lots_per_entry = (tp1 + tp2) / 100
    total_real_lots = real_lots_per_entry * 2
    print(f"${sl_dist:>6} {full_size:>10.2f} {tp1:>10} {tp2:>10} {risk:>7.1f}% {total_real_lots:>9.2f}")

print(f"\n--- Spot check: Live bot lot sizes for same SL distances ---")
print(f"{'SL Dist':>8} {'Live Lot':>10} {'Risk%':>8}")
print("-" * 30)
for sl_dist in [2, 5, 10, 15, 20, 30, 50]:
    risk_amount = cash * risk_pct
    raw_lot = (risk_amount / 2.0) / (sl_dist * 100.0)
    lot = round(max(0.01, min(raw_lot, 5.0)), 2)
    risk = 2 * lot * sl_dist * 100 / cash * 100
    print(f"${sl_dist:>6} {lot:>10.2f} {risk:>7.1f}%")

print(f"\n--- KEY INSIGHT ---")
print(f"With step=1, the backtest risk% closely matches the live bot risk%")
print(f"The 'lots' in the backtest are fractional (not broker-executable),")
print(f"but the RISK and PnL are accurate, which is what matters for backtesting.")
print(f"The journal can convert back to real lots for display: lots = internal_size / 10000")
