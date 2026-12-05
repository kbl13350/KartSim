@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set "PYTHONUTF8=1"
if exist "%~dp0.cache\setup-ok" if exist "%~dp0.venv\Scripts\python.exe" goto run
echo ============================================
echo  First run: preparing Python, Node.js and game resources.
echo  Setup can resume if interrupted. Run start.bat again to continue.
echo ============================================
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0webclone\bootstrap.ps1"
if errorlevel 1 goto failed
set /p SETUP_PY=<"%~dp0.cache\python-path.txt"
if exist "%~dp0.tools\node\node.exe" set "PATH=%~dp0.tools\node;%PATH%"
"%SETUP_PY%" webclone\setup_env.py
if errorlevel 1 goto failed

:run
set "PY=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0.tools\node\node.exe" set "PATH=%~dp0.tools\node;%PATH%"
cd /d "%~dp0"
echo ============================================
echo  KartSim Panel  http://127.0.0.1:8890/
echo  Training, replays and map sections open from this panel.
echo  Keep this window open while using the panel.
echo  Closing it also stops all background services and child processes.
echo ============================================
"%PY%" webclone\rl\panel.py --start-services %*
if errorlevel 1 pause
exit /b

:failed
echo.
echo Setup failed. Check the messages above, then run start.bat again.
pause
exit /b 1
