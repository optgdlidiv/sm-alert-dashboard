# SM alert dashboard (Delhi Division)

Alerts the Station Master when a train is about to reach their station and will stop there.
Advisory only: it does not replace block working, signals or control instructions.

## Run on the office PC (PowerShell, in this folder)

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install playwright
    .\.venv\Scripts\python.exe sm_dashboard.py

Then open http://localhost:8765. Uses the installed Microsoft Edge (`--channel chrome` for Chrome).

## Files

- `sm_dashboard.py`: local server; reads NTES for stations open in a browser, at most every 3 minutes each.
- `ntes_fetch.py`: reads one NTES Live Station page. A failed read is never shown as "no trains".
- `index.html`: the SM screen.
- `sections.json`: WTT 98 sections and stations in line order.

## Status

Tested on a recorded Kurukshetra page only, not yet on live NTES. Only the PC running it can open it.
Whether NTES permits automated reading is not yet confirmed.
