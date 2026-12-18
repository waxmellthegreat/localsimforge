@echo off
rem Start the SimForge desktop app.
cd /d "%~dp0.."
if not exist ".venv\Scripts\pythonw.exe" (
  echo The desktop app isn't installed yet. Run windows\setup.bat first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m gui %*
