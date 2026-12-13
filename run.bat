@echo off
chcp 65001 >nul
title HotSeat - LHB Seat Labeler
cd /d "%~dp0"

rem ???? python ?????????????????? start

set "PY="
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if not defined PY (
  where py >nul 2>nul && set "PY=py"
)
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY goto nopython

echo [Python] %PY%
%PY% -c "import flask, requests" >nul 2>nul
if errorlevel 1 (
  echo [deps] installing flask / requests ...
  %PY% -m pip install -r requirements.txt
)

echo.
echo   HotSeat  is starting, browser will open by itself
echo   http://127.0.0.1:5173
echo   Keep this window open. Close it to stop the server.
echo.
%PY% app.py
goto end

:nopython
echo [ERROR] Python not found. Install Python 3.9+ and tick "Add to PATH".
pause
exit /b 1

:end
pause
