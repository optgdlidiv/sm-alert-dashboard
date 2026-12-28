"""Read NTES Live Station for one or more stations and save the trains as JSON.

    python ntes_fetch.py KKDE            one station, no window
    python ntes_fetch.py KKDE --show     same, with the browser visible

Exit codes: 0 ok | 1 NTES not reachable | 2 page not as expected (nothing saved as data)
A failed read is never written as "no trains". Any captcha stops the run.
"""
import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Error, TimeoutError, sync_playwright

URL = "https://enquiry.indianrail.gov.in/mntes/"
HERE = Path(__file__).resolve().parent
TIMEOUT = 30000  # ms. A good read takes about 10 s, so longer waits only hold up the other stations.
LEAN = ["--disable-extensions", "--disable-background-networking", "--mute-audio"]

ROWS_JS = """() => {
  const t = document.querySelector('#myTable');
  if (!t) return null;
  const lines = c => c.innerText.split('\\n').map(s => s.replace(/\\u00a0/g, ' ').trim()).filter(Boolean);
  const rows = [...t.querySelectorAll('tbody tr')].filter(r => r.cells.length >= 5 && /^\\d+$/.test(r.cells[0].innerText.trim()));
  return {head: t.tHead ? t.tHead.innerText.trim() : '',
          rows: rows.map(r => ({train: lines(r.cells[1]), arr: lines(r.cells[2]), dep: lines(r.cells[3]), pf: lines(r.cells[4]),
                                start: (r.innerHTML.match(/onTrainStatus\\('[^']+',.*?'(\\d{2}-[A-Za-z]{3}-\\d{4})'/) || [])[1] || null}))};
}"""


class PageProblem(Exception):
    pass


def near(hhmm, now):
    """The date-time with this clock time that is closest to now (handles midnight)."""
    h, m = map(int, hhmm.split(":"))
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return min((t + timedelta(days=d) for d in (-1, 0, 1)), key=lambda x: abs(x - now))


def parse_time(lines, now):
    """['16:59*', '3 Mins.', '16:56'] -> expected 16:59, scheduled 16:56, late 3."""
    if lines and lines[0] in ("Source", "Destination"):
        return {"kind": lines[0].lower()}
    if lines and lines[0].rstrip("*") == "Cancelled":
        return {"kind": "cancelled"}
    if len(lines) == 3 and re.fullmatch(r"\d\d:\d\d\*?", lines[0]) and re.fullmatch(r"\d\d:\d\d", lines[2]):
        exp = near(lines[0].rstrip("*"), now)
        sched = min((near(lines[2], exp) + timedelta(days=d) for d in (0, -1)), key=lambda s: abs(exp - s))
        note, late = lines[1], None
        if note == "On Time":
            late = 0
        elif m := re.fullmatch(r"(\d+) Mins?\.", note):
            late = int(m[1])
        elif m := re.fullmatch(r"(\d+):(\d\d) Hrs?\.", note):
            late = int(m[1]) * 60 + int(m[2])
        if late:
            sched = exp - timedelta(minutes=late)
        if late is not None and sched.strftime("%H:%M") == lines[2]:
            return {"kind": "time", "expected": exp.isoformat(timespec="minutes"),
                    "scheduled": sched.isoformat(timespec="minutes"), "late_min": late,
                    "final": not lines[0].endswith("*")}
    return {"kind": "check", "raw": lines}


def parse(data, code, ntes_time):
    head = re.search(r"(\d+)\s+Trains?\s.*?\bat\s+([A-Z]+)\s*-", data["head"])
    if not head:
        raise PageProblem(f"train list heading not recognised: {data['head'][:120]!r}")
    if head[2] != code:
        raise PageProblem(f"asked for {code} but the page shows {head[2]}")
    if int(head[1]) != len(data["rows"]):
        raise PageProblem(f"heading says {head[1]} trains but {len(data['rows'])} rows were read")
    out = []
    for r in data["rows"]:
        m = re.match(r"(\w+)\s*\|\s*(.+)", " ".join(r["train"][:2]) if "|" not in r["train"][0] else r["train"][0])
        if not m:
            raise PageProblem(f"train number not recognised: {r['train'][:2]}")
        route = next((x for x in r["train"] if re.match(r"\([A-Z]+-[A-Z]+\)", x)), "")
        rm = re.match(r"\(([A-Z]+)-([A-Z]+)\)\s*(.*)", route)
        # The platform cell can hold text such as "Train Cancelled"; keep only a platform number.
        pf = r["pf"][0] if r["pf"] and re.fullmatch(r"\d{1,2}[A-Z]?\*?", r["pf"][0]) else ""
        out.append({"train": m[1], "name": m[2].strip(), "from": rm[1] if rm else None, "to": rm[2] if rm else None,
                    "type": rm[3] if rm else None, "start_date": r["start"],
                    "arrival": parse_time(r["arr"], ntes_time), "departure": parse_time(r["dep"], ntes_time),
                    "platform": pf.rstrip("*") or None, "platform_final": bool(pf) and not pf.endswith("*")})
    return out


