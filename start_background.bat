@echo off
rem Double-click to update and start the NTES reader with no window. The block is in
rem brackets so that an update to this file cannot upset the run in progress.
cd /d "%~dp0"
(
  git pull --ff-only
  if not exist .venv\Scripts\python.exe python -m venv .venv
  .venv\Scripts\python.exe -c "import playwright" 2>nul || .venv\Scripts\python.exe -m pip install --quiet playwright
  start "" .venv\Scripts\pythonw.exe publish.py
  echo Reader started in the background. To stop it, run stop_publisher.bat
  timeout /t 8
)
