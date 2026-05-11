# config.py — Central configuration for the SMC Gold BOS Strategy
from dataclasses import dataclass, field


@dataclass
class StrategyConfig:
    """All tunable parameters for the strategy, backtest, and data loading."""

    # ── Asset Selection ──────────────────────────────────────────────
    # Choose between "GOLD" or "SILVER"
    asset: str = "GOLD"

    # ── Structure Detection ──────────────────────────────────────────
    swing_length: int = 50       # Candles to look back/forward for swing detection
    require_sweep: bool = True      # Require liquidity sweep above prior high before BOS

    # ── Direction Bias ───────────────────────────────────────────────
    # Rule 3: "DOWNTREND IS SMOOTH, UPTREND HAS LOTS OF TRAPS"
    # Options: "both" | "short_only" | "long_only"
    direction_filter: str = "both"


    # ── Setup Invalidation ───────────────────────────────────────────
    # True  = D mode: SL hit OR new BOS replaces old OR time window ends
    # False = C mode: SL hit OR time window ends (old setup persists until SL/time)
    allow_bos_replacement: bool = True

    # ── Fibonacci Levels ─────────────────────────────────────────────
    entry_1_fib: float = 0.50       # 50 % retracement  (Entry 1)
    entry_2_fib: float = 0.75       # 75 % retracement  (Entry 2)
    tp1_fib: float = 0.565          # –0.565 extension   (Target 1)
    tp2_fib: float = 1.8            # –1.8   extension   (Target 2)

    # ── Trade Management ─────────────────────────────────────────────
    tp1_close_pct: float = 0.75     # Close 75 % of position at TP1
    move_sl_to_breakeven: bool = True  # Move SL to entry after TP1 hit

    # ── Backtest Settings ────────────────────────────────────────────
    # Scale by 100x to allow fractional volume processing internally!
    leverage: int = 2000            # 1:2000
    commission: float = 0.0002      # Spread approximation

    # ── Time Windows (US Eastern) ────────────────────────────────────
    # Legacy single-window (used as fallback if session_windows is empty)
    trading_start_hour: int = 0     # No time constraint
    trading_end_hour: int = 24      # Trade 24/7
    timezone: str = "US/Eastern"

    # ── Session Filter ───────────────────────────────────────────────
    # Converted from MT5 server time (UTC+0) to US/Eastern (EDT):
    #   Morning   9am–11am UTC  →  5am–7am ET
    #   Afternoon 11am–3pm UTC  →  7am–11am ET  (merges with Morning → 5am–11am ET)
    #   Evening   5pm–7pm UTC   →  1pm–3pm ET
    session_windows: list = None  # [(5, 11), (13, 15)]

    # ── Entry Quality Filters ────────────────────────────────────────
    bos_body_ratio: float = 0.40    # BOS candle body must be >40% of its range (anti-doji)
    fast_swing_n: int = 15          # Faster confirmation window (in candles)
    fast_swing_mult: float = 2.0    # Distance multiplier (2.0x min_bos_move)

    # ── Risk Management ──────────────────────────────────────────────
    daily_max_losses: int = 3       # Stop trading after N losing SETUPS in one day

    # ── Data Source ──────────────────────────────────────────────────
    use_mt5_data: bool = False     # Pull data directly from MT5 terminal for backtest
    use_csv: bool = True
    csv_path: str = r"C:\Users\sawee\Desktop\Python\GoldStrat\data\XAUUSDc_M5.csv"
    backtest_history_candles: int = 45000
    yf_period: str = "7d"
    yf_interval: str = "1m"

    # ── Multi-Timeframe Strategy (MTF) ───────────────────────────────
    use_mtf_strategy: bool = True
    htf_interval: str = "30m"  # Higher Timeframe for Trend & Zones
    ltf_interval: str = "5m"   # Lower Timeframe for Entry (CHoCH/BOS)

    # ── MT5 Live Trading Configuration ───────────────────────────────
    use_mt5_live: bool = True
    mt5_symbol: str = "XAUUSDc"
    mt5_magic_number: int = 20261337
    mt5_lot_size: float = 0.1

    # ── Dynamically Set Asset-Specific Variables ─────────────────────
    yf_ticker: str = field(init=False)
    min_bos_move: float = field(init=False)
    risk_pct: float = field(init=False)
    cash: float = field(init=False)
    internal_step_size: int = field(init=False)

    def __post_init__(self):
        if self.session_windows is None:
            # Default to 24/7 if no specific windows are set
            self.session_windows = [(0, 24)]
        if self.asset.upper() == "GOLD":
            self.yf_ticker = "GC=F"
            self.min_bos_move = 2.0      # Relaxed: catch smaller structural shifts
            self.risk_pct = 0.10         # 10% risk per setup (1,000 cents)
            self.cash = 10000.0          # $100 Cent Account (10,000 cents)
            self.internal_step_size = 1   # Fine-grained sizing for accurate risk modeling
        elif self.asset.upper() == "SILVER":
            self.yf_ticker = "SI=F"
            self.min_bos_move = 0.08
            self.risk_pct = 0.05
            # For Exness Silver, 0.01 lot = 50 oz. 4 orders minimum = 200 oz total.
            # To sustain 200 oz minimum trades at 5% risk, the account needs to be at least $500+.
            self.cash = 100000.0         # $1000 real money base
            self.internal_step_size = 5000 # Exness Silver 0.01 lot = 50 oz = 5000 internal
        else:
            raise ValueError(f"Unknown asset type: {self.asset}")
