@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PY=python"
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"

echo ============================================
echo  按键 JSON 转换为本地 AI 重放格式
echo  可以把一个 JSON 文件拖到本 BAT 上。
echo  输出保存在原文件旁，不覆盖已有文件。
echo ============================================
if not "%~1"=="" goto arguments

set "KEY_INPUT="
set /p "KEY_INPUT=请输入或拖入 JSON 文件路径，然后回车："
if not defined KEY_INPUT exit /b 0
set "KEY_INPUT=%KEY_INPUT:"=%"
"%PY%" "%~dp0webclone\live\convert_keys.py" "%KEY_INPUT%"
goto finished

:arguments
"%PY%" "%~dp0webclone\live\convert_keys.py" %*

:finished
set "KEY_RESULT=%ERRORLEVEL%"
echo.
if "%KEY_RESULT%"=="0" echo 转换命令执行完成。
if not "%KEY_RESULT%"=="0" echo 转换失败，请查看上方原因。
pause
exit /b %KEY_RESULT%
