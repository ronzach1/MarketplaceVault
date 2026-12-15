@echo off
setlocal
cd /d "%~dp0.."
if exist ".venv\Scripts\python.exe" goto launch
echo Create the local Python environment and install requirements.txt first.
pause
exit /b 1
:launch
".venv\Scripts\python.exe" -m marketplace_vault desktop %*
exit /b %errorlevel%
