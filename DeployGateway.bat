@echo off
title Lattice — Deploy Gateway
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0deploy\deploy.ps1"
echo.
pause
