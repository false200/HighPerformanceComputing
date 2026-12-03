@echo off
title Lattice — DEMO LONG JOB (~2 min)
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\demo_long_submit.ps1"
echo.
pause
