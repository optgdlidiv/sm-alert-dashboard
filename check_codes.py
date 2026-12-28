"""List station codes in the dashboard's sections that NTES does not know. Reads NTES once.

    python check_codes.py
"""
import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import Error, sync_playwright

import ntes_fetch

HERE = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="msedge", help="msedge or chrome")
    a = ap.parse_args()
    d = json.loads((HERE / "sections.json").read_text(encoding="utf-8"))
    with sync_playwright() as p:
        browser = p.chromium.launch(channel=a.channel, args=ntes_fetch.LEAN)
        page = browser.new_page()
        try:
            ntes = ntes_fetch.station_list(page)
        except (Error, ntes_fetch.PageProblem) as e:
            print("NOT CHECKED -", str(e).splitlines()[0])
            return 1
        finally:
            browser.close()
    seen, missing = set(), 0
    for sec in d["sections"]:
        for s in sec["stations"]:
            code = d["aliases"].get(s["code"], s["code"])
            if s["type"] != "station" or code in seen:
                continue
            seen.add(code)
            if code not in ntes:
                missing += 1
                print(f"{code:<6} {s['name']}  (section {sec['no']})")
    print(f"{missing} of {len(seen)} station codes are not in the NTES list.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
