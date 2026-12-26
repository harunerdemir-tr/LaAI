@echo off
chcp 65001 >nul
title LaAI
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m laai %*
if errorlevel 1 pause
