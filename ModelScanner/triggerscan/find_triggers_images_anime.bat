@echo off
rem Like find_triggers_images.bat, but draws with the anime model.
call "%~dp0..\..\workbench.cmd" triggers %* --images --model anime
if not defined NOPAUSE pause
