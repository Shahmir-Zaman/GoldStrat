# config.py — Central configuration for the SMC Gold BOS Strategy
from dataclasses import dataclass, field


@dataclass
class StrategyConfig:
    """All tunable parameters for the strategy, backtest, and data loading."""

    # ── Asset Selection ──────────────────────────────────────────────
    # Choose between "GOLD" or "SILVER"
    asset: str = "GOLD"

    # ── Structure Detection ──────────────────────────────────────────
    swing_length: int = 100         # Candles to look back/forward for swing detection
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
    trading_start_hour: int = 9     # 9 am ET
    trading_end_hour: int = 21      # 9 pm ET
    timezone: str = "US/Eastern"

    # ── Session Filter ───────────────────────────────────────────────
    # Precise high-probability windows: London Open + NY Open
    # Each tuple is (start_hour, end_hour) in US/Eastern time
    # Set to empty list [] to fall back to the legacy single window above
    session_windows: list = None    # e.g. [(2, 5), (8, 11)]

    # ── Entry Quality Filters ────────────────────────────────────────
    bos_body_ratio: float = 0.40    # BOS candle body must be >40% of its range (anti-doji)

    # ── Data Source ──────────────────────────────────────────────────
    use_csv: bool = False
    csv_path: str = r"C:\Users\sawee\Desktop\Python\GoldStrat\data\XAUUSD_M1.csv"
    yf_period: str = "7d"
    yf_interval: str = "1m"

    # ── MT5 Live Trading Configuration ───────────────────────────────
    use_mt5_live: bool = True
    mt5_symbol: str = "XAUUSDm"
    mt5_magic_number: int = 20261337
    mt5_lot_size: float = 0.01

    # ── Dynamically Set Asset-Specific Variables ─────────────────────
    yf_ticker: str = field(init=False)
    min_bos_move: float = field(init=False)
    risk_pct: float = field(init=False)
    cash: float = field(init=False)
    internal_step_size: int = field(init=False)

    def __post_init__(self):
        if self.session_windows is None:
            # Best working windows (US Eastern):
            #   Morning   : 9am  – 11am
            #   Afternoon : 11am – 3pm
            #   Late Aft  : 3pm  – 7pm
            #   Evening   : 7pm  – 9pm
            #   (All contiguous — no dead zones between 9am and 9pm)
            self.session_windows = [(9, 21)]
        if self.asset.upper() == "GOLD":
            self.yf_ticker = "GC=F"
            self.min_bos_move = 8.0
            self.risk_pct = 0.05         # 5% risk per setup
            self.cash = 100000.0         # $1000 real money base
            self.internal_step_size = 100 # Exness Gold 0.01 lot = 1 oz = 100 internal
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
