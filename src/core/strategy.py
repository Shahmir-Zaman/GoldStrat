# strategy.py — Pure signal engine: Swings → BOS → Fib zones
import numpy as np
import pandas as pd
import pytz
from core.config import StrategyConfig

# ═══════════════════════════════════════════════════════════════════════
#  Time window filter
# ═══════════════════════════════════════════════════════════════════════

def is_valid_time_window(timestamp, config: StrategyConfig) -> bool:
    h = timestamp.hour
    if config.session_windows:
        for start, end in config.session_windows:
            if start <= h < end: return True
        return False
    return config.trading_start_hour <= h < config.trading_end_hour


# ═══════════════════════════════════════════════════════════════════════
#  Swing detection
# ═══════════════════════════════════════════════════════════════════════

def identify_swings(df: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    n = config.swing_length
    window_size = 2 * n + 1
    
    df["Swing_High"] = np.nan
    df["Swing_Low"] = np.nan
    
    rolling_max = df["High"].rolling(window=window_size, center=True).max()
    df.loc[df["High"] == rolling_max, "Swing_High"] = df["High"]
    
    rolling_min = df["Low"].rolling(window=window_size, center=True).min()
    df.loc[df["Low"] == rolling_min, "Swing_Low"] = df["Low"]

    cur_lsh, cur_lsl = np.nan, np.nan
    lsh_list, lsl_list = [], []
    sh_vals, sl_vals, closes = df["Swing_High"].values, df["Swing_Low"].values, df["Close"].values
    
    fast_n = config.fast_swing_n
    min_dist = config.min_bos_move * config.fast_swing_mult
    
    for i in range(len(df)):
        if i >= n:
            if not np.isnan(sh_vals[i-n]): cur_lsh = sh_vals[i-n]
            if not np.isnan(sl_vals[i-n]): cur_lsl = sl_vals[i-n]
            
        if i >= fast_n:
            if not np.isnan(sh_vals[i-fast_n]):
                if abs(closes[i] - sh_vals[i-fast_n]) >= min_dist: cur_lsh = sh_vals[i-fast_n]
            if not np.isnan(sl_vals[i-fast_n]):
                if abs(closes[i] - sl_vals[i-fast_n]) >= min_dist: cur_lsl = sl_vals[i-fast_n]
        
        lsh_list.append(cur_lsh); lsl_list.append(cur_lsl)

    df["Last_Swing_High"], df["Last_Swing_Low"] = lsh_list, lsl_list
    return df


# ═══════════════════════════════════════════════════════════════════════
#  Liquidity sweep detection
# ═══════════════════════════════════════════════════════════════════════

def _detect_sweep_fast(indices: np.ndarray, values: np.ndarray, current_idx: int, direction: int) -> bool:
    pos = np.searchsorted(indices, current_idx)
    if pos < 2: return False
    last_val, prior_val = values[indices[pos - 1]], values[indices[pos - 2]]
    return (last_val > prior_val) if direction == -1 else (last_val < prior_val)


# ═══════════════════════════════════════════════════════════════════════
#  Fibonacci level calculation
# ═══════════════════════════════════════════════════════════════════════

def calculate_fib_levels(start_price: float, end_price: float, config: StrategyConfig, direction: int) -> dict:
    move_range = abs(end_price - start_price)
    if direction == -1:
        return {
            "StopLoss": start_price, "Finish": end_price,
            "Entry_1": end_price + (move_range * config.entry_1_fib),
            "Entry_2": end_price + (move_range * config.entry_2_fib),
            "TP1": end_price - (move_range * config.tp1_fib),
            "TP2": end_price - (move_range * config.tp2_fib),
        }
    else:
        return {
            "StopLoss": start_price, "Finish": end_price,
            "Entry_1": end_price - (move_range * config.entry_1_fib),
            "Entry_2": end_price - (move_range * config.entry_2_fib),
            "TP1": end_price + (move_range * config.tp1_fib),
            "TP2": end_price + (move_range * config.tp2_fib),
        }


# ═══════════════════════════════════════════════════════════════════════
#  BOS detection + setup mapping
# ═══════════════════════════════════════════════════════════════════════

def detect_bos_and_setup(df: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    open_vals, high_vals, low_vals, close_vals = df["Open"].values, df["High"].values, df["Low"].values, df["Close"].values
    sh_vals, sl_vals = df["Swing_High"].values, df["Swing_Low"].values
    last_sh, last_sl = df["Last_Swing_High"].values, df["Last_Swing_Low"].values
    sh_indices, sl_indices = np.where(~np.isnan(sh_vals))[0], np.where(~np.isnan(sl_vals))[0]
    timestamps = df.index

    out_active, out_dir, out_bos_id = [], [], []
    out_e1, out_e2, out_sl, out_tp1, out_tp2 = [], [], [], [], []

    setup_active, setup_direction, current_fibs, bos_counter = False, 0, {}, 0
    was_in_window, current_extreme, last_broken_swing = False, np.nan, np.nan

    for i in range(len(df)):
        in_window = is_valid_time_window(timestamps[i], config)
        if was_in_window and not in_window: setup_active = False
        was_in_window = in_window

        if not in_window:
            for l in [out_active, out_dir, out_bos_id, out_e1, out_e2, out_sl, out_tp1, out_tp2]: l.append(np.nan if l in [out_e1, out_e2, out_sl, out_tp1, out_tp2] else (0 if l in [out_dir, out_bos_id] else False))
            continue

        curr_close = close_vals[i]
        prev_sl, prev_sh = (last_sl[i-1] if i > 0 else np.nan), (last_sh[i-1] if i > 0 else np.nan)
        is_bear_bos = (curr_close < prev_sl) if not np.isnan(prev_sl) else False
        is_bull_bos = (curr_close > prev_sh) if not np.isnan(prev_sh) else False

        if config.direction_filter.lower() == "short_only": is_bull_bos = False
        elif config.direction_filter.lower() == "long_only": is_bear_bos = False

        if is_bear_bos:
            if not (config.require_sweep and not _detect_sweep_fast(sh_indices, sh_vals, i, -1)):
                peak = prev_sh
                c_range, b_range = high_vals[i] - low_vals[i], abs(curr_close - open_vals[i])
                if c_range > 0 and (b_range / c_range) >= config.bos_body_ratio:
                    if setup_active and setup_direction == -1 and prev_sl == last_broken_swing:
                        if low_vals[i] < current_extreme:
                            current_extreme = low_vals[i]
                            current_fibs = calculate_fib_levels(peak, current_extreme, config, -1)
                            current_fibs["bos_id"] = bos_counter
                    else:
                        trough = low_vals[i]
                        if not np.isnan(trough) and not np.isnan(peak) and peak > trough:
                            if (peak - trough) >= config.min_bos_move:
                                bos_counter += 1; setup_direction = -1; current_extreme = trough; last_broken_swing = prev_sl
                                current_fibs = calculate_fib_levels(peak, trough, config, -1)
                                current_fibs["bos_id"] = bos_counter; setup_active = True
        elif is_bull_bos:
            if not (config.require_sweep and not _detect_sweep_fast(sl_indices, sl_vals, i, 1)):
                trough = prev_sl
                c_range, b_range = high_vals[i] - low_vals[i], abs(curr_close - open_vals[i])
                if c_range > 0 and (b_range / c_range) >= config.bos_body_ratio:
                    if setup_active and setup_direction == 1 and prev_sh == last_broken_swing:
                        if high_vals[i] > current_extreme:
                            current_extreme = high_vals[i]
                            current_fibs = calculate_fib_levels(trough, current_extreme, config, 1)
                            current_fibs["bos_id"] = bos_counter
                    else:
                        peak = high_vals[i]
                        if not np.isnan(trough) and not np.isnan(peak) and peak > trough:
                            if (peak - trough) >= config.min_bos_move:
                                bos_counter += 1; setup_direction = 1; current_extreme = peak; last_broken_swing = prev_sh
                                current_fibs = calculate_fib_levels(trough, peak, config, 1)
                                current_fibs["bos_id"] = bos_counter; setup_active = True

        if setup_active and current_fibs:
            if (setup_direction == -1 and high_vals[i] > current_fibs["StopLoss"]) or (setup_direction == 1 and low_vals[i] < current_fibs["StopLoss"]):
                setup_active = False; current_fibs = {}

        if setup_active and current_fibs:
            out_active.append(True); out_dir.append(setup_direction); out_bos_id.append(current_fibs["bos_id"])
            out_e1.append(current_fibs["Entry_1"]); out_e2.append(current_fibs["Entry_2"]); out_sl.append(current_fibs["StopLoss"])
            out_tp1.append(current_fibs["TP1"]); out_tp2.append(current_fibs["TP2"])
        else:
            out_active.append(False); out_dir.append(0); out_bos_id.append(0)
            for l in [out_e1, out_e2, out_sl, out_tp1, out_tp2]: l.append(np.nan)

    df["Setup_Active"], df["Direction"], df["BOS_ID"] = out_active, out_dir, out_bos_id
    df["Entry_1"], df["Entry_2"], df["SL"], df["TP1"], df["TP2"] = out_e1, out_e2, out_sl, out_tp1, out_tp2
    return df

def run_strategy(df: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    print("Identifying swing structure ...")
    df = identify_swings(df, config)
    print("Scanning for Break of Structure ...")
    df = detect_bos_and_setup(df, config)
    print(f"  - Total candles: {len(df)} | Unique BOS: {df['BOS_ID'].nunique()-1} | Active bars: {df['Setup_Active'].sum()}")
    return df
