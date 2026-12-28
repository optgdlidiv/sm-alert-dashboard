# SM alert dashboard (Delhi Division)

Alerts the Station Master when a train is about to reach their station and will stop there.
Advisory only: it does not replace block working, signals or control instructions.

## Run on the office PC (PowerShell, in this folder)

    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install playwright
    .\.venv\Scripts\python.exe sm_dashboard.py

Then open http://localhost:8765. Uses the installed Microsoft Edge (`--channel chrome` for Chrome).

Or double-click `start_dashboard.bat`: it updates, starts and opens the dashboard.

Keep the dashboard tab visible and click "Turn sound on" after opening it. Run `check_codes.py` once
to list any station codes NTES does not know. Daily logs are in `logs/`.

## Files

- `sm_dashboard.py`: local server; reads NTES for stations open in a browser, at most every 3 minutes each.
- `ntes_fetch.py`: reads one NTES Live Station page. A failed read is never shown as "no trains".
- `index.html`: the SM screen.
- `sections.json`: WTT 98 sections and stations in line order.

## Status

Live reading has worked on the office PC (Kurukshetra and Ghaziabad). Only the PC running it can open it.
Whether NTES permits automated reading is not yet confirmed.
