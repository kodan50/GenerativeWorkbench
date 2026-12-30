@echo off
rem Double-click to install Generative Workbench (asks where). Add -Uninstall to remove it.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup\install-windows.ps1" %*
if "%~1"=="" pause
