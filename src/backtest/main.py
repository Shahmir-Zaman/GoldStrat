# main.py — Backtesting.py Strategy class + execution + plotting
#
# Uses the signal-enriched DataFrame from strategy.py and executes
# trades via backtesting.py with partial-close management:
#   • 75 % of position closes at TP1
#   • SL moves to breakeven on the remaining 25 %
#   • 25 % runs to TP2

import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from backtesting import Backtest, Strategy

from core.config import StrategyConfig
from core.data_loader import load_data
from core.strategy import run_strategy
from core.mtf_strategy import run_mtf_strategy
import numpy as np


# ─────────────────────────────────────────────────────────────────────
#  Helper for backtesting.py indicator plotting
# ─────────────────────────────────────────────────────────────────────

def _passthrough(series):
    """Identity function — backtesting.py requires a callable for self.I()."""
    return series


# ─────────────────────────────────────────────────────────────────────
#  Backtesting.py Strategy
# ─────────────────────────────────────────────────────────────────────

class SMCGoldBOS(Strategy):
    """
    Bearish SMC strategy.

    For each new BOS setup detected in the pre-computed signal columns,
    the strategy:
      1.  Places 4 limit-sell orders (2 entries × 2 portions each):
            - Entry 1 (50 % fib)  →  75 % portion targeting TP1
            - Entry 1 (50 % fib)  →  25 % portion targeting TP2
            - Entry 2 (75 % fib)  →  75 % portion targeting TP1
            - Entry 2 (75 % fib)  →  25 % portion targeting TP2
      2.  When TP1 portions close, moves SL of the paired TP2 portions
          to breakeven (the entry price).
    """

    # Class-level parameters (tunable from Backtest constructor or .optimize())
    risk_pct = StrategyConfig().risk_pct
    tp1_close_pct = StrategyConfig().tp1_close_pct

    def init(self):
        # ── Chart overlays ──────────────────────────────────────────
        self.I(_passthrough, self.data.Last_Swing_High,
               name="Swing High", overlay=True, color="#4A90D9")
        self.I(_passthrough, self.data.Last_Swing_Low,
               name="Swing Low", overlay=True, color="#9B59B6")

        self.I(_passthrough, self.data.SL,
               name="Stop Loss", overlay=True, color="#E74C3C")
        self.I(_passthrough, self.data.Entry_1,
               name="Entry_50", overlay=True, color="#2ECC71")
        self.I(_passthrough, self.data.Entry_2,
               name="Entry_75", overlay=True, color="#F39C12")
        self.I(_passthrough, self.data.TP1,
               name="TP1", overlay=True, color="#E67E22")
        self.I(_passthrough, self.data.TP2,
               name="TP2", overlay=True, color="#1ABC9C")

        # ── Internal bookkeeping ────────────────────────────────────
        self._last_bos_id = 0

        # Maps a TP2-targeting trade → its entry price (for breakeven)
        # We check closed trades each bar to trigger the SL move.
        self._tp2_entry_prices: dict = {}  # trade_id → entry_price
        self._tp1_trade_ids: set = set()
        self._closed_tp1_count = 0

    # ─────────────────────────────────────────────────────────────────
    def next(self):
        bos_id = int(self.data.BOS_ID[-1])
        setup_active = bool(self.data.Setup_Active[-1])
        direction = int(self.data.Direction[-1])

        # ── 1. MANAGE EXISTING TRADES — breakeven after TP1 ────────
        self._manage_breakeven()

        # Initialize tracking vars safely
        if not hasattr(self, '_last_entry_1'):
            self._last_entry_1 = 0.0
            self._bos_filled = False
            self._expected_orders = 0
            self._daily_losses = 0
            self._current_day = None
            self._last_closed_count = 0
            self._daily_lost_bos_ids = set()  # Track which BOS setups already counted as a loss

        # ── DAILY LOSS CIRCUIT BREAKER ─────────────────────────────
        current_bar_time = self.data.index[-1]
        today = current_bar_time.date() if hasattr(current_bar_time, 'date') else None

        # Reset counter on new day
        if today and today != self._current_day:
            self._current_day = today
            self._daily_losses = 0
            self._daily_lost_bos_ids = set()

        # Count newly closed losing SETUPS (not individual tickets)
        # Count loss against the ENTRY day (when the BOS was detected)
        closed_now = len(self.closed_trades)
        if closed_now > self._last_closed_count:
            for trade in self.closed_trades[self._last_closed_count:]:
                if trade.pl < 0:
                    entry_bar = trade.entry_bar
                    if entry_bar < len(self.data.BOS_ID):
                        trade_bos_id = int(self.data.BOS_ID[entry_bar])
                    else:
                        trade_bos_id = -1
                    
                    # Get the entry day of this trade
                    entry_day = self.data.index[entry_bar].date() if entry_bar < len(self.data.index) else None
                    
                    # Only count once per unique BOS setup, attributed to entry day
                    key = (entry_day, trade_bos_id)
                    if key not in self._daily_lost_bos_ids:
                        self._daily_lost_bos_ids.add(key)
                        # Count against today if entered today
                        if entry_day == today:
                            self._daily_losses += 1
            self._last_closed_count = closed_now

        # If daily limit hit, cancel everything and skip
        daily_max = StrategyConfig().daily_max_losses
        if self._daily_losses >= daily_max:
            for order in self.orders:
                if not getattr(order, 'is_contingent', False):
                    order.cancel()
            return

        # ── 2. HANDLE SETUPS ───────────────────────────
        # Note: We deliberately allow concurrent open trades. We merely check if 
        # the CURRENT pending setup has already been filled to avoid replacing limit orders.
        
        if not setup_active:
            # Setup invalidated or expired: always clear zombie entry limit orders
            for order in self.orders:
                if not getattr(order, 'is_contingent', False):
                    order.cancel()
            return
            
        if bos_id > 0:
            sl_price = self.data.SL[-1]
            entry_1 = self.data.Entry_1[-1]
            entry_2 = self.data.Entry_2[-1]
            tp1 = self.data.TP1[-1]
            tp2 = self.data.TP2[-1]

            use_mtf = StrategyConfig().use_mtf_strategy
            if use_mtf:
                if any(v != v for v in (sl_price, entry_1, tp1, tp2)):
                    return
                # Prevent invalid MTF orders if price already blew past TP
                if direction == 1 and tp1 <= entry_1: return
                if direction == -1 and tp1 >= entry_1: return
            else:
                if any(v != v for v in (sl_price, entry_1, entry_2, tp1, tp2)):
                    return

            is_new_bos = (bos_id != self._last_bos_id)
            fibs_changed = (abs(entry_1 - self._last_entry_1) > 0.0001)

            place_orders = False

            if is_new_bos or (fibs_changed and not self._bos_filled):
                self._last_bos_id = bos_id
                self._last_entry_1 = entry_1
                
                if is_new_bos:
                    self._bos_filled = False
                
                # --- ADVANCED TRADE MANAGEMENT (DISABLED FOR COMPARISON) ---
                # for trade in self.trades:
                #     if (trade.is_long and direction == 1) or (trade.is_short and direction == -1):
                #         if trade.is_long:
                #             trade.sl = max(trade.sl, sl_price) if trade.sl else sl_price
                #         else:
                #             trade.sl = min(trade.sl, sl_price) if trade.sl else sl_price
                #         trade.tp = tp2
                #     elif (trade.is_long and direction == -1) or (trade.is_short and direction == 1):
                #         if trade.is_long:
                #             trade.sl = max(trade.sl, entry_1) if trade.sl else entry_1
                #         else:
                #             trade.sl = min(trade.sl, entry_1) if trade.sl else entry_1

                # Clear any lingering entry orders from old setups
                for order in self.orders:
                    if not getattr(order, 'is_contingent', False):
                        order.cancel()
                place_orders = True

            else:
                # Monitor if orders filled
                if not self._bos_filled:
                    current_limit_orders = sum(1 for o in self.orders if not getattr(o, 'is_contingent', False))
                    if current_limit_orders < self._expected_orders:
                        self._bos_filled = True

            # ── 3. PLACE LIMIT ORDERS ───────────────────────────────
            if place_orders:
                # ── Position sizing ─────────────────────────────────────
                total_risk = self.equity * self.risk_pct
                
                use_mtf = StrategyConfig().use_mtf_strategy
                # MTF uses market execution on LTF BOS (1 entry only, risking full 10%)
                half_risk = total_risk if use_mtf else total_risk / 2.0  

                def _round_to_step(target_size: float) -> int:
                    return max(1, int(target_size)) if target_size > 0 else 0

                dist_1 = abs(entry_1 - sl_price) if not np.isnan(entry_1) else 0
                if dist_1 > 0:
                    full_size_1 = half_risk / dist_1
                    size_1_tp1 = _round_to_step(full_size_1 * self.tp1_close_pct)
                    size_1_tp2 = _round_to_step(full_size_1 * (1 - self.tp1_close_pct))
                else:
                    size_1_tp1 = size_1_tp2 = 0

                dist_2 = abs(entry_2 - sl_price) if not np.isnan(entry_2) else 0
                if dist_2 > 0 and not use_mtf:
                    full_size_2 = half_risk / dist_2
                    size_2_tp1 = _round_to_step(full_size_2 * self.tp1_close_pct)
                    size_2_tp2 = _round_to_step(full_size_2 * (1 - self.tp1_close_pct))
                else:
                    size_2_tp1 = size_2_tp2 = 0

                lim_1 = None if use_mtf else entry_1
                lim_2 = None if use_mtf else entry_2

                if direction == -1:
                    if size_1_tp1 > 0: self.sell(limit=lim_1, sl=sl_price, tp=tp1, size=size_1_tp1)
                    if size_1_tp2 > 0: self.sell(limit=lim_1, sl=sl_price, tp=tp2, size=size_1_tp2)
                    if size_2_tp1 > 0: self.sell(limit=lim_2, sl=sl_price, tp=tp1, size=size_2_tp1)
                    if size_2_tp2 > 0: self.sell(limit=lim_2, sl=sl_price, tp=tp2, size=size_2_tp2)
                elif direction == 1:
                    if size_1_tp1 > 0: self.buy(limit=lim_1, sl=sl_price, tp=tp1, size=size_1_tp1)
                    if size_1_tp2 > 0: self.buy(limit=lim_1, sl=sl_price, tp=tp2, size=size_1_tp2)
                    if size_2_tp1 > 0: self.buy(limit=lim_2, sl=sl_price, tp=tp1, size=size_2_tp1)
                    if size_2_tp2 > 0: self.buy(limit=lim_2, sl=sl_price, tp=tp2, size=size_2_tp2)

                self._expected_orders = sum(1 for s in [size_1_tp1, size_1_tp2, size_2_tp1, size_2_tp2] if s > 0)

    # ─────────────────────────────────────────────────────────────────
    def _manage_breakeven(self):
        """
        After a TP1-targeting trade closes in profit, move the SL of
        every remaining open trade to its entry price (breakeven).

        backtesting.py stores closed trades in `self.closed_trades`.
        We compare the count to detect newly closed trades, then scan
        open trades to adjust SL.
        """
        current_closed = len(self.closed_trades)
        if current_closed > self._closed_tp1_count:
            newly_closed = self.closed_trades[self._closed_tp1_count:]
            self._closed_tp1_count = current_closed

            # Find which entry prices just had a successful TP1 closed portion
            breakeven_entries = set()
            for ct in newly_closed:
                if ct.is_short and ct.tp is not None and ct.exit_price <= ct.tp + 0.001:
                    breakeven_entries.add((ct.entry_price, -1))
                elif ct.is_long and ct.tp is not None and ct.exit_price >= ct.tp - 0.001:
                    breakeven_entries.add((ct.entry_price, 1))

            # Move SL to entry ONLY for open trades that share that entry price
            for trade in self.trades:
                if trade.is_short and (trade.entry_price, -1) in breakeven_entries:
                    # Safely move SL to breakeven ONLY if price is currently advantageous
                    if self.data.Close[-1] < trade.entry_price:
                        trade.sl = trade.entry_price
                elif trade.is_long and (trade.entry_price, 1) in breakeven_entries:
                    if self.data.Close[-1] > trade.entry_price:
                        trade.sl = trade.entry_price


