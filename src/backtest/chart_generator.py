# chart_generator.py — Ultra-fast TradingView Canvas chart (no Python deps)
#
# Generates a self-contained HTML file using TradingView's lightweight-charts
# loaded from CDN. Uses HTML5 Canvas rendering (NOT SVG), so it handles
# 100k+ candles with zero lag.

import os
import json
import webbrowser
import pandas as pd


def generate_chart(processed_df: pd.DataFrame, stats, output_path: str = None):
    """
    Build an ultra-fast TradingView-style chart from backtest results.
    Uses Canvas rendering via CDN — no Python packages required.
    """
    if output_path is None:
        output_path = os.path.join(os.path.dirname(__file__), "..", "..", "outputs", "charts", "SMCGoldBOS_pro.html")

    trades_df = stats['_trades']
    equity_curve = stats['_equity_curve']

    # ── Prepare candlestick data as JSON ──────────────────────────────
    candle_data = []
    for ts, row in processed_df.iterrows():
        t = int(ts.timestamp()) if hasattr(ts, 'timestamp') else int(pd.Timestamp(ts).timestamp())
        candle_data.append({
            "time": t,
            "open": round(float(row['Open']), 2),
            "high": round(float(row['High']), 2),
            "low": round(float(row['Low']), 2),
            "close": round(float(row['Close']), 2),
        })

    # ── Prepare SL / Entry / TP line data ─────────────────────────────
    def _make_line_data(col_name):
        data = []
        last_val = None
        for ts, row in processed_df.iterrows():
            val = row.get(col_name)
            if pd.notna(val):
                t = int(ts.timestamp()) if hasattr(ts, 'timestamp') else int(pd.Timestamp(ts).timestamp())
                data.append({"time": t, "value": round(float(val), 2)})
                last_val = val
        return data

    sl_data = _make_line_data('SL')
    entry1_data = _make_line_data('Entry_1')
    tp1_data = _make_line_data('TP1')
    tp2_data = _make_line_data('TP2')

    # ── Prepare trade markers ─────────────────────────────────────────
    markers = []
    if not trades_df.empty:
        for _, trade in trades_df.iterrows():
            entry_bar = int(trade['EntryBar'])
            exit_bar = int(trade['ExitBar'])
            entry_price = float(trade['EntryPrice'])
            exit_price = float(trade['ExitPrice'])
            pnl = float(trade['PnL']) / 100.0
            is_long = float(trade.get('Entry_Stop Loss', 0)) < entry_price

            if entry_bar < len(processed_df):
                entry_ts = processed_df.index[entry_bar]
                t = int(entry_ts.timestamp()) if hasattr(entry_ts, 'timestamp') else int(pd.Timestamp(entry_ts).timestamp())
                markers.append({
                    "time": t,
                    "position": "belowBar" if is_long else "aboveBar",
                    "color": "#00E676" if is_long else "#FF5252",
                    "shape": "arrowUp" if is_long else "arrowDown",
                    "text": f"{'L' if is_long else 'S'} @ {entry_price:.2f}",
                })

            if exit_bar < len(processed_df):
                exit_ts = processed_df.index[exit_bar]
                t = int(exit_ts.timestamp()) if hasattr(exit_ts, 'timestamp') else int(pd.Timestamp(exit_ts).timestamp())
                win = pnl > 0
                markers.append({
                    "time": t,
                    "position": "aboveBar" if is_long else "belowBar",
                    "color": "#00E676" if win else "#FF5252",
                    "shape": "circle",
                    "text": f"${pnl:+.2f}",
                })

    # ── Prepare equity curve ──────────────────────────────────────────
    equity_data = []
    for ts, row in equity_curve.iterrows():
        t = int(ts.timestamp()) if hasattr(ts, 'timestamp') else int(pd.Timestamp(ts).timestamp())
        equity_data.append({"time": t, "value": round(float(row['Equity']) / 100.0, 2)})

    # ── Build HTML ────────────────────────────────────────────────────
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>SMC Gold BOS — Backtest Chart</title>
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ background: #131722; font-family: 'Inter', 'Segoe UI', sans-serif; color: #d1d4dc; }}
        #header {{
            padding: 12px 20px;
            display: flex; align-items: center; gap: 20px;
            border-bottom: 1px solid #2a2e39;
        }}
        #header h1 {{ font-size: 16px; font-weight: 600; color: #d1d4dc; }}
        .stat {{ font-size: 12px; color: #787b86; }}
        .stat span {{ color: #d1d4dc; font-weight: 500; }}
        .stat.green span {{ color: #00E676; }}
        .stat.red span {{ color: #FF5252; }}
        #main-chart {{ width: 100%; height: calc(100vh - 250px); }}
        #equity-chart {{ width: 100%; height: 200px; border-top: 1px solid #2a2e39; }}
    </style>
</head>
<body>
    <div id="header">
        <h1>XAUUSDm (Gold) M1 — SMC BOS Backtest</h1>
        <div class="stat">Trades: <span>{len(trades_df)}</span></div>
        <div class="stat green">Win Rate: <span>{float(stats.get('Win Rate [%]', 0)):.1f}%</span></div>
        <div class="stat green">Return: <span>{float(stats.get('Return [%]', 0)):.1f}%</span></div>
        <div class="stat red">Max DD: <span>{float(stats.get('Max. Drawdown [%]', 0)):.1f}%</span></div>
        <div class="stat">Profit Factor: <span>{float(stats.get('Profit Factor', 0)):.2f}</span></div>
    </div>
    <div id="main-chart"></div>
    <div id="equity-chart"></div>

    <script src="https://unpkg.com/lightweight-charts@4.1.3/dist/lightweight-charts.standalone.production.js"></script>
    <script>
        // ── Main Price Chart ─────────────────────────────────────────
        const mainChart = LightweightCharts.createChart(document.getElementById('main-chart'), {{
            layout: {{ background: {{ color: '#131722' }}, textColor: '#d1d4dc' }},
            grid: {{ vertLines: {{ color: '#1e222d' }}, horzLines: {{ color: '#1e222d' }} }},
            crosshair: {{ mode: LightweightCharts.CrosshairMode.Normal }},
            rightPriceScale: {{ borderColor: '#2a2e39' }},
            timeScale: {{ borderColor: '#2a2e39', timeVisible: true, secondsVisible: false }},
        }});

        const candleSeries = mainChart.addCandlestickSeries({{
            upColor: '#26a69a', downColor: '#ef5350',
            borderUpColor: '#26a69a', borderDownColor: '#ef5350',
            wickUpColor: '#26a69a', wickDownColor: '#ef5350',
        }});
        candleSeries.setData({json.dumps(candle_data)});

        // Trade markers
        candleSeries.setMarkers({json.dumps(sorted(markers, key=lambda m: m['time']))});

        // SL Line
        const slLine = mainChart.addLineSeries({{
            color: '#FF4444', lineWidth: 1, lineStyle: 2, title: 'SL',
            crosshairMarkerVisible: false, lastValueVisible: false, priceLineVisible: false,
        }});
        slLine.setData({json.dumps(sl_data)});

        // Entry Line
        const entryLine = mainChart.addLineSeries({{
            color: '#00E676', lineWidth: 1, lineStyle: 1, title: 'Entry 50%',
            crosshairMarkerVisible: false, lastValueVisible: false, priceLineVisible: false,
        }});
        entryLine.setData({json.dumps(entry1_data)});

        // TP1 Line
        const tp1Line = mainChart.addLineSeries({{
            color: '#FF9800', lineWidth: 1, lineStyle: 2, title: 'TP1',
            crosshairMarkerVisible: false, lastValueVisible: false, priceLineVisible: false,
        }});
        tp1Line.setData({json.dumps(tp1_data)});

        // TP2 Line
        const tp2Line = mainChart.addLineSeries({{
            color: '#00BCD4', lineWidth: 1, lineStyle: 2, title: 'TP2',
            crosshairMarkerVisible: false, lastValueVisible: false, priceLineVisible: false,
        }});
        tp2Line.setData({json.dumps(tp2_data)});

        // ── Equity Chart ─────────────────────────────────────────────
        const eqChart = LightweightCharts.createChart(document.getElementById('equity-chart'), {{
            layout: {{ background: {{ color: '#131722' }}, textColor: '#d1d4dc' }},
            grid: {{ vertLines: {{ color: '#1e222d' }}, horzLines: {{ color: '#1e222d' }} }},
            rightPriceScale: {{ borderColor: '#2a2e39' }},
            timeScale: {{ borderColor: '#2a2e39', timeVisible: true, secondsVisible: false }},
        }});

        const eqLine = eqChart.addAreaSeries({{
            topColor: 'rgba(0, 230, 118, 0.3)',
            bottomColor: 'rgba(0, 230, 118, 0.0)',
            lineColor: '#00E676', lineWidth: 2,
        }});
        eqLine.setData({json.dumps(equity_data)});

        // Sync scrolling between charts
        mainChart.timeScale().subscribeVisibleLogicalRangeChange(range => {{
            if (range) eqChart.timeScale().setVisibleLogicalRange(range);
        }});
        eqChart.timeScale().subscribeVisibleLogicalRangeChange(range => {{
            if (range) mainChart.timeScale().setVisibleLogicalRange(range);
        }});

        // Resize on window change
        window.addEventListener('resize', () => {{
            mainChart.applyOptions({{ width: window.innerWidth, height: window.innerHeight - 250 }});
            eqChart.applyOptions({{ width: window.innerWidth, height: 200 }});
        }});
    </script>
</body>
</html>"""

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(html)

    print(f"\\n[CHART] TradingView Canvas chart saved to: {output_path}")
    webbrowser.open(f'file:///{os.path.abspath(output_path)}')
    return output_path
