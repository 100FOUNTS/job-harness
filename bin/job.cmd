@echo off
setlocal DisableDelayedExpansion
set "PYTHONUTF8=1"
rem job launcher for Windows: runs bin\job with the first Python 3 found.
if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\python.exe" goto :venv
where py >nul 2>nul && py -3 -c "import sys;sys.exit(sys.version_info[:2] < (3,9))" >nul 2>nul && goto :py
where python >nul 2>nul && python -c "import sys;sys.exit(sys.version_info[:2] < (3,9))" >nul 2>nul && goto :python
where python3 >nul 2>nul && python3 -c "import sys;sys.exit(sys.version_info[:2] < (3,9))" >nul 2>nul && goto :python3
echo Python 3.9 or newer was not found. Install it from https://www.python.org/downloads/ and try again. 1>&2
exit /b 1
:venv
"%VIRTUAL_ENV%\Scripts\python.exe" "%~dp0job" %*
exit /b %errorlevel%
:py
py -3 "%~dp0job" %*
exit /b %errorlevel%
:python
python "%~dp0job" %*
exit /b %errorlevel%
:python3
python3 "%~dp0job" %*
exit /b %errorlevel%
