@echo off
rem Drag a LoRA file, or a folder of them, onto this file.
call "%~dp0..\..\workbench.cmd" triggers %* 
if not defined NOPAUSE pause
