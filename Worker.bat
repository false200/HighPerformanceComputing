@echo off
title Lattice — WORKER
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\worker_join.ps1" %*
echo.
pause
