@echo off
rem Run in an x64 Native Tools for Visual Studio prompt with Git and Python 3 available.
python "%~dp0build.py" windows
exit /b %errorlevel%
