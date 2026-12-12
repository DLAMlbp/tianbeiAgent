@echo off
chcp 65001 >nul
rem Usage: double-click to use the current folder as workspace,
rem        or run:  start.bat D:\your_project
"%~dp0.venv\Scripts\python.exe" -m agent %*
pause
