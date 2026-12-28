"""SM alert dashboard: serves the page on this PC and reads NTES for the stations being watched.

    python sm_dashboard.py            then open http://localhost:8765

Only stations open in a browser are read, each at most once in --every minutes.
Stop with Ctrl+C. A captcha stops all NTES reads until the program is restarted.
"""
import argparse
import json
import os
import re
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Error, sync_playwright

import ntes_fetch

HERE = Path(__file__).resolve().parent
GAP = 30          # seconds between any two NTES reads
FORGET = 120      # stop reading a station this long after its page was closed
FILES = {"/": ("index.html", "text/html"), "/sections.json": ("sections.json", "application/json")}

lock = threading.Lock()
wanted, state = {}, {}   # code -> last asked; code -> {"data", "error", "tried"}
blocked = None


def say(text):
    """Show a line and keep it in today's log file (station codes and errors only)."""
    print(time.strftime("%H:%M:%S"), text)
    try:
        (HERE / "logs").mkdir(exist_ok=True)
        with open(HERE / "logs" / f"dashboard_{time.strftime('%Y-%m-%d')}.log", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {text}\n")
    except OSError:
        pass


class Server(ThreadingHTTPServer):
    # On Windows, address reuse would let a second copy start on the same port and double the NTES reads.
    allow_reuse_address = os.name != "nt"


def keep_awake():
    """Stop Windows from sleeping while this program runs; the screen may still switch off."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


class Handler(BaseHTTPRequestHandler):
    def reply(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in FILES:
            name, kind = FILES[u.path]
            return self.reply((HERE / name).read_bytes(), kind)
        code = parse_qs(u.query).get("st", [""])[0]
        if u.path != "/live" or not re.fullmatch(r"[A-Z]{1,6}", code):
            return self.send_error(404)
        with lock:
            wanted[code] = time.monotonic()
            s = state.get(code, {})
            body = json.dumps({"data": s.get("data"), "error": blocked or s.get("error")})
        self.reply(body.encode(), "application/json")

    def log_message(self, *args):
        pass


def next_station(every):
    now = time.monotonic()
    with lock:
        due = [c for c, asked in wanted.items()
               if now - asked < FORGET and now - state.get(c, {}).get("tried", -1e9) >= every]
        return min(due, key=lambda c: state.get(c, {}).get("tried", -1e9), default=None)


def read(browser, code):
    """One read in a fresh page. A failure keeps the last good data and records why."""
    global blocked
    page = browser.new_page()
    try:
        data, error = ntes_fetch.read_station(page, code), None
    except (Error, ntes_fetch.PageProblem) as e:
        data, error = None, str(e).splitlines()[0]
        if "captcha" in error.lower():
            blocked = "NTES asked for a captcha. Live reading is stopped."
    finally:
        page.close()
    with lock:
        s = state.setdefault(code, {})
        s["tried"], s["error"] = time.monotonic(), error
        if data:
            s["data"] = data
    say(f"{code} NOT READ - {error}" if error else f"{code} {len(data['trains'])} trains")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="msedge", help="msedge or chrome")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--every", type=float, default=3, help="minutes between reads of one station (minimum 2)")
    ap.add_argument("--open", action="store_true", help="open the dashboard in the default browser")
    a = ap.parse_args()
    every = max(a.every, 2) * 60
    try:
        server = Server(("127.0.0.1", a.port), Handler)
    except OSError:
        print(f"Port {a.port} is in use. The dashboard is probably already running: http://localhost:{a.port}")
        return
    keep_awake()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    say(f"Dashboard: http://localhost:{a.port}   (keep this window open; Ctrl+C to stop)")
    if a.open:
        webbrowser.open(f"http://localhost:{a.port}")
    with sync_playwright() as p:
        browser = None
        try:
            while True:
                code = None if blocked else next_station(every)
                if not code:
                    time.sleep(1)
                    continue
                try:
                    if not browser or not browser.is_connected():
                        browser = p.chromium.launch(channel=a.channel, args=ntes_fetch.LEAN)
                    read(browser, code)
                except Exception as e:  # keep running; the page shows the station as not read
                    say(f"{code} problem, will retry: {str(e).splitlines()[0] if str(e) else type(e).__name__}")
                    if not isinstance(e, Error):
                        say(traceback.format_exc())
                    with lock:
                        state.setdefault(code, {}).update(tried=time.monotonic(), error="Browser problem on the PC")
                    browser = None
                time.sleep(GAP)
        except KeyboardInterrupt:
            say("Stopped.")


if __name__ == "__main__":
    main()
