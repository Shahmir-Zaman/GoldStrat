import time
import pandas as pd
from datetime import datetime, timedelta
import pytz

try:
    import MetaTrader5 as mt5
except ImportError:
    print("MetaTrader5 package not found. Did you run pip install MetaTrader5?")
    exit()

from config import StrategyConfig
from live_simulation import LiveSMCBot

def cancel_pending_orders(tickets):
    """Cancel MT5 pending orders given their ticket numbers."""
    if not tickets:
        return
    for ticket in tickets:
        request = {
            "action": mt5.TRADE_ACTION_REMOVE,
            "order": ticket,
        }
        result = mt5.order_send(request)
        if result.retcode != mt5.TRADE_RETCODE_DONE:
            print(f"[MT5] Failed to cancel order {ticket}: {result.comment}")
        else:
            print(f"[MT5] Cancelled pending order {ticket}")

def place_pending_orders(bot, config):
    """Place pending limit orders on MT5 based on current bot fibs."""
    symbol_info = mt5.symbol_info(config.mt5_symbol)
    if symbol_info is None:
        print(f"[MT5] Symbol {config.mt5_symbol} not found")
        return []
    
    if not symbol_info.visible:
        if not mt5.symbol_select(config.mt5_symbol, True):
            print(f"[MT5] Failed to select symbol {config.mt5_symbol}")
            return []

    direction = bot.direction
    fibs = bot.current_fibs
    
    e1 = fibs["Entry_1"]
    e2 = fibs["Entry_2"]
    sl = fibs["StopLoss"]
    tp1 = fibs["TP1"]
    tp2 = fibs["TP2"]
    
    # We place two orders: one at Entry 1 (TP1) and one at Entry 2 (TP2)
    # The config.mt5_lot_size will be used for both.
    volume = float(config.mt5_lot_size)
    
    if direction == 1:
        order_type = mt5.ORDER_TYPE_BUY_LIMIT
    else:
        order_type = mt5.ORDER_TYPE_SELL_LIMIT
        
    tickets = []
    
    # Order 1
    req1 = {
        "action": mt5.TRADE_ACTION_PENDING,
        "symbol": config.mt5_symbol,
        "volume": volume,
        "type": order_type,
        "price": e1,
        "sl": sl,
        "tp": tp1,
        "deviation": 20,
        "magic": config.mt5_magic_number,
        "comment": "GoldStrat E1",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_RETURN,
    }
    
    res1 = mt5.order_send(req1)
    if res1.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[MT5 ERROR] E1 Order failed: {res1.comment} | retcode={res1.retcode}")
    else:
        print(f"[MT5] Placed E1 Limit Order at {e1:.2f} (Ticket: {res1.order})")
        tickets.append(res1.order)
        
    # Order 2
    req2 = {
        "action": mt5.TRADE_ACTION_PENDING,
        "symbol": config.mt5_symbol,
        "volume": volume,
        "type": order_type,
        "price": e2,
        "sl": sl,
        "tp": tp2,
        "deviation": 20,
        "magic": config.mt5_magic_number,
        "comment": "GoldStrat E2",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_RETURN,
    }
    
    res2 = mt5.order_send(req2)
    if res2.retcode != mt5.TRADE_RETCODE_DONE:
        print(f"[MT5 ERROR] E2 Order failed: {res2.comment} | retcode={res2.retcode}")
    else:
        print(f"[MT5] Placed E2 Limit Order at {e2:.2f} (Ticket: {res2.order})")
        tickets.append(res2.order)
        
    return tickets

