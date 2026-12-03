@echo off
rem Dhoop host: double-click to open the test bench on Windows.
rem   First run sets up Python packages (a few minutes, needs internet).
rem   Extra options pass through, e.g.  "Dhoop Host.bat" --fake   or   --serial COM5
rem   Add --reinstall to rebuild the environment after an update.
setlocal
cd /d "%~dp0"
title Dhoop host

rem The environment lives outside this folder so cloud sync doesn't copy ~400 MB.
set "VENV=%USERPROFILE%\.venvs\dhoop-host"
set "PY=%VENV%\Scripts\python.exe"

if /i "%~1"=="--reinstall" (
    shift
    if exist "%VENV%" rmdir /s /q "%VENV%"
)

rem Prefer uv when it's installed: fastest, uses the exact locked versions.
where uv >nul 2>nul
if not errorlevel 1 (
    set "UV_PROJECT_ENVIRONMENT=%VENV%"
    uv run dhoop-host %1 %2 %3 %4 %5 %6
    goto done
)

if exist "%PY%" goto run

echo Setting up Dhoop host for the first time...
set "BASE="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "BASE=py -3"
if not defined BASE python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul && set "BASE=python"
if not defined BASE (
    echo.
    echo Python 3.10 or newer was not found.
    echo Install it from https://www.python.org/downloads/  ^(tick "Add python.exe to PATH"^),
    echo then double-click this file again.
    pause
    exit /b 1
)

%BASE% -m venv "%VENV%"
if errorlevel 1 goto failed
"%PY%" -m pip install --upgrade pip
"%PY%" -m pip install -e .
if errorlevel 1 goto failed

:run
"%PY%" -m dhoop_host %1 %2 %3 %4 %5 %6
goto done

:failed
echo.
echo Setup failed. Check the messages above (internet connection, Python version),
echo then run this file again with --reinstall.
if exist "%VENV%" rmdir /s /q "%VENV%"
pause
exit /b 1

:done
rem Keep the window open if the app exited with an error, so it can be read.
if errorlevel 1 pause
endlocal