# ─────────────────────────────────────────────────────────────────────
#  Main entry point
# ─────────────────────────────────────────────────────────────────────

def main():
    config = StrategyConfig()

    # ── Load data ───────────────────────────────────────────────────
    print("=" * 60)
    print("  SMC Gold BOS Strategy — Backtest")
    print("=" * 60)
    data_res = load_data(config)
    
    # ── Filter dates & Run Strategy ─────────────────────────────────
    if config.use_mtf_strategy:
        htf_df = data_res['htf'].loc['2026-02-13':]
        ltf_df = data_res['ltf'].loc['2026-02-13':]
        print(f"Data loaded: {len(ltf_df)} LTF candles, {len(htf_df)} HTF candles")
        processed = run_mtf_strategy(htf_df, ltf_df, config)
    else:
        df = data_res.loc['2026-02-13':]
        print(f"Data loaded: {len(df)} candles  "
              f"({df.index[0]}  to  {df.index[-1]})\n")
        processed = run_strategy(df, config)

    # ── Backtest ────────────────────────────────────────────────────
    print("\nRunning backtest ...")
    bt = Backtest(
        processed,
        SMCGoldBOS,
        cash=config.cash,
        margin=1 / config.leverage,
        commission=config.commission,
        exclusive_orders=False,  # allow multiple concurrent orders
    )

    stats = bt.run()

    # Scale internal cents back to real USD for display
    display_stats = stats.copy()
    for key in ['Equity Final [$]', 'Equity Peak [$]', 'Commissions [$]']:
        if key in display_stats:
            display_stats[key] = display_stats[key] / 100.0

    print("\n" + "=" * 60)
    print("  Backtest Results (Scaled 1:1)")
    print("=" * 60)
    print(display_stats)
    print(display_stats._strategy)

    # ── Export Trade Journal ────────────────────────────────────────
    import pandas as pd
    try:
        trades_df = stats['_trades']
        if not trades_df.empty:
            trades_df = trades_df.copy()
            
            # 1. TradeID
            trades_df['TradeID'] = trades_df.index + 1
            
            # 2. Type (Short or Long)
            trades_df['Type'] = trades_df.apply(lambda row: 'Long' if row['Entry_Stop Loss'] < row['EntryPrice'] else 'Short', axis=1)
            
            # 3. BOS Point
            def get_bos_time(entry_bar):
                bos_id = processed['BOS_ID'].iloc[entry_bar]
                if bos_id > 0:
                    return (processed['BOS_ID'] == bos_id).idxmax()
                return None
                
            trades_df['BOS_Occurred_At'] = trades_df['EntryBar'].apply(get_bos_time)
            
            # 4. Construct Journal DataFrame
            base_journal = pd.DataFrame()
            base_journal['Type'] = trades_df['Type']
            base_journal['BOS_Occurred_At'] = trades_df['BOS_Occurred_At']
            base_journal['Size'] = (trades_df['Size'].abs() / 10000.0)  # internal units -> real lots
            base_journal['Entry_Price'] = trades_df['EntryPrice']
            base_journal['SL_Price'] = trades_df['Entry_Stop Loss']
            base_journal['TP1_Price'] = trades_df['Entry_TP1']
            base_journal['TP2_Price'] = trades_df['Entry_TP2']
            base_journal['Risk_Amount_$'] = ((trades_df['Size'].abs() * (trades_df['EntryPrice'] - trades_df['Entry_Stop Loss']).abs()) / 10000.0)
            base_journal['PnL'] = (trades_df['PnL'] / 10000.0)
            base_journal['Fib_50_Price'] = trades_df['Entry_Entry_50']
            base_journal['Fib_75_Price'] = trades_df['Entry_Entry_75']
            
            # 5. Condense dual ticket entries into a single Setup row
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
            
            # Reorder columns & add SetupID
            ordered_cols = ['Type', 'BOS_Occurred_At', 'Size', 'Entry_Price', 'SL_Price', 
                            'TP1_Price', 'TP2_Price', 'Risk_Amount_$', 'PnL', 
                            'Fib_50_Price', 'Fib_75_Price']
            journal = journal[ordered_cols].sort_values('BOS_Occurred_At').reset_index(drop=True)
            journal.insert(0, 'SetupID', journal.index + 1)
            
            # Clean floating math artifacts
            journal['Size'] = journal['Size'].round(4)
            journal['Risk_Amount_$'] = journal['Risk_Amount_$'].round(2)
            journal['PnL'] = journal['PnL'].round(2)
            
            import os
            journal_path = os.path.join(os.path.dirname(__file__), "..", "..", "outputs", "journals", "trade_journal.csv")
            journal.to_csv(journal_path, index=False)
            
            print(f"\n[SUCCESS] Trade journal successfully saved to: {journal_path}")
            print(f"Total trades logged: {len(journal)}")
            print("Preview of last 3 trades:")
            print(journal.tail(3))
        else:
            print("\n[INFO] Trade journal is empty. No trades logged.")
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"\n[ERROR] Could not save trade journal: {e}")

    # ── Interactive chart (TradingView Canvas — zero lag) ─────────────
    from chart_generator import generate_chart
    generate_chart(processed, stats)


if __name__ == "__main__":
    main()
