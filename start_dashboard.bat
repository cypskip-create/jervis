@echo off
cd /d "%~dp0"
set PYTHONPATH=src
.venv\Scripts\python.exe -m trading_platform.dashboard --host 127.0.0.1 --port 8787 --open --reload
pause
