# strategy.py — Pure signal engine: Swings → BOS → Fib zones
#
# This module contains ZERO backtesting logic.  It takes a raw OHLCV
# DataFrame and returns the same DataFrame enriched with columns that
# describe every detected setup (entry levels, SL, TPs, etc.).

import numpy as np
import pandas as pd
import pytz

from config import StrategyConfig


# ═══════════════════════════════════════════════════════════════════════
#  Time window filter
# ═══════════════════════════════════════════════════════════════════════

def is_valid_time_window(timestamp, config: StrategyConfig) -> bool:
    """
    Returns True if *timestamp* falls inside any of the configured session
    windows. Uses session_windows [(start_h, end_h), ...] if set, otherwise
    falls back to the legacy trading_start_hour / trading_end_hour range.
    """
    eastern = pytz.timezone(config.timezone)

    if timestamp.tzinfo is not None:
        ts = timestamp.astimezone(eastern)
    else:
        ts = pytz.utc.localize(timestamp).astimezone(eastern)

    # Use precision session windows if configured
    if config.session_windows:
        return any(start <= ts.hour < end for start, end in config.session_windows)

    # Fallback: legacy single window
    return config.trading_start_hour <= ts.hour < config.trading_end_hour


# ═══════════════════════════════════════════════════════════════════════
#  Swing detection
# ═══════════════════════════════════════════════════════════════════════