@contextmanager
def step(what):
    """Name the step that timed out, so the log shows where NTES is slow."""
    try:
        yield
    except TimeoutError:
        raise PageProblem(f"NTES did not respond within {TIMEOUT // 1000} s ({what})")


def open_live_station(page):
    with step("opening NTES"):
        page.goto(URL, wait_until="domcontentloaded", timeout=TIMEOUT)
    if "captcha" in page.content().lower():
        raise PageProblem("NTES is asking for a captcha")
    # The menu link is href="#", which also counts as a navigation, so match the real page.
    with step("Live Station menu"):
        with page.expect_navigation(url=lambda u: "opt=MainMenu" in u, wait_until="domcontentloaded", timeout=TIMEOUT):
            page.locator("a[onclick*=\"onMainMenu('liveStation'\"]").first.click()
        page.wait_for_function("typeof arrStationList !== 'undefined'", timeout=TIMEOUT)


def station_list(page):
    """Every station code NTES knows, from the Live Station search box."""
    open_live_station(page)
    return set(page.evaluate("arrStationList.map(s => s.code)"))


def read_station(page, code):
    open_live_station(page)
    name = page.evaluate("c => (arrStationList.find(s => s.code === c) || {}).name || null", code)
    if not name:
        raise PageProblem(f"station {code} is not in the NTES station list")
    page.fill("#jFromStationInput", f"{code} - {name}")
    page.keyboard.press("Escape")
    with step("train list"):
        with page.expect_navigation(url=lambda u: "opt=LiveStation" in u, wait_until="domcontentloaded", timeout=TIMEOUT):
            page.locator("input[name=find][value='Get Trains']").click()
    if "captcha" in page.content().lower():
        raise PageProblem("NTES is asking for a captcha")
    data = page.evaluate(ROWS_JS)
    if data is None:
        raise PageProblem("no train table on the page")
    now = datetime.now()
    stamp = re.search(r"\b(\d\d-[A-Z][a-z]{2}) (\d\d:\d\d)\b", page.inner_text("body"))
    if not stamp:
        raise PageProblem("NTES page time not found")
    ntes = datetime.strptime(f"{stamp[1]}-{now.year} {stamp[2]}", "%d-%b-%Y %H:%M")
    if ntes - now > timedelta(days=180):
        ntes = ntes.replace(year=now.year - 1)
    return {"station": code, "station_name": name, "ntes_time": ntes.isoformat(timespec="minutes"),
            "read_at": now.isoformat(timespec="seconds"), "trains": parse(data, code, ntes)}


def show(result):
    print(f"\n{result['station']} - {result['station_name']} | NTES time {result['ntes_time'][11:]} | {len(result['trains'])} trains")
    now = datetime.fromisoformat(result["ntes_time"])
    for t in result["trains"]:
        a = t["arrival"]
        if "cancelled" in (a["kind"], t["departure"]["kind"]):
            text = "CANCELLED"
        elif a["kind"] == "time":
            mins = int((datetime.fromisoformat(a["expected"]) - now).total_seconds() // 60)
            state = "ARRIVED" if a["final"] else f"due in {mins} min" if mins >= 0 else f"DUE NOW ({-mins} min past expected, arrival not reported)"
            text = f"arr {a['expected'][11:]} (sch {a['scheduled'][11:]}, late {a['late_min']})  {state}"
            if not a["final"] and mins <= 15:
                text += "  <== ALERT SM: WILL STOP"
        elif a["kind"] == "source":
            text = "starts here"
        else:
            text = f"CHECK BY HAND: {a.get('raw')}"
        print(f"  {t['train']:<6}{t['name'][:24]:<25} PF {t['platform'] or '-':<3} {text}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stations", nargs="+")
    ap.add_argument("--channel", default="msedge", help="msedge or chrome")
    ap.add_argument("--show", action="store_true", help="show the browser window")
    a = ap.parse_args()
    (HERE / "live").mkdir(exist_ok=True)
    code = 0
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel, headless=not a.show, args=LEAN)
        page = browser.new_page()
        for st in (s.upper() for s in a.stations):
            try:
                res = read_station(page, st)
                tmp = HERE / "live" / f"{st}.tmp"
                tmp.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
                tmp.replace(HERE / "live" / f"{st}.json")
                show(res)
            except (Error, PageProblem) as e:
                code = max(code, 2 if isinstance(e, PageProblem) else 1)
                print(f"\n{st}: NOT READ - {str(e).splitlines()[0]}")
                try:
                    (HERE / "live" / f"{st}_problem.html").write_text(page.content(), encoding="utf-8")
                except Error:
                    pass
        note = HERE / "ntes_disclaimer.txt"
        if not note.exists():
            try:
                page.goto(URL + "disclaimerDisplay.html", wait_until="domcontentloaded", timeout=TIMEOUT)
                note.write_text(page.inner_text("body"), encoding="utf-8")
                print("\nNTES disclaimer saved to ntes_disclaimer.txt")
            except Error as e:
                print("\nDisclaimer not saved:", str(e).splitlines()[0])
        browser.close()
    return code


if __name__ == "__main__":
    sys.exit(main())
