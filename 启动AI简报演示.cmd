@echo off
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" -B -X utf8 scripts\run_local_ai.py --demo
if errorlevel 1 pause