def identify_swings(df: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    """
    Marks Swing Highs and Swing Lows using a symmetric window of
    *swing_length* candles on each side.
    """
    n = config.swing_length
    df["Swing_High"] = np.nan
    df["Swing_Low"] = np.nan

    highs = df["High"].values
    lows = df["Low"].values

    for i in range(n, len(df) - n):
        window_highs = highs[i - n : i + n + 1]
        window_lows = lows[i - n : i + n + 1]

        if highs[i] == window_highs.max():
            df.iat[i, df.columns.get_loc("Swing_High")] = highs[i]

        if lows[i] == window_lows.min():
            df.iat[i, df.columns.get_loc("Swing_Low")] = lows[i]

    # Create shifted columns to avoid lookahead bias. 
    # A swing high at index i is not confirmed until index i + n.
    # Therefore, we shift the Swing_High signal forward by n bars before ffill.
    df["Last_Swing_High"] = df["Swing_High"].shift(n).ffill()
    df["Last_Swing_Low"] = df["Swing_Low"].shift(n).ffill()

    return df


# ═══════════════════════════════════════════════════════════════════════
#  Liquidity sweep detection (optional)
# ═══════════════════════════════════════════════════════════════════════

def _detect_sweep(df: pd.DataFrame, current_idx: int, direction: int) -> bool:
    """
    If direction == -1 (Bearish BOS), checks if the most recent Swing High 
    exceeded the one before it (liquidity swept above prior high).
    
    If direction == 1 (Bullish BOS), checks if the most recent Swing Low
    undercut the one before it (liquidity swept below prior low).
    """
    if direction == -1:
        col = df.columns.get_loc("Swing_High")
    else:
        col = df.columns.get_loc("Swing_Low")

    found = []
    for j in range(current_idx, -1, -1):
        val = df.iat[j, col]
        if not np.isnan(val):
            found.append(val)
            if len(found) == 2:
                break

    if len(found) < 2:
        return False  # Not enough history

    most_recent, prior = found[0], found[1]
    if direction == -1:
        return most_recent > prior  # Bearish sweep = new high exceeded old high
    else:
        return most_recent < prior  # Bullish sweep = new low undercut old low


# ═══════════════════════════════════════════════════════════════════════
#  Fibonacci level calculation
# ═══════════════════════════════════════════════════════════════════════

def calculate_fib_levels(start_price: float, end_price: float,
                         config: StrategyConfig, direction: int) -> dict:
    """
    Draws structural Fib zones based on the direction of the breakout move.
    
    direction == -1 (Short): 
        Move is from peak (start_price) down to trough (end_price).
        Entry Fibs retrace upwards. Targets extend downwards.
        
    direction == 1 (Long):
        Move is from trough (start_price) up to peak (end_price).
        Entry Fibs retrace downwards. Targets extend upwards.
    """
    move_range = abs(end_price - start_price)

    if direction == -1:
        # Bearish setup
        return {
            "StopLoss":  start_price, # peak
            "Entry_1":   end_price + (move_range * config.entry_1_fib),
            "Entry_2":   end_price + (move_range * config.entry_2_fib),
            "Finish":    end_price, # trough
            "TP1":       end_price - (move_range * config.tp1_fib),
            "TP2":       end_price - (move_range * config.tp2_fib),
        }
    else:
        # Bullish setup
        return {
            "StopLoss":  start_price, # trough
            "Entry_1":   end_price - (move_range * config.entry_1_fib),
            "Entry_2":   end_price - (move_range * config.entry_2_fib),
            "Finish":    end_price, # peak
            "TP1":       end_price + (move_range * config.tp1_fib),
            "TP2":       end_price + (move_range * config.tp2_fib),
        }


# ═══════════════════════════════════════════════════════════════════════
#  BOS detection + setup mapping
# ═══════════════════════════════════════════════════════════════════════

def detect_bos_and_setup(df: pd.DataFrame,
                         config: StrategyConfig) -> pd.DataFrame:
    """
    Scans for bearish Break of Structure (close < last swing low) and
    writes the Fib zone columns for every bar where a setup is active.

    Added columns
    ─────────────
    Setup_Active   bool    – True while a setup is live
    BOS_ID         int     – unique ID per setup (for tracking in backtest)
    Entry_1        float   – 50 % fib entry price
    Entry_2        float   – 75 % fib entry price
    SL             float   – Stop-loss (swing high / 0-level)
    TP1            float   – Target 1 (–0.565 extension)
    TP2            float   – Target 2 (–1.8 extension)
    """
    # Initialise output columns
    df["Setup_Active"] = False
    df["Direction"] = 0  # 1 for Long, -1 for Short
    df["BOS_ID"] = 0
    df["Entry_1"] = np.nan
    df["Entry_2"] = np.nan
    df["SL"] = np.nan
    df["TP1"] = np.nan
    df["TP2"] = np.nan

    setup_active = False
    setup_direction = 0
    current_fibs: dict = {}
    bos_counter = 0
    was_in_window = False
    current_extreme = np.nan
    setup_start_price = np.nan
    last_broken_swing = np.nan

    close_vals = df["Close"].values
    low_vals = df["Low"].values
    high_vals = df["High"].values
    last_sh = df["Last_Swing_High"].values
    last_sl_vals = df["Last_Swing_Low"].values

    for i in range(1, len(df)):
        in_window = is_valid_time_window(df.index[i], config)

        # ── Time-window boundary: invalidate on exit ────────────────
        if was_in_window and not in_window:
            setup_active = False
        was_in_window = in_window

        if not in_window:
            continue

        current_close = close_vals[i]
        prev_swing_low = last_sl_vals[i - 1]
        prev_swing_high = last_sh[i - 1]

        # ── Check for BOS ───────────────────────────────────────────
        is_bearish_bos = current_close < prev_swing_low
        is_bullish_bos = current_close > prev_swing_high

        # Direction filter (Rule 3: downtrend smooth, uptrend has traps)
        df_mode = config.direction_filter.lower()
        if df_mode == "short_only":
            is_bullish_bos = False
        elif df_mode == "long_only":
            is_bearish_bos = False

        if is_bearish_bos:
            # Only process if sweeping is valid
            if config.require_sweep and not _detect_sweep(df, i, direction=-1):
                pass  # Skip — no sweep detected
            else:
                peak = prev_swing_high

                # ── BOS Candle Momentum Filter ───────────────────────────
                candle_range = high_vals[i] - low_vals[i]
                candle_body = abs(close_vals[i] - df["Open"].values[i])
                weak_candle = candle_range > 0 and (candle_body / candle_range) < config.bos_body_ratio

                if weak_candle:
                    pass  # Skip — doji / indecision BOS candle
                
                # Are we continuing the same breakout or starting a new one?
                elif setup_active and setup_direction == -1 and prev_swing_low == last_broken_swing:
                    # Update trough if we go lower
                    if low_vals[i] < current_extreme:
                        current_extreme = low_vals[i]
                        # Recalculate fibs
                        current_fibs = calculate_fib_levels(peak, current_extreme, config, -1)
                        current_fibs["bos_id"] = bos_counter
                else:
                    # Starting a completely new bearish BOS 
                    trough = low_vals[i]

                    if np.isnan(peak) or np.isnan(trough) or peak <= trough:
                        pass
                    else:
                        # Filter out tiny / noisy setups
                        if (peak - trough) >= config.min_bos_move:
                            bos_counter += 1
                            setup_direction = -1
                            current_extreme = trough
                            setup_start_price = peak
                            last_broken_swing = prev_swing_low
                            current_fibs = calculate_fib_levels(peak, trough, config, -1)
                            current_fibs["bos_id"] = bos_counter
                            setup_active = True

        elif is_bullish_bos:
            # Only process if sweeping is valid
            if config.require_sweep and not _detect_sweep(df, i, direction=1):
                pass  # Skip — no sweep detected
            else:
                trough = prev_swing_low

                # ── BOS Candle Momentum Filter ───────────────────────────
                candle_range = high_vals[i] - low_vals[i]
                candle_body = abs(close_vals[i] - df["Open"].values[i])
                weak_candle = candle_range > 0 and (candle_body / candle_range) < config.bos_body_ratio

                if weak_candle:
                    pass  # Skip — doji / indecision BOS candle

                # Are we continuing the same breakout or starting a new one?
                elif setup_active and setup_direction == 1 and prev_swing_high == last_broken_swing:
                    # Update peak if we go higher
                    if high_vals[i] > current_extreme:
                        current_extreme = high_vals[i]
                        # Recalculate fibs
                        current_fibs = calculate_fib_levels(trough, current_extreme, config, 1)
                        current_fibs["bos_id"] = bos_counter
                else:
                    # Starting a completely new bullish BOS
                    peak = high_vals[i]

                    if np.isnan(trough) or np.isnan(peak) or peak <= trough:
                        pass
                    else:
                        # Filter out tiny / noisy setups
                        if (peak - trough) >= config.min_bos_move:
                            bos_counter += 1
                            setup_direction = 1
                            current_extreme = peak
                            setup_start_price = trough
                            last_broken_swing = prev_swing_high
                            current_fibs = calculate_fib_levels(trough, peak, config, 1)
                            current_fibs["bos_id"] = bos_counter
                            setup_active = True

        # ── Invalidate if price blows through the SL before entry ───
        if setup_active and current_fibs:
            if setup_direction == -1 and high_vals[i] > current_fibs["StopLoss"]:
                setup_active = False
                current_fibs = {}
            elif setup_direction == 1 and low_vals[i] < current_fibs["StopLoss"]:
                setup_active = False
                current_fibs = {}

        # ── Write active setup levels to the row ────────────────────
        if setup_active and current_fibs:
            idx = df.index[i]
            df.at[idx, "Setup_Active"] = True
            df.at[idx, "Direction"] = setup_direction
            df.at[idx, "BOS_ID"] = current_fibs["bos_id"]
            df.at[idx, "Entry_1"] = current_fibs["Entry_1"]
            df.at[idx, "Entry_2"] = current_fibs["Entry_2"]
            df.at[idx, "SL"] = current_fibs["StopLoss"]
            df.at[idx, "TP1"] = current_fibs["TP1"]
            df.at[idx, "TP2"] = current_fibs["TP2"]

    return df


# ═══════════════════════════════════════════════════════════════════════
#  Master entry point
# ═══════════════════════════════════════════════════════════════════════

def run_strategy(df: pd.DataFrame,
                 config: StrategyConfig) -> pd.DataFrame:
    """
    Full pipeline:  identify swings → detect BOS → map Fib zones.
    Returns the enriched DataFrame ready for backtesting.
    """
    print("Identifying swing structure ...")
    df = identify_swings(df, config)

    print("Scanning for Break of Structure ...")
    df = detect_bos_and_setup(df, config)

    total_setups = df["BOS_ID"].nunique() - (1 if 0 in df["BOS_ID"].values else 0)
    active_bars = df["Setup_Active"].sum()
    print(f"  - Total candles processed : {len(df)}")
    print(f"  - Unique BOS setups found : {total_setups}")
    print(f"  - Bars with active setup  : {active_bars}")

    return df
