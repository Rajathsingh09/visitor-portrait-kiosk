@echo off
cd /d "%~dp0.." || exit /b 1
start "" "%CD%\.venv\Scripts\pythonw.exe" -m launchers.portrait_app
