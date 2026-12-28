@echo off
rem Asks the background reader to stop; it finishes the read in hand first.
cd /d "%~dp0"
type nul > .stop
echo Stop requested. The reader closes within a minute.
timeout /t 8
