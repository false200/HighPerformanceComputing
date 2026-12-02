@echo off
title Lattice — USER
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\user_submit.ps1"
echo.
pause
