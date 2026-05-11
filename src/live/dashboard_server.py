"""
dashboard_server.py — Tiny HTTP server for the live trading dashboard.
Run this alongside mt5_live.py to power the browser dashboard.

Usage:
    python src/dashboard_server.py
Then open: outputs/live_dashboard.html in your browser.
"""
import http.server
import os

PORT = 8765
SERVE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "outputs")


class CORSHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=os.path.abspath(SERVE_DIR), **kwargs)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def log_message(self, format, *args):
        pass  # Suppress request logs to keep terminal clean


if __name__ == "__main__":
    print("=" * 50)
    print("  GoldStrat Live Dashboard Server")
    print("=" * 50)
    print(f"Serving: {os.path.abspath(SERVE_DIR)}")
    print(f"URL:     http://localhost:{PORT}/live_dashboard.html")
    print("Press Ctrl+C to stop.\n")

    with http.server.HTTPServer(("", PORT), CORSHandler) as httpd:
        httpd.serve_forever()
