@echo off
cd /d "%~dp0"
set FK_LAPTOP_NAME=ASUS
set FIREFOX_PROFILE=seema
python latchin_automation.py --demo --autorun
if errorlevel 1 pause
