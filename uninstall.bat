@echo off
setlocal
cd /d "%~dp0"

rem Pick a Python: venv python if present, else py launcher, else python in PATH.
set "PY="
if exist "%~dp0.venv\Scripts\python.exe" set "PY="%~dp0.venv\Scripts\python.exe""
if not defined PY (
  where py >nul 2>&1 && set "PY=py -3"
)
if not defined PY (
  where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo ERROR: Python not found in PATH - cannot run the uninstaller.
  pause
  exit /b 2
)

%PY% "%~dp0install.py" uninstall
set "RC=%ERRORLEVEL%"
echo.
if "%RC%"=="0" (
  echo Done. Reload MCP servers in Cursor if it still lists delphi-debugger.
) else (
  echo Uninstall finished with errorlevel %RC%.
)
pause
exit /b %RC%
