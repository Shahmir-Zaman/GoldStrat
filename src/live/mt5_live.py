import time
import pandas as pd
from datetime import datetime
import MetaTrader5 as mt5
import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from core.config import StrategyConfig
from live.live_simulation import LiveSMCBot
from core.strategy import is_valid_time_window, calculate_fib_levels

def cancel_all_magic_orders(config):
    orders = mt5.orders_get(symbol=config.mt5_symbol)
    if orders:
        for o in orders:
            if o.magic == config.mt5_magic_number:
                mt5.order_send({"action": mt5.TRADE_ACTION_REMOVE, "order": o.ticket})

def calculate_dynamic_lot_size(config, entry_price, sl_price):
    """Calculates lot size based on account equity, risk %, and SL distance."""
    account_info = mt5.account_info()
    if account_info is None:
        return 0.01
    
    # 1. Total amount to risk (e.g. 10% of 10,000 cents = 1,000 cents)
    risk_amount = account_info.equity * config.risk_pct
    
    # 2. Distance to SL in points (e.g. $2.00 move = 200 points on 2-digit gold)
    sl_dist = abs(entry_price - sl_price)
    if sl_dist == 0: return 0.01

    # 3. Get symbol info for tick value
    # For gold, 1 lot usually means $1.00 profit per $1.00 move (1.0 tick value)
    symbol_info = mt5.symbol_info(config.mt5_symbol)
    if symbol_info is None: return 0.01
    
    # Formula: Risk / (SL Distance * Tick Value)
    # We divide by 2 because we open TWO orders (Entry 1 and Entry 2) 
    # to share the total 10% risk.
    raw_lot = (risk_amount / 2.0) / (sl_dist * 100.0) # Assuming 1 lot = $100 per $1 move
    
    # Round to 0.01 and clamp between min/max
    lot = round(raw_lot, 2)
    return max(0.01, min(lot, 5.0)) # Hard cap at 5.0 lots for safety

def place_setup_orders(bot, config):
    fibs = bot.current_fibs
    order_type = mt5.ORDER_TYPE_BUY_LIMIT if bot.direction == 1 else mt5.ORDER_TYPE_SELL_LIMIT
    
    # Calculate volume dynamically for this specific SL distance
    volume = calculate_dynamic_lot_size(config, fibs["Entry_1"], fibs["StopLoss"])
    print(f"[MT5] Risking {config.risk_pct*100}% | Calculated Lot Size: {volume}")

    tickets = []
    for i, entry_key in enumerate(["Entry_1", "Entry_2"]):
        tp_key = "TP1" if i == 0 else "TP2"
        req = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": config.mt5_symbol,
            "volume": volume,
            "type": order_type,
            "price": fibs[entry_key],
            "sl": fibs["StopLoss"],
            "tp": fibs[tp_key],
            "magic": config.mt5_magic_number,
            "comment": f"GoldStrat {entry_key}",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_RETURN,
        }
        res = mt5.order_send(req)
        if res.retcode == mt5.TRADE_RETCODE_DONE:
            tickets.append(res.order)
    return tickets

def manage_live_positions(config, bot):
    positions = mt5.positions_get(symbol=config.mt5_symbol)
    if not positions: return
    
    magic_pos = [p for p in positions if p.magic == config.mt5_magic_number]
    if not magic_pos: return

    tick = mt5.symbol_info_tick(config.mt5_symbol)
    curr_price = tick.bid if bot.direction == 1 else tick.ask
    tp1 = bot.current_fibs.get("TP1")
    
    if tp1 and ((bot.direction == 1 and curr_price >= tp1) or (bot.direction == -1 and curr_price <= tp1)):
        for p in magic_pos:
            # 1. Partial Close 75% (0.1 -> 0.07) if not already partially closed
            if "Partial" not in p.comment:
                vol_to_close = int(p.volume * 75) / 100.0
                if vol_to_close > 0:
                    mt5.order_send({
                        "action": mt5.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": vol_to_close,
                        "type": mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY,
                        "position": p.ticket, "price": tick.bid if p.type == 0 else tick.ask,
                        "magic": config.mt5_magic_number, "comment": "GoldStrat Partial"
                    })
            
            # 2. Move SL to Break Even
            if p.sl != p.price_open:
                mt5.order_send({
                    "action": mt5.TRADE_ACTION_SLTP, "symbol": p.symbol, "position": p.ticket,
                    "sl": p.price_open, "tp": p.tp
                })

