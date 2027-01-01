@echo off
setlocal
cd /d "%~dp0"
python extract_sizes.py %*
echo.
pause
