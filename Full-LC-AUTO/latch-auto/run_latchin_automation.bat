@echo off
cd /d "%~dp0"
python latchin_queue.py
if errorlevel 1 pause
