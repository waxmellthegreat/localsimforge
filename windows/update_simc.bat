@echo off
rem Build the newest simc and restart the server (the desktop app's Update button does the same).
rem   update_simc.bat              newest commit
rem   update_simc.bat ^<full sha^>   a specific commit, e.g. to roll back
cd /d "%~dp0.."
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
%PY% windows\update_simc.py %*
echo.
pause
