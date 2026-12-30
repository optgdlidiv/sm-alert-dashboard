"""Read one train's NTES running status, to see where a passing train is relative to GZB.

    python train_fetch.py 12566          prints where the train is and when it should reach GZB

NTES shows no time against a station the train does not stop at. So the time shown is the
scheduled passing time (from gzb.json) plus the delay at the last stop the train has left.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import Error, sync_playwright

import ntes_fetch
from ntes_fetch import PageProblem, step

HERE = Path(__file__).resolve().parent

# The page holds one list of stations for each day's run, stopping and non-stopping, hidden or not.
RUNS_JS = r"""() => {
  const TIME = /^\d\d:\d\d \d\d-[A-Z][a-z]{2}\*?$/;
  const strings = e => { const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT), out = [];
    while (w.nextNode()) { const t = w.currentNode.textContent.trim(); if (t) out.push(t); } return out; };
  const boxes = [...new Set([...document.querySelectorAll('.stopRow,.nonStopRow')].map(r => r.parentElement))];
  return boxes.map(box => [...box.children].filter(r => r.matches('.stopRow,.nonStopRow')).map(r => {
    const current = r.classList.contains('currentStation');
    const row = {stop: r.classList.contains('stopRow'), current, text: current ? strings(r).join(' ') : ''};
    if (row.stop) {
      const col = r.children, right = strings(col[col.length - 1]);
      row.code = right[1];
      row.arr = strings(col[0]).filter(t => TIME.test(t));
      row.dep = right.filter(t => TIME.test(t));
    } else {
      const names = [...r.querySelectorAll('b')].map(b => b.textContent.match(/-\s*([A-Z0-9]+)\s*$/)).filter(Boolean);
      const all = strings(r).join(' ').match(/- ([A-Z0-9]+)\b/);
      row.code = names.length ? names[0][1] : all && all[1];
    }
    return row;
  }));
}"""


def when(text, near):
    """'13:06 30-Dec' as a date and time, taking the year nearest to `near`."""
    t = datetime.strptime(f"{text.rstrip('*')} {near.year}", "%H:%M %d-%b %Y")
    if t - near > timedelta(days=180):
        return t.replace(year=t.year - 1)
    if near - t > timedelta(days=180):
        return t.replace(year=t.year + 1)
    return t


def status(runs, due, station="GZB"):
    """Where the run that is scheduled at `station` at `due` has got to."""
    best = None
    for rows in runs:
        g = next((i for i, r in enumerate(rows) if r["code"] == station), None)
        if g is None:
            continue
        before = [r for r in rows[:g] if r["stop"] and (r.get("dep") or r.get("arr"))]
        if not before:
            continue
        gap = due - when((before[-1]["dep"] or before[-1]["arr"])[0], due)
        if timedelta(minutes=-5) <= gap < timedelta(hours=24, minutes=-5) and (not best or gap < best[0]):
            best = gap, rows, g
    if not best:
        raise PageProblem("no run of this train matches its scheduled time today")
    _, rows, g = best
    cur = next((i for i, r in enumerate(rows) if r["current"]), None)
    seen = rows[cur]["text"] if cur is not None else ""
    pos = re.search(r"(Departed from|Arrived at)[^()]*\((\w+)\)\D*(?:\d\d-[A-Z][a-z]{2}-\d{4} )?(\d\d:\d\d)?", seen)
    position = f"{pos[1]} {pos[2]} {pos[3] or ''}".strip() if pos else ""
    left = lambda r: len(r.get("dep") or []) > 1 and not r["dep"][1].endswith("*")
    done = [r for r in rows[:g] if r["stop"] and left(r)]
    passed = (cur is not None and (cur > g or (cur == g and "Departed" in seen))
              or any(r["stop"] and len(r.get("arr") or []) > 1 and not r["arr"][1].endswith("*") for r in rows[g + 1:]))
    # Delay at the last stop left. Without one, NTES's expected time: departure from a stop behind, or
    # (when NTES has not yet reported the departure, shown as "--") arrival at the next stop ahead.
    known = lambda r, side: r["stop"] and len(r.get(side) or []) > 1
    ref, side = (done[-1] if done else next((r for r in rows[:g] if known(r, "dep")), None)), "dep"
    if ref is None:
        ref, side = next((r for r in rows[g + 1:] if known(r, "arr")), None), "arr"
    if ref is None and not passed:
        raise PageProblem("NTES shows no running time for this train")
    delay = int((when(ref[side][1], due) - when(ref[side][0], due)).total_seconds() // 60) if ref else 0
    if not position and not done and not passed:
        position = "No departure reported yet"
    return {"passed": bool(passed), "at_station": bool(cur == g and not passed), "delay": delay,
            "position": position, "expected": (due + timedelta(minutes=delay)).isoformat(timespec="minutes")}


def check_captcha(page):
    # NTES's adverts add a hidden Google "recaptcha/api2/aframe" frame; that is not NTES asking for one.
    if "captcha" in page.content().lower().replace("google.com/recaptcha/api2/aframe", ""):
        raise PageProblem("NTES is asking for a captcha")


def read_train(page, number, due):
    """Search one train on NTES and return its status. Raises PageProblem if it cannot."""
    with step("opening NTES"):
        page.goto(ntes_fetch.URL, wait_until="domcontentloaded", timeout=ntes_fetch.TIMEOUT)
    check_captcha(page)
    with step("train search box"):
        page.wait_for_function("typeof onTrainInputFind === 'function'", timeout=ntes_fetch.TIMEOUT)
        if not page.locator("#trainNo").count():
            page.locator("a[onclick*=\"onMainMenu('spotTrain'\"]").first.click()
        page.fill("#trainNo", number, timeout=ntes_fetch.TIMEOUT)
    page.keyboard.press("Escape")
    with step("running status"):
        page.evaluate("setTimeout(() => onTrainInputFind('S'), 0)")
        page.wait_for_selector(".stopRow", state="attached", timeout=ntes_fetch.TIMEOUT)
    check_captcha(page)
    return status(page.evaluate(RUNS_JS), due)


def scheduled(number):
    """Today's scheduled GZB time for a train in gzb.json."""
    for t in json.loads((HERE / "gzb.json").read_text(encoding="utf-8"))["passing"]:
        if t["train"] == number:
            return datetime.combine(datetime.now().date(), datetime.strptime(t["time"], "%H:%M").time())
    raise SystemExit(f"{number} is not in the GZB passing list")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("train")
    ap.add_argument("--channel", default="msedge")
    ap.add_argument("--show", action="store_true", help="watch the browser")
    a = ap.parse_args()
    due = scheduled(a.train)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel, headless=not a.show, args=ntes_fetch.LEAN)
        page = browser.new_page()
        try:
            print(a.train, "scheduled at GZB", due.strftime("%H:%M"), "->", read_train(page, a.train, due))
        except (Error, PageProblem) as e:
            print(a.train, "NOT READ -", str(e).splitlines()[0])
            (HERE / "live").mkdir(exist_ok=True)
            (HERE / "live" / "train_problem.html").write_text(page.content(), encoding="utf-8")
            sys.exit(1)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
