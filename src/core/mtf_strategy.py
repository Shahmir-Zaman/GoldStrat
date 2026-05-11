import numpy as np
import pandas as pd
from core.config import StrategyConfig
from core.strategy import identify_swings, run_strategy, _detect_sweep_fast

def run_mtf_strategy(htf_df: pd.DataFrame, ltf_df: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    """
    Executes the Multi-Timeframe logic:
    1. Runs the base strategy on HTF to generate Discount Zones.
    2. Forward-fills HTF zones onto the LTF dataframe.
    3. Finds LTF swings.
    4. Arms when LTF price enters HTF Discount Zone.
    5. Executes on LTF BOS/CHoCH in the HTF direction.
    """
    print("  [MTF] Running HTF Strategy for Zones...")
    # 1. Process HTF completely
    htf_df = run_strategy(htf_df, config)
    
    # 2. Align HTF signals to LTF safely (shift 1 to prevent lookahead bias)
    # A 15m candle spanning 10:00 to 10:14 closes at 10:14:59.
    # By shifting 1, the signals generated at 10:14:59 become available to LTF starting 10:15:00.
    print("  [MTF] Aligning HTF zones to LTF candles...")
    htf_signals = htf_df[['Setup_Active', 'Direction', 'Entry_1', 'Entry_2', 'SL', 'TP1', 'TP2']].shift(1)
    
    # Reindex using forward-fill so every LTF minute has the latest HTF state
    # We use merge_asof for robust datetime alignment
    ltf_df = ltf_df.copy()
    ltf_df.index.name = 'Datetime'
    htf_signals.index.name = 'Datetime'
    
    # Prefix HTF columns
    htf_signals.columns = [f"HTF_{c}" for c in htf_signals.columns]
    
    ltf_df = pd.merge_asof(
        ltf_df.sort_index(),
        htf_signals.dropna(subset=["HTF_Setup_Active"]).sort_index(),
        left_index=True,
        right_index=True,
        direction='backward'
    )
    
    # Fill NaNs from merge before they evaluate to True
    ltf_df["HTF_Setup_Active"] = ltf_df["HTF_Setup_Active"].fillna(False).astype(bool)
    ltf_df["HTF_Direction"] = ltf_df["HTF_Direction"].fillna(0).astype(int)
    
    # 3. Find LTF Swings
    print("  [MTF] Identifying LTF Swings...")
    # We might want a smaller swing length for LTF to catch CHoCH faster
    # but we'll use the config for now.
    ltf_df = identify_swings(ltf_df, config)
    
    # 4. LTF Execution Loop
    print("  [MTF] Scanning for LTF Execution (CHoCH/BOS in HTF Zone)...")
    
    open_vals = ltf_df["Open"].values
    high_vals = ltf_df["High"].values
    low_vals = ltf_df["Low"].values
    close_vals = ltf_df["Close"].values
    
    sh_vals = ltf_df["Swing_High"].values
    sl_vals = ltf_df["Swing_Low"].values
    last_sh = ltf_df["Last_Swing_High"].values
    last_sl = ltf_df["Last_Swing_Low"].values
    
    sh_indices = np.where(~np.isnan(sh_vals))[0]
    sl_indices = np.where(~np.isnan(sl_vals))[0]
    
    htf_active = ltf_df["HTF_Setup_Active"].values
    htf_dir = ltf_df["HTF_Direction"].values
    htf_e1 = ltf_df["HTF_Entry_1"].values
    htf_sl = ltf_df["HTF_SL"].values
    htf_tp1 = ltf_df["HTF_TP1"].values
    htf_tp2 = ltf_df["HTF_TP2"].values
    
    # Output columns
    out_active = np.zeros(len(ltf_df), dtype=bool)
    out_dir = np.zeros(len(ltf_df), dtype=int)
    out_bos_id = np.zeros(len(ltf_df), dtype=int)
    
    # Final executed trade fibs
    out_e1_arr = np.full(len(ltf_df), np.nan)
    out_e2_arr = np.full(len(ltf_df), np.nan)
    out_sl_arr = np.full(len(ltf_df), np.nan)
    out_tp1_arr = np.full(len(ltf_df), np.nan)
    out_tp2_arr = np.full(len(ltf_df), np.nan)
    
    is_armed = False
    armed_dir = 0
    trade_active = False
    current_trade_fibs = {}
    bos_counter = 0
    
    for i in range(len(ltf_df)):
        # If HTF setup dies, we disarm and kill active trades if config allows
        if not htf_active[i]:
            is_armed = False
            armed_dir = 0
            if trade_active and config.allow_bos_replacement:
                trade_active = False
                current_trade_fibs = {}
                
        # If we have an active HTF setup, check for Arming condition (entering discount zone)
        if htf_active[i] and not trade_active:
            c_dir = int(htf_dir[i])
            c_e1 = htf_e1[i]
            
            if c_dir == 1: # Bullish HTF
                if low_vals[i] <= c_e1:
                    is_armed = True
                    armed_dir = 1
            elif c_dir == -1: # Bearish HTF
                if high_vals[i] >= c_e1:
                    is_armed = True
                    armed_dir = -1
                    
        # If Armed, look for LTF BOS/CHoCH in the HTF direction
        if is_armed and not trade_active:
            curr_close = close_vals[i]
            prev_sl = last_sl[i-1] if i > 0 else np.nan
            prev_sh = last_sh[i-1] if i > 0 else np.nan
            
            is_bear_bos = (curr_close < prev_sl) if not np.isnan(prev_sl) else False
            is_bull_bos = (curr_close > prev_sh) if not np.isnan(prev_sh) else False
            
            # Filter by body ratio
            c_range = high_vals[i] - low_vals[i]
            b_range = abs(curr_close - open_vals[i])
            valid_body = (c_range > 0) and ((b_range / c_range) >= config.bos_body_ratio)
            
            trigger = False
            
            if armed_dir == 1 and is_bull_bos and valid_body:
                if not config.require_sweep or _detect_sweep_fast(sl_indices, sl_vals, i, 1):
                    trigger = True
            elif armed_dir == -1 and is_bear_bos and valid_body:
                if not config.require_sweep or _detect_sweep_fast(sh_indices, sh_vals, i, -1):
                    trigger = True
                    
            if trigger:
                bos_counter += 1
                trade_active = True
                is_armed = False # Disarm once triggered
                
                # Setup trade parameters using HTF SL and TP, but current price as Entry
                # This creates a "market execution" mapping for backtesting.py
                current_trade_fibs = {
                    "bos_id": bos_counter,
                    "direction": armed_dir,
                    "Entry_1": close_vals[i], # Execute immediately at LTF BOS close
                    "Entry_2": np.nan,        # No secondary entry for MTF execution
                    "StopLoss": htf_sl[i],    # HTF Stop Loss
                    "TP1": htf_tp1[i],        # HTF Take Profit 1
                    "TP2": htf_tp2[i]         # HTF Take Profit 2
                }
                print(f"  [MTF TRIGGER] {ltf_df.index[i]} | Dir: {armed_dir} | Entry: {close_vals[i]:.2f} | SL: {htf_sl[i]:.2f}")
                
        # Manage active trade termination (SL or TP hit)
        if trade_active:
            tdir = current_trade_fibs["direction"]
            tsl = current_trade_fibs["StopLoss"]
            if (tdir == 1 and low_vals[i] < tsl) or (tdir == -1 and high_vals[i] > tsl):
                trade_active = False
                current_trade_fibs = {}
                
        # Populate output arrays
        if trade_active:
            out_active[i] = True
            out_dir[i] = current_trade_fibs["direction"]
            out_bos_id[i] = current_trade_fibs["bos_id"]
            out_e1_arr[i] = current_trade_fibs["Entry_1"]
            out_e2_arr[i] = current_trade_fibs["Entry_2"]
            out_sl_arr[i] = current_trade_fibs["StopLoss"]
            out_tp1_arr[i] = current_trade_fibs["TP1"]
            out_tp2_arr[i] = current_trade_fibs["TP2"]
            
    # Assign to LTF dataframe mimicking standard strategy output
    ltf_df["Setup_Active"] = out_active
    ltf_df["Direction"] = out_dir
    ltf_df["BOS_ID"] = out_bos_id
    ltf_df["Entry_1"] = out_e1_arr
    ltf_df["Entry_2"] = out_e2_arr
    ltf_df["SL"] = out_sl_arr
    ltf_df["TP1"] = out_tp1_arr
    ltf_df["TP2"] = out_tp2_arr
    
    print(f"  [MTF] Total executed trades: {bos_counter}")
    return ltf_df
