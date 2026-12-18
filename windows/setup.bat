@echo off
rem One-time setup: settings, simc build, server, desktop app, shortcuts.
rem Safe to run again. Options: --no-build  --no-shortcuts  --yes
cd /d "%~dp0.."
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% windows\setup.py %*
echo.
pause
