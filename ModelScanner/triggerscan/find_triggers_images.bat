@echo off
rem Like find_triggers.bat, but also draws comparison pictures (much slower).
call "%~dp0..\..\workbench.cmd" triggers %* --images
if not defined NOPAUSE pause