def run_live():
    config = StrategyConfig()
    
    if not config.use_mt5_live:
        print("Set use_mt5_live=True in config.py")
        return

    print("="*60)
    print("  INITIALIZING MT5 LIVE TRADING")
    print("="*60)
    
    if not mt5.initialize():
        print(f"[ERROR] initialize() failed, error code = {mt5.last_error()}")
        return
        
    print(f"Connected to MT5: {mt5.terminal_info().name}")
    print(f"Symbol: {config.mt5_symbol}")
    print(f"Lot Size: {config.mt5_lot_size}")
    
    bot = LiveSMCBot(config)
    
    # 1. Fetch historical candles to build context
    num_history_candles = (config.swing_length * 3) + 10
    print(f"Fetching last {num_history_candles} M1 candles to build market structure...")
    
    rates = mt5.copy_rates_from_pos(config.mt5_symbol, mt5.TIMEFRAME_M1, 0, num_history_candles)
    if rates is None or len(rates) == 0:
        print("[ERROR] Failed to fetch historical data from MT5.")
        mt5.shutdown()
        return
        
    # Feed historical candles to bot
    for rate in rates[:-1]: # Exclude the very last candle as it might be currently forming
        dt = pd.to_datetime(rate['time'], unit='s', utc=True)
        dt = dt.tz_convert(config.timezone).tz_localize(None) # Convert to local naive time for the bot
        bot.on_candle(dt, rate['open'], rate['high'], rate['low'], rate['close'])
        
    print("History processing complete. Entering live polling loop...\n")
    
    last_processed_time = rates[-2]['time']
    active_mt5_tickets = []
    last_fib_state = None

    while True:
        try:
            # Poll the most recent 2 closed candles
            latest_rates = mt5.copy_rates_from_pos(config.mt5_symbol, mt5.TIMEFRAME_M1, 0, 3)
            if latest_rates is None or len(latest_rates) < 2:
                time.sleep(1)
                continue
                
            # latest_rates[-1] is the current forming candle
            # latest_rates[-2] is the most recently CLOSED candle
            closed_candle = latest_rates[-2]
            
            if closed_candle['time'] > last_processed_time:
                # We have a newly closed M1 candle!
                dt = pd.to_datetime(closed_candle['time'], unit='s', utc=True)
                dt = dt.tz_convert(config.timezone).tz_localize(None)
                
                was_open = bot.open_orders
                
                # Process the new candle
                bot.on_candle(dt, closed_candle['open'], closed_candle['high'], closed_candle['low'], closed_candle['close'])
                
                # Check state changes for order management
                is_open = bot.open_orders
                
                # 1. Setup triggered or updated
                if is_open:
                    if not was_open:
                        # New setup triggered!
                        print("[MT5 BRIDGE] Sending physical pending orders...")
                        active_mt5_tickets = place_pending_orders(bot, config)
                        last_fib_state = bot.current_fibs.copy()
                    else:
                        # Setup already active, did fibs update? (e.g., extreme extended)
                        if last_fib_state and bot.current_fibs != last_fib_state:
                            print("[MT5 BRIDGE] Setup extended! Replacing pending orders with new Fibs.")
                            cancel_pending_orders(active_mt5_tickets)
                            active_mt5_tickets = place_pending_orders(bot, config)
                            last_fib_state = bot.current_fibs.copy()
                            
                # 2. Setup invalidated (Price hit StopLoss before entry, or new BOS formed against us)
                if was_open and not is_open and not bot.setup_active:
                    print("[MT5 BRIDGE] Setup invalidated! Cancelling pending orders.")
                    cancel_pending_orders(active_mt5_tickets)
                    active_mt5_tickets = []
                    last_fib_state = None

                # Note: if was_open and not is_open BUT bot.setup_active is True...
                # This means in the simulation, the entry was HIT. 
                # On MT5, this means our Pending Limit order was physically triggered and converted to a Market position.
                # MT5 manages the Trade SL/TP automatically from the Pending Order, so we don't need to do anything!
                
                last_processed_time = closed_candle['time']
            
            # Sleep for a bit before checking MT5 again
            time.sleep(2)
            
        except KeyboardInterrupt:
            print("\nShutting down MT5 bridge...")
            break
        except Exception as e:
            print(f"[MT5 BRIDGE ERROR] {e}")
            time.sleep(5)
            
    mt5.shutdown()

if __name__ == "__main__":
    run_live()
