# data_loader.py — Data loading from yfinance or CSV
import pandas as pd
import sys

from core.config import StrategyConfig


def load_from_yfinance(config: StrategyConfig) -> pd.DataFrame:
    """
    Download 1-minute XAUUSD data from Yahoo Finance.
    Returns a DataFrame with columns [Open, High, Low, Close, Volume]
    and a DatetimeIndex.
    """
    try:
        import yfinance as yf
    except ImportError:
        print("ERROR: yfinance is not installed. Run: pip install yfinance")
        sys.exit(1)

    print(f"Downloading {config.yf_ticker} | interval={config.yf_interval} | period={config.yf_period} ...")
    df = yf.download(
        config.yf_ticker,
        interval=config.yf_interval,
        period=config.yf_period,
    )

    if df.empty:
        print("ERROR: yfinance returned no data. Market may be closed.")
        sys.exit(1)

    # Flatten MultiIndex columns (yfinance >= 0.2.40 single-ticker quirk)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    return _normalise(df)


def load_from_csv(config: StrategyConfig) -> pd.DataFrame:
    """
    Load OHLCV data from a CSV file.
    Auto-detects common formats (TradingView, MetaTrader, generic).
    Expects at minimum columns mappable to Open, High, Low, Close.
    """
    path = config.csv_path
    if not path:
        print("ERROR: csv_path is empty in config.")
        sys.exit(1)

    print(f"Loading CSV from: {path}")

    # ── Read raw to detect delimiter and structure ──────────────────
    df = pd.read_csv(path)

    # Auto-detect tab-delimited files (e.g. MetaTrader export)
    if len(df.columns) == 1 and "\t" in df.columns[0]:
        # Re-read with tab separator
        # MetaTrader exports can have more data columns than headers
        # (e.g. 7 data cols but 6 headers: Time,Open,High,Low,Close,Volume + extra tick_vol)
        # Read headerless first to count actual columns
        raw = pd.read_csv(path, sep="\t", header=None, skiprows=1)
        n_data_cols = len(raw.columns)
        headers = pd.read_csv(path, sep="\t", nrows=0).columns.tolist()

        if n_data_cols > len(headers):
            # More data than headers — typical MetaTrader format:
            # col0=datetime, col1=open, col2=high, col3=low, col4=close, col5=tick_vol, col6=volume
            raw.columns = ["Datetime", "Open", "High", "Low", "Close"] + \
                          [f"extra_{i}" for i in range(n_data_cols - 5)]
            # Keep only the columns we need
            df = raw[["Datetime", "Open", "High", "Low", "Close"]].copy()
            # Take the last extra column as Volume if available
            if n_data_cols >= 7:
                df["Volume"] = raw.iloc[:, -1]
            else:
                df["Volume"] = 0
        else:
            df = pd.read_csv(path, sep="\t")

    # ── Normalise column names ──────────────────────────────────────
    # Combine MT5 <DATE> and <TIME> columns into a single Datetime column
    if '<DATE>' in df.columns and '<TIME>' in df.columns:
        df['Datetime'] = pd.to_datetime(df['<DATE>'] + ' ' + df['<TIME>'])
        df.drop(['<DATE>', '<TIME>'], axis=1, inplace=True)

    col_map = {}
    for col in df.columns:
        cl = str(col).strip().lower().replace('<', '').replace('>', '')
        if cl in ("open",):
            col_map[col] = "Open"
        elif cl in ("high",):
            col_map[col] = "High"
        elif cl in ("low",):
            col_map[col] = "Low"
        elif cl in ("close",):
            col_map[col] = "Close"
        elif cl in ("volume", "vol", "tickvol"):
            if "Volume" not in col_map.values():   # prevent duplicate mapping
                col_map[col] = "Volume"
        elif cl in ("time", "datetime", "date", "timestamp"):
            if "Datetime" not in col_map.values():
                col_map[col] = "Datetime"

    df.rename(columns=col_map, inplace=True)

    # ── Set datetime index ──────────────────────────────────────────
    if "Datetime" in df.columns:
        df["Datetime"] = pd.to_datetime(df["Datetime"])
        df.set_index("Datetime", inplace=True)
    else:
        # Try first column as datetime
        try:
            df.index = pd.to_datetime(df.iloc[:, 0])
            df = df.iloc[:, 1:]
        except Exception:
            pass

    if "Volume" not in df.columns:
        df["Volume"] = 0

    return _normalise(df)


def load_from_mt5(config: StrategyConfig) -> pd.DataFrame:
    """
    Fetch the last X candles directly from the MT5 terminal.
    Ensures 100% parity between backtest and live data.
    """
    try:
        import MetaTrader5 as mt5
    except ImportError:
        print("ERROR: MetaTrader5 is not installed. Run: pip install MetaTrader5")
        sys.exit(1)

    if not mt5.initialize():
        print(f"ERROR: mt5.initialize() failed, error code = {mt5.last_error()}")
        sys.exit(1)

    print(f"Fetching last {config.backtest_history_candles} M1 candles from MT5 for {config.mt5_symbol}...")
    rates = mt5.copy_rates_from_pos(config.mt5_symbol, mt5.TIMEFRAME_M1, 0, config.backtest_history_candles)
    
    if rates is None or len(rates) == 0:
        print(f"ERROR: Failed to fetch data from MT5 for {config.mt5_symbol}.")
        mt5.shutdown()
        sys.exit(1)

    df = pd.DataFrame(rates)
    df['time'] = pd.to_datetime(df['time'], unit='s')
    df.set_index('time', inplace=True)
    
    # Map MT5 columns to standard names
    df.rename(columns={
        'open': 'Open',
        'high': 'High',
        'low': 'Low',
        'close': 'Close',
        'tick_volume': 'Volume'
    }, inplace=True)

    mt5.shutdown()
    return _normalise(df)


def _normalise(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure consistent column order and datetime index."""
    required = ["Open", "High", "Low", "Close", "Volume"]
    for col in required:
        if col not in df.columns:
            raise ValueError(f"Missing required column: {col}")

    df = df[required].copy()
    if not pd.api.types.is_datetime64_any_dtype(df.index):
        df.index = pd.to_datetime(df.index)

    df.sort_index(inplace=True)
    df.dropna(subset=["Open", "High", "Low", "Close"], inplace=True)
    return df


def load_data(config: StrategyConfig):
    """Router — picks the right loader based on config."""
    if config.use_mt5_data:
        df = load_from_mt5(config)
    elif config.use_csv:
        df = load_from_csv(config)
    else:
        df = load_from_yfinance(config)
        
    if getattr(config, 'use_mtf_strategy', False):
        htf_str = config.htf_interval.replace('m', 'min').replace('h', 'h')
        ltf_str = config.ltf_interval.replace('m', 'min').replace('h', 'h')
        
        htf_df = df.resample(htf_str).agg({
            'Open': 'first',
            'High': 'max',
            'Low': 'min',
            'Close': 'last',
            'Volume': 'sum'
        }).dropna()
        
        ltf_df = df.resample(ltf_str).agg({
            'Open': 'first',
            'High': 'max',
            'Low': 'min',
            'Close': 'last',
            'Volume': 'sum'
        }).dropna()
        
        return {"htf": htf_df, "ltf": ltf_df}
        
    return df
