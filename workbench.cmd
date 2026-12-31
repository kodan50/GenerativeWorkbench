@echo off
rem Runs the workbench with the Python that uv manages. Fetches what it needs on first run.
setlocal
set "ROOT=%~dp0"
set "UV=%ROOT%cache\uv\uv.exe"
rem First run: install.ps1 fetches uv, then comes back here. Bypass applies to this one script only.
if not exist "%UV%" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%install.ps1" %*
    exit /b
)
set "UV_PYTHON_INSTALL_DIR=%ROOT%cache\uv\python"
set "UV_CACHE_DIR=%ROOT%cache\uv\uv-cache"
rem Install only when Python is missing. "uv python install" rewrites the link to Python every time, and another
rem command starting Python at that moment fails ("python312.dll was not found", or a standard module is missing).
set "PY="
for /f "usebackq delims=" %%P in (`""%UV%" python find 3.12 --no-config --managed-python 2>nul"`) do set "PY=%%P"
if defined PY goto run
"%UV%" python install 3.12 --no-config --quiet --no-bin --no-registry
if errorlevel 1 exit /b 1
for /f "usebackq delims=" %%P in (`""%UV%" python find 3.12 --no-config --managed-python"`) do set "PY=%%P"
:run
rem Python is started directly, not through "uv run", so a server can outlive this window.
set "PYTHONPATH=%ROOT%."
"%PY%" -B -P -m workbench %*
exit /b %errorlevel%
