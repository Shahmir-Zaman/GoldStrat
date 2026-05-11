import collections
import json
import os
import numpy as np
import pandas as pd
from datetime import datetime

from core.config import StrategyConfig
from core.data_loader import load_data
from core.strategy import is_valid_time_window, calculate_fib_levels


class LiveSMCBot:
    def __init__(self, config: StrategyConfig):
        self.config = config
        
        # Buffer to hold just enough candles to detect a swing without lookahead
        self.n = config.swing_length
        self.buffer_size = (2 * self.n) + 1
        self.candle_buffer = collections.deque(maxlen=self.buffer_size)
        
        # Track confirmed structural points
        self.last_sh = np.nan
        self.prior_sh = np.nan
        self.last_sl = np.nan
        self.prior_sl = np.nan
        
        # Current setup state
        self.setup_active = False
        self.direction = 0  # 1 = Bullish, -1 = Bearish
        self.current_fibs = {}
        self.current_extreme = np.nan
        self.setup_start = np.nan
        self.last_broken_swing = np.nan
        
        self.open_orders = False
        self.stats = {"swings_found": 0, "bos_detected": 0, "trades_triggered": 0}

        # ── Dashboard state ──────────────────────────────────────────
        self.live_trade = None  # None or Dict: { 'direction', 'fibs', 'open_orders', 'filled' }
        self.chart_candles = collections.deque(maxlen=3000)  # Last 3000 candles for chart
        self.recent_events = collections.deque(maxlen=50)   # Last 50 log events
        self._state_file = os.path.join(
            os.path.dirname(__file__), "..", "..", "outputs", "live_state.json"
        )

    def _emit(self, message: str):
        """Log a message and append to dashboard event feed."""
        print(message)
        self.recent_events.append({"time": datetime.now().strftime('%H:%M:%S'), "msg": message})

    def _write_state(self, timestamp):
        """Dump current bot state to JSON for the live dashboard."""
        def _f(v):
            return None if (v is None or (isinstance(v, float) and np.isnan(v))) else float(v)

        candles = [
            {"time": str(c["ts"]), "open": c["O"], "high": c["H"], "low": c["L"], "close": c["C"]}
            for c in self.chart_candles
        ]
        fibs = {k: _f(v) for k, v in self.current_fibs.items()} if self.current_fibs else {}

        state = {
            "last_updated": str(timestamp),
            "symbol": getattr(self.config, 'mt5_symbol', 'XAUUSDm'),
            "swing_high": _f(self.last_sh),
            "swing_low":  _f(self.last_sl),
            "setup_active": self.setup_active,
            "direction": self.direction,
            "open_orders": self.open_orders,
            "fibs": fibs,
            "live_trade": self.live_trade,
            "stats": self.stats,
            "candles": candles,
            "events": list(self.recent_events),
        }
        try:
            with open(self._state_file, "w") as f:
                json.dump(state, f)
        except Exception:
            pass  # Never crash the bot due to dashboard IO

    def _detect_sweep(self, direction: int) -> bool:
        """Check if the most recent swing swept the one before it."""
        if direction == -1:  # Bearish
            if np.isnan(self.last_sh) or np.isnan(self.prior_sh):
                return False
            return self.last_sh > self.prior_sh
        else:  # Bullish
            if np.isnan(self.last_sl) or np.isnan(self.prior_sl):
                return False
            return self.last_sl < self.prior_sl

    def on_candle(self, timestamp: datetime, open_price: float, high: float, low: float, close: float):  # noqa: E501
        """Processes exactly one candle as it arrives."""
        
        # 1. Store candle in rolling buffers
        self.candle_buffer.append({"ts": timestamp, "O": open_price, "H": high, "L": low, "C": close})
        self.chart_candles.append({"ts": timestamp, "O": open_price, "H": high, "L": low, "C": close})
        
        # 2. Check for newly confirmed swings (delayed by 'n' candles)
        if len(self.candle_buffer) == self.buffer_size:
            middle_idx = self.n
            middle_candle = self.candle_buffer[middle_idx]

            highs = [c["H"] for c in self.candle_buffer]
            lows  = [c["L"] for c in self.candle_buffer]

            left_highs  = highs[:middle_idx]
            right_highs = highs[middle_idx + 1:]
            left_lows   = lows[:middle_idx]
            right_lows  = lows[middle_idx + 1:]

            # LOCAL swing high: middle beats all n candles on BOTH sides (matches backtest)
            if left_highs and right_highs and \
               middle_candle["H"] >= max(left_highs) and \
               middle_candle["H"] >= max(right_highs):
                if self.last_sh != middle_candle["H"]:
                    self.prior_sh = self.last_sh
                    self.last_sh = middle_candle["H"]
                    self._emit(f"[{timestamp}] [SWING HIGH] Confirmed Swing High at {self.last_sh:.2f} (Occurred at {middle_candle['ts']})")
                    self.stats["swings_found"] += 1

            # LOCAL swing low: middle beats all n candles on BOTH sides (matches backtest)
            if left_lows and right_lows and \
               middle_candle["L"] <= min(left_lows) and \
               middle_candle["L"] <= min(right_lows):
                if self.last_sl != middle_candle["L"]:
                    self.prior_sl = self.last_sl
                    self.last_sl = middle_candle["L"]
                    self._emit(f"[{timestamp}] [SWING LOW] Confirmed Swing Low at {self.last_sl:.2f} (Occurred at {middle_candle['ts']})")
                    self.stats["swings_found"] += 1

            # ── Fast-Track Swing Detection ──────────────────────────────────
            # If price moves significantly (e.g. 2x min_bos) away from a potential 
            # swing, we confirm it early (at fast_swing_n instead of n).
            fast_n = self.config.fast_swing_n
            fast_idx = self.buffer_size - 1 - fast_n
            
            if fast_idx > middle_idx:  # Only check candles newer than the standard middle
                f_highs = highs[fast_idx - fast_n : fast_idx + fast_n + 1]
                f_lows  = lows[fast_idx - fast_n : fast_idx + fast_n + 1]
                f_candle = self.candle_buffer[fast_idx]
                
                # Check Fast Swing High
                if f_candle["H"] == max(f_highs):
                    dist = abs(self.candle_buffer[-1]["C"] - f_candle["H"])
                    if dist >= (self.config.min_bos_move * self.config.fast_swing_mult):
                        if self.last_sh != f_candle["H"]:
                            self.prior_sh = self.last_sh
                            self.last_sh = f_candle["H"]
                            self._emit(f"[{timestamp}] [FAST SH] High-Velocity Swing High at {self.last_sh:.2f} (Occurred at {f_candle['ts']})")
                            self.stats["swings_found"] += 1

                # Check Fast Swing Low
                if f_candle["L"] == min(f_lows):
                    dist = abs(self.candle_buffer[-1]["C"] - f_candle["L"])
                    if dist >= (self.config.min_bos_move * self.config.fast_swing_mult):
                        if self.last_sl != f_candle["L"]:
                            self.prior_sl = self.last_sl
                            self.last_sl = f_candle["L"]
                            self._emit(f"[{timestamp}] [FAST SL] High-Velocity Swing Low at {self.last_sl:.2f} (Occurred at {f_candle['ts']})")
                            self.stats["swings_found"] += 1

        # 3. Time Window Check
        in_window = is_valid_time_window(timestamp, self.config)
        if not in_window:
            if self.setup_active:
                self._emit(f"[{timestamp}] [TIME] Time window closed. Invalidating active setup.")
                self.setup_active = False
                self.open_orders = False
            self._write_state(timestamp)
            return  # Skip processing BOS outside trading hours

        # We need at least one confirmed swing to check for BOS
        if np.isnan(self.last_sh) or np.isnan(self.last_sl):
            return

        # 4. Check for Break of Structure (BOS)
        is_bearish_bos = close < self.last_sl
        is_bullish_bos = close > self.last_sh

        if is_bearish_bos:
            if not self.config.require_sweep or self._detect_sweep(-1):
                peak = self.last_sh

                # ── Doji / weak-candle filter (matches backtest bos_body_ratio) ──
                candle_range = high - low
                candle_body = abs(close - open_price)
                weak_candle = candle_range > 0 and (candle_body / candle_range) < self.config.bos_body_ratio

                if weak_candle:
                    pass  # Skip — doji / indecision BOS candle
                # Continuing existing breakout vs starting new one
                elif self.setup_active and self.direction == -1 and self.last_sl == self.last_broken_swing:
                    if low < self.current_extreme:
                        self.current_extreme = low
                        self.current_fibs = calculate_fib_levels(peak, self.current_extreme, self.config, -1)
                        print(f"[{timestamp}] [UPDATE] Bearish move extended down to {low:.2f}. Recalculating Entry Fibs.")
                else:
                    trough = low
                    if not (np.isnan(peak) or peak <= trough) and (peak - trough) >= self.config.min_bos_move:
                        print(f"[{timestamp}] [BOS] BEARISH BOS DETECTED! Price closed at {close:.2f} below Swing Low {self.last_sl:.2f}")
                        self.direction = -1
                        self.current_extreme = trough
                        self.setup_start = peak
                        self.last_broken_swing = self.last_sl
                        self.current_fibs = calculate_fib_levels(peak, self.current_extreme, self.config, -1)
                        self.setup_active = True
                        self.open_orders = True
                        self._sim_e1_filled = False
                        self._sim_e2_filled = False
                        self.stats["bos_detected"] += 1

                        print(f"       -> Stop Loss: {self.current_fibs['StopLoss']:.2f}")
                        print(f"       -> Limit Sell (50%): {self.current_fibs['Entry_1']:.2f}")
                        print(f"       -> Limit Sell (75%): {self.current_fibs['Entry_2']:.2f}")

        elif is_bullish_bos:
            if not self.config.require_sweep or self._detect_sweep(1):
                trough = self.last_sl

                # ── Doji / weak-candle filter (matches backtest bos_body_ratio) ──
                candle_range = high - low
                candle_body = abs(close - open_price)
                weak_candle = candle_range > 0 and (candle_body / candle_range) < self.config.bos_body_ratio

                if weak_candle:
                    pass  # Skip — doji / indecision BOS candle
                elif self.setup_active and self.direction == 1 and self.last_sh == self.last_broken_swing:
                    if high > self.current_extreme:
                        self.current_extreme = high
                        self.current_fibs = calculate_fib_levels(trough, self.current_extreme, self.config, 1)
                        print(f"[{timestamp}] [UPDATE] Bullish move extended up to {high:.2f}. Recalculating Entry Fibs.")
                else:
                    peak = high
                    if not (np.isnan(trough) or peak <= trough) and (peak - trough) >= self.config.min_bos_move:
                        print(f"[{timestamp}] [BOS] BULLISH BOS DETECTED! Price closed at {close:.2f} above Swing High {self.last_sh:.2f}")
                        self.direction = 1
                        self.current_extreme = peak
                        self.setup_start = trough
                        self.last_broken_swing = self.last_sh
                        self.current_fibs = calculate_fib_levels(trough, self.current_extreme, self.config, 1)
                        self.setup_active = True
                        self.open_orders = True
                        self._sim_e1_filled = False
                        self._sim_e2_filled = False
                        self.stats["bos_detected"] += 1

                        print(f"       -> Stop Loss: {self.current_fibs['StopLoss']:.2f}")
                        print(f"       -> Limit Buy (50%): {self.current_fibs['Entry_1']:.2f}")
                        print(f"       -> Limit Buy (75%): {self.current_fibs['Entry_2']:.2f}")

        # 5. Handle Setup Invalidation / Order Execution Simulation
        if self.setup_active and self.open_orders:
            # Check Stop Loss violation
            if (self.direction == -1 and high > self.current_fibs["StopLoss"]) or \
               (self.direction == 1 and low < self.current_fibs["StopLoss"]):
                print(f"[{timestamp}] [INVALID] Setup Invalidated: Price hit Stop Loss level before entry.")
                self.setup_active = False
                self.open_orders = False
            
            # Simulate Limit Order Fills
            else:
                entry1_hit = (self.direction == -1 and high >= self.current_fibs["Entry_1"]) or \
                             (self.direction == 1 and low <= self.current_fibs["Entry_1"])
                
                entry2_hit = (self.direction == -1 and high >= self.current_fibs["Entry_2"]) or \
                             (self.direction == 1 and low <= self.current_fibs["Entry_2"])
                
                if entry1_hit and getattr(self, '_sim_e1_filled', False) is False:
                    self._emit(f"[{timestamp}] [EXECUTION] Limit Order (50%) hit at {self.current_fibs['Entry_1']:.2f}! Trade is LIVE.")
                    self._sim_e1_filled = True
                    self.stats["trades_triggered"] += 1
                    
                if entry2_hit and getattr(self, '_sim_e2_filled', False) is False:
                    self._emit(f"[{timestamp}] [EXECUTION] Limit Order (75%) hit at {self.current_fibs['Entry_2']:.2f}! Trade is LIVE.")
                    self._sim_e2_filled = True
                    self.stats["trades_triggered"] += 1

                if entry1_hit or entry2_hit:
                    self.open_orders = False
                    # Copy to live trade tracking
                    if self.live_trade is None:
                        self.live_trade = {
                            "direction": self.direction,
                            "fibs": self.current_fibs.copy(),
                            "e1_filled": self._sim_e1_filled,
                            "e2_filled": self._sim_e2_filled
                        }
                    else:
                        self.live_trade["e1_filled"] = self._sim_e1_filled
                        self.live_trade["e2_filled"] = self._sim_e2_filled

        # 5.5. Simulate Live Trade Exits (SL / TP2)
        if self.live_trade is not None:
            ldir = self.live_trade["direction"]
            lfibs = self.live_trade["fibs"]
            
            sl_hit = (ldir == -1 and high > lfibs["StopLoss"]) or (ldir == 1 and low < lfibs["StopLoss"])
            tp2_hit = (ldir == -1 and low < lfibs["TP2"]) or (ldir == 1 and high > lfibs["TP2"])
            
            if sl_hit:
                self._emit(f"[{timestamp}] [EXIT] Live Trade hit Stop Loss at {lfibs['StopLoss']:.2f}.")
                self.live_trade = None
            elif tp2_hit:
                self._emit(f"[{timestamp}] [EXIT] Live Trade hit Take Profit 2 at {lfibs['TP2']:.2f}.")
                self.live_trade = None

        # 6. Write dashboard state every candle
        self._write_state(timestamp)


def main():
    print("="*60)
    print("  LIVE TRADING ENGINE SIMULATION (Tick-by-Tick)")
    print("="*60)
    
    config = StrategyConfig()
    
    print("Fetching historical data to use as live feed...")
    df = load_data(config)
    
    print("\nStarting live simulation. Feeding candles one by one...\n")
    
    bot = LiveSMCBot(config)
    
    # Iterate row by row to simulate real-time live data stream
    for timestamp, row in df.iterrows():
        bot.on_candle(
            timestamp=timestamp,
            open_price=row["Open"],
            high=row["High"],
            low=row["Low"],
            close=row["Close"]
        )
        
    print("\n" + "="*60)
    print("  SIMULATION COMPLETE")
    print("="*60)
    print(f"Swings Discovered : {bot.stats['swings_found']}")
    print(f"BOS Detected      : {bot.stats['bos_detected']}")
    print(f"Trades Executed   : {bot.stats['trades_triggered']}")


if __name__ == "__main__":
    main()
