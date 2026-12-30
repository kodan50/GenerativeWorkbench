@echo off
rem Double-click: pick a folder of models and see what GWB can run. Uses the Python that workbench.cmd set up.
setlocal
set "ROOT=%~dp0..\"
set "UV=%ROOT%cache\uv\uv.exe"
if not exist "%UV%" (
    echo Run workbench.cmd once first, so that Python is set up.
    pause
    exit /b 1
)
set "UV_PYTHON_INSTALL_DIR=%ROOT%cache\uv\python"
set "UV_CACHE_DIR=%ROOT%cache\uv\uv-cache"
for /f "usebackq delims=" %%P in (`""%UV%" python find 3.12 --no-config --managed-python"`) do set "PY=%%P"
if not defined PY (
    echo Run workbench.cmd once first, so that Python is set up.
    pause
    exit /b 1
)
start "" "%PY:python.exe=pythonw.exe%" -B "%~dp0window.py"
