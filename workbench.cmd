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
"%UV%" python install 3.12 --no-config --quiet --no-bin --no-registry
if errorlevel 1 exit /b 1
rem Python is started directly, not through "uv run", so a server can outlive this window.
for /f "usebackq delims=" %%P in (`""%UV%" python find 3.12 --no-config --managed-python"`) do set "PY=%%P"
set "PYTHONPATH=%ROOT%."
"%PY%" -B -P -m workbench %*
exit /b %errorlevel%
