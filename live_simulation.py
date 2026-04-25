import collections
import numpy as np
import pandas as pd
from datetime import datetime

from config import StrategyConfig
from data_loader import load_data
from strategy import is_valid_time_window, calculate_fib_levels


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

    def on_candle(self, timestamp: datetime, open_price: float, high: float, low: float, close: float):
        """Processes exactly one candle as it arrives."""
        
        # 1. Store candle in rolling buffer
        self.candle_buffer.append({"ts": timestamp, "O": open_price, "H": high, "L": low, "C": close})
        
        # 2. Check for newly confirmed swings (delayed by 'n' candles)
        if len(self.candle_buffer) == self.buffer_size:
            middle_idx = self.n
            middle_candle = self.candle_buffer[middle_idx]
            
            highs = [c["H"] for c in self.candle_buffer]
            lows = [c["L"] for c in self.candle_buffer]
            
            # Did the middle candle form a peak?
            if middle_candle["H"] == max(highs):
                if self.last_sh != middle_candle["H"]:  # Prevent duplicate logging
                    self.prior_sh = self.last_sh
                    self.last_sh = middle_candle["H"]
                    print(f"[{timestamp}] [SWING HIGH] Confirmed Swing High at {self.last_sh:.2f} (Occurred at {middle_candle['ts']})")
                    self.stats["swings_found"] += 1
                    
            # Did the middle candle form a trough?
            if middle_candle["L"] == min(lows):
                if self.last_sl != middle_candle["L"]:
                    self.prior_sl = self.last_sl
                    self.last_sl = middle_candle["L"]
                    print(f"[{timestamp}] [SWING LOW] Confirmed Swing Low at {self.last_sl:.2f} (Occurred at {middle_candle['ts']})")
                    self.stats["swings_found"] += 1

        # 3. Time Window Check
        in_window = is_valid_time_window(timestamp, self.config)
        if not in_window:
            if self.setup_active:
                print(f"[{timestamp}] [TIME] Time window closed. Invalidating active setup.")
                self.setup_active = False
                self.open_orders = False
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
                
                # Continuing existing breakout vs starting new one
                if self.setup_active and self.direction == -1 and self.last_sl == self.last_broken_swing:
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
                        self.stats["bos_detected"] += 1
                        
                        print(f"       -> Stop Loss: {self.current_fibs['StopLoss']:.2f}")
                        print(f"       -> Limit Sell (50%): {self.current_fibs['Entry_1']:.2f}")
                        print(f"       -> Limit Sell (75%): {self.current_fibs['Entry_2']:.2f}")

        elif is_bullish_bos:
            if not self.config.require_sweep or self._detect_sweep(1):
                trough = self.last_sl
                
                if self.setup_active and self.direction == 1 and self.last_sh == self.last_broken_swing:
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
                
                if entry1_hit:
                    print(f"[{timestamp}] [EXECUTION] Limit Order hit at {self.current_fibs['Entry_1']:.2f}! Trade is LIVE.")
                    self.open_orders = False # Stop looking for initial entries for simplicity
                    self.stats["trades_triggered"] += 1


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
