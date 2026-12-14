@echo off
powershell.exe -NoProfile -File "%~dp0Install Portrait Studio.ps1"
if errorlevel 1 pause
