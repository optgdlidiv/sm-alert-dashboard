"""Office PC: read NTES for the stations in stations.txt and push live.json to the repo's "data" branch.

    python publish.py          run until Ctrl+C (or stop_publisher.bat)
    python publish.py --once   read every station once, push, and stop

The dashboard on GitHub Pages reads that file. The "data" branch always holds one commit
(it is overwritten each time), so no history of train data builds up. A captcha stops all reads.
"""
import argparse
import json
import os
import subprocess
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import Error, sync_playwright

import ntes_fetch

HERE = Path(__file__).resolve().parent
OUT = HERE / ".publish"      # its own small git folder, so your checkout is never touched
GAP = 20                     # seconds between two NTES reads
STOP = HERE / ".stop"        # stop_publisher.bat creates this; a background run has no window to close


def say(text):
    """Show a line and keep it in today's log file (station codes and errors only)."""
    print(time.strftime("%H:%M:%S"), text, flush=True)
    try:
        (HERE / "logs").mkdir(exist_ok=True)
        with open(HERE / "logs" / f"publish_{time.strftime('%Y-%m-%d')}.log", "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%H:%M:%S')} {text}\n")
    except OSError:
        pass


def stations():
    """Codes from stations.txt; re-read each round so a git pull takes effect."""
    lines = (HERE / "stations.txt").read_text(encoding="utf-8-sig").splitlines()
    codes = [c.upper() for line in lines for c in line.split("#")[0].split()]
    return list(dict.fromkeys(codes))


def git(*args, cwd=None, check=True):
    r = subprocess.run(["git", *args], cwd=cwd or OUT, capture_output=True, text=True, encoding="utf-8", timeout=300,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # no flashing windows
    if check and r.returncode:
        raise RuntimeError(f"git {args[0]} failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return r.stdout.strip()


def setup_git():
    url = git("remote", "get-url", "origin", cwd=HERE)
    if not (OUT / ".git").exists():
        OUT.mkdir(exist_ok=True)
        git("init", "-q")
        git("remote", "add", "origin", url)
    # A neutral author, so no personal name or email goes into the public repo.
    git("config", "user.name", "SM publisher")
    git("config", "user.email", "publisher@localhost")


def push(state):
    body = {"published_at": datetime.now().astimezone().isoformat(timespec="seconds"), "stations": state}
    (OUT / "live.json").write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    git("add", "live.json")
    has_commit = bool(git("rev-parse", "-q", "--verify", "HEAD", check=False))
    git("commit", "-q", "--allow-empty", "-m", "Live data", *(["--amend"] if has_commit else []))
    git("push", "-q", "-f", "origin", "HEAD:data")


def last_published():
    """What was published before a restart, so no station drops off the screen meanwhile.

    Each keeps its real NTES time, so the screen shows it as old. Trains read more than two hours ago
    are dropped (NTES lists only the next two hours), but the station stays listed.
    """
    try:
        git("fetch", "-q", "--depth", "1", "origin", "data")
        old = json.loads(git("show", "FETCH_HEAD:live.json"))["stations"]
        for entry in old.values():
            d = entry.get("data")
            if d and datetime.now() - datetime.fromisoformat(d["ntes_time"]) > timedelta(hours=2):
                entry["data"] = entry["error"] = None
        return old
    except (RuntimeError, subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        say(f"Starting empty, could not load the last published data: {str(e).splitlines()[0]}")
        return {}


class Lock:
    """Only one copy may run, or NTES would be read twice as often."""
    def __enter__(self):
        self.fh = open(HERE / ".publish.lock", "w")
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("The publisher is already running on this PC.")

    def __exit__(self, *exc):
        self.fh.close()


def keep_awake():
    """Stop Windows from sleeping while this program runs; the screen may still switch off."""
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)


def read(browser, code, state):
    """One read in a fresh page. A failure keeps the last good data and records why."""
    page = browser.new_page()
    try:
        data, error = ntes_fetch.read_station(page, code), None
    except (Error, ntes_fetch.PageProblem) as e:
        data, error = None, str(e).splitlines()[0]
    finally:
        page.close()
    entry = state.setdefault(code, {"data": None})
    entry["error"] = error
    if data:
        entry["data"] = data
    say(f"{code} NOT READ - {error}" if error else f"{code} {len(data['trains'])} trains")
    if error and "captcha" in error.lower():
        entry["error"] = "NTES asked for a captcha. Live reading is stopped."
        return False
    return True


def wait(seconds):
    """Sleep, but leave at once if a stop was asked for."""
    end = time.monotonic() + seconds
    while True:
        if STOP.exists():
            raise KeyboardInterrupt
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(left, 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="msedge", help="msedge or chrome")
    ap.add_argument("--every", type=float, default=3, help="minutes between rounds (minimum 2)")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    every = max(a.every, 2) * 60
    with Lock():
        STOP.unlink(missing_ok=True)
        setup_git()
        keep_awake()
        say("Publisher started (keep this window open; Ctrl+C to stop)")
        state, browser = last_published(), None
        with sync_playwright() as p:
            try:
                while True:
                    started, going = time.monotonic(), True
                    codes = stations()
                    state = {c: v for c, v in state.items() if c in codes}
                    for n, code in enumerate(codes):
                        if n:
                            wait(GAP)
                        try:
                            if not browser or not browser.is_connected():
                                browser = p.chromium.launch(channel=a.channel, args=ntes_fetch.LEAN)
                            going = read(browser, code, state)
                        except Exception as e:  # keep running; the page shows the station as not read
                            say(f"{code} problem, will retry: {type(e).__name__}")
                            say(traceback.format_exc())
                            state.setdefault(code, {"data": None})["error"] = "Browser problem on the office PC"
                            browser = None
                        try:
                            push(state)
                        except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
                            say(f"NOT PUSHED - {e}")
                        if not going:
                            break
                    if a.once or not going:
                        break
                    wait(max(GAP, every - (time.monotonic() - started)))
            except KeyboardInterrupt:
                say("Stopped.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:   # in the background nothing is on screen, so record why it ended
        if isinstance(e.code, str):
            say(e.code)
        raise
    except Exception:
        say(traceback.format_exc())
        raise
