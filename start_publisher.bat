@echo off
rem Double-click to update and start reading NTES. The block is in brackets
rem so that an update to this file cannot upset the run in progress.
cd /d "%~dp0"
(
  git pull --ff-only
  if not exist .venv\Scripts\python.exe python -m venv .venv
  .venv\Scripts\python.exe -c "import playwright" 2>nul || .venv\Scripts\python.exe -m pip install --quiet playwright
  .venv\Scripts\python.exe publish.py
  pause
)
