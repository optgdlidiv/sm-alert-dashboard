"""Save one NTES train running status page, so the code to read passing trains can be written.

    python record_train.py

A browser opens. Search the train yourself (Spot Your Train), open "Non-Stopping Stations"
so GZB shows, then come back here and press Enter. Nothing is clicked or typed for you.
"""
import time
from pathlib import Path

from playwright.sync_api import Error, sync_playwright

OUT = Path(__file__).resolve().parent / "recording"


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=False)
        context = browser.new_context()
        context.new_page().goto("https://enquiry.indianrail.gov.in/mntes/", timeout=60000)
        input("Show the train's running status with GZB visible, then press Enter here... ")
        parts = []
        for page in context.pages:
            for frame in page.frames:
                try:
                    parts.append(f"<!-- URL: {frame.url} -->\n{frame.content()}")
                except Error:
                    pass
        OUT.mkdir(exist_ok=True)
        path = OUT / f"train_{time.strftime('%Y%m%d_%H%M%S')}.html"
        path.write_text("\n".join(parts), encoding="utf-8")
        print("Saved:", path)
        browser.close()


if __name__ == "__main__":
    main()
