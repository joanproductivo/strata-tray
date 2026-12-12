@echo off
rem Runs install.ps1 without changing the PowerShell execution policy of the system (Bypass is for this run only).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if "%~1"=="" pause
