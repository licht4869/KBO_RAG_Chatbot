@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\prepare_chatbot_environment.ps1"
if errorlevel 1 (
    pause
    exit /b 1
)
rem Hand off to a separate console so cmd.exe never receives Ctrl+C.
start "KBO AI Chatbot" /D "%~dp0" "%~dp0.venv\Scripts\python.exe" "%~dp0chatbot_launcher.py"
exit /b %ERRORLEVEL%