def close_all_magic_positions(config):
    positions = mt5.positions_get(symbol=config.mt5_symbol)
    if positions:
        for p in positions:
            if p.magic == config.mt5_magic_number:
                tick = mt5.symbol_info_tick(p.symbol)
                mt5.order_send({
                    "action": mt5.TRADE_ACTION_DEAL, "symbol": p.symbol, "volume": p.volume,
                    "type": mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY,
                    "position": p.ticket, "price": tick.bid if p.type == 0 else tick.ask,
                    "magic": config.mt5_magic_number, "comment": "GoldStrat Flip Close"
                })

def run_live():
    config = StrategyConfig()
    bot = LiveSMCBot(config)
    if not mt5.initialize(): return
    
    print(f"LIVE BOT STARTED: {config.mt5_symbol} | Lot: {config.mt5_lot_size}")

    # --- WARM UP PHASE ---
    print(f"[STARTUP] Fetching last 3000 candles to warm up swings...")
    history = mt5.copy_rates_from_pos(config.mt5_symbol, mt5.TIMEFRAME_M1, 1, 3000)
    if history is not None and len(history) > 0:
        for c in history:
            bot.on_candle(datetime.fromtimestamp(c[0]), c[1], c[2], c[3], c[4])
        print(f"[STARTUP] Warm-up complete. Swings found: {bot.stats['swings_found']}")
    else:
        error = mt5.last_error()
        print(f"\n[ERROR] Failed to fetch data for {config.mt5_symbol}. MT5 Error: {error}")
        print("-> Are you logged into the correct account?")
        print(f"-> Does '{config.mt5_symbol}' exist on this broker? (Check for suffixes like XAUUSD, XAUUSD.pro, etc.)")
        print("-> Is the symbol added to your 'Market Watch' window?")
        print("Exiting...\n")
        return

    # --- STARTUP DETECTION ---
    print(f"[STARTUP] Checking for existing orders/positions...")
    
    # Check for pending orders
    existing_orders = mt5.orders_get(symbol=config.mt5_symbol)
    if existing_orders:
        magic_orders = [o for o in existing_orders if o.magic == config.mt5_magic_number]
        if magic_orders:
            print(f"          Found {len(magic_orders)} existing pending order(s).")
    
    # Check for live positions
    existing_pos = mt5.positions_get(symbol=config.mt5_symbol)
    if existing_pos:
        magic_pos = [p for p in existing_pos if p.magic == config.mt5_magic_number]
        if magic_pos:
            print(f"          Found {len(magic_pos)} existing LIVE position(s).")
            # If we are already in a trade, tell the bot not to place new ones
            if bot.setup_active:
                print("          -> Trade already active. Monitoring for TP1/Flip.")

    last_processed_time = 0
    
    while True:
        try:
            rates = mt5.copy_rates_from_pos(config.mt5_symbol, mt5.TIMEFRAME_M1, 0, 2)
            if rates is not None and rates[-2][0] > last_processed_time:
                candle = rates[-2]
                bot.on_candle(datetime.fromtimestamp(candle[0]), candle[1], candle[2], candle[3], candle[4])
                last_processed_time = candle[0]

                # --- ORDER LOGIC ---
                active_pos = mt5.positions_get(symbol=config.mt5_symbol)
                magic_pos = [p for p in active_pos if p.magic == config.mt5_magic_number] if active_pos else []
                
                # Check for REVERSAL (CHoCH)
                if magic_pos and bot.setup_active:
                    current_dir = 1 if magic_pos[0].type == 0 else -1
                    if current_dir != bot.direction:
                        print(f"[REVERSAL] Direction flipped to {bot.direction}! Closing old positions.")
                        close_all_magic_positions(config)
                        magic_pos = [] # Reset list for the logic below

                if bot.setup_active and not magic_pos:
                    # Only update pendings if no trades are live yet (or after a flip)
                    cancel_all_magic_orders(config)
                    place_setup_orders(bot, config)
                elif not bot.setup_active:
                    cancel_all_magic_orders(config)

            manage_live_positions(config, bot)
            time.sleep(5)
        except Exception as e:
            print(f"Error: {e}"); time.sleep(5)

if __name__ == "__main__":
    run_live()
