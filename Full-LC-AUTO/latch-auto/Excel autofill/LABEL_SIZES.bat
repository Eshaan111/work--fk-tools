@echo off
setlocal
cd /d "%~dp0"
python label_sizes.py %*
if errorlevel 1 pause
