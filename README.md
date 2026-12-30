# SM alert dashboard (Delhi Division)

Alerts the Station Master when a train is about to reach their station and will stop there.
Advisory only: it does not replace block working, signals or control instructions.

Screen: https://optgdlidiv.github.io/sm-alert-dashboard/

## How it works

1. The office PC reads NTES Live Station for the codes in `stations.txt`.
2. It pushes `live.json` to the `data` branch (one commit, overwritten each time).
3. The GitHub Pages screen reads that file and alerts.

`gzb.json` splits GZB by route (MTC, MB, CYZ, GZB only) with UP/DN, train counts per weekday and the
scheduled times of trains that pass without stopping. The publisher checks each passing train on NTES from 30 minutes before its
scheduled time until it has passed (`train_fetch.py`; test one with `python train_fetch.py 12566`).

## Office PC (PowerShell, in this folder)

    git pull
    .\.venv\Scripts\python.exe publish.py

Or double-click `start_publisher.bat`. To run with no window, use `start_background.bat`,
and `stop_publisher.bat` to stop it; today's log in `logs/` shows what it is doing. The first push opens a GitHub sign-in window. Keep the window open.

## One-time: turn on the page

Repository Settings > Pages > Deploy from a branch > `main`, folder `/ (root)` > Save.

## Files

- `publish.py`: reads NTES and pushes the data. Daily logs in `logs/`.
- `ntes_fetch.py`: reads one NTES Live Station page. A failed read is never shown as "no trains".
- `index.html`: the SM screen. `sections.json`: the seven sections and their stations in line order.
- `stations.txt`: stations to read (also add each to its section's `live` list in `sections.json`). `check_codes.py`: lists section codes NTES does not know.

## Timing

A station is read about every 3 minutes (longer with many stations) and the screen checks every 90 seconds,
so a change in NTES normally shows within about 6 minutes, or about 10 if GitHub limits the screen's requests.
The screen warns when data is 12 minutes old.
