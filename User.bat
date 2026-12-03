@echo off
title Lattice — USER (submit files to workers)
cd /d "%~dp0"

REM Gateway + join token baked in — just run this bat
if not defined LATTICE_MASTER set "LATTICE_MASTER=18.206.37.57:9100"
if not defined HPC_JOIN_TOKEN if exist "key\join_token.txt" (
  set /p HPC_JOIN_TOKEN=<key\join_token.txt
)
if not defined HPC_JOIN_TOKEN set "HPC_JOIN_TOKEN=JrLm1Dq0IuMcobOCsKBhtVlR8xE4fGTw"
set "PYTHONPATH=%CD%"

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\user_submit.ps1"
echo.
pause
