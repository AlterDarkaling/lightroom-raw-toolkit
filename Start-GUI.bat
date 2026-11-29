@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYW="
for /f "delims=" %%P in ('where pythonw.exe 2^>nul') do (
    echo %%P | findstr /I "WindowsApps" >nul
    if errorlevel 1 if not defined PYW set "PYW=%%P"
)
if not defined PYW (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%D\pythonw.exe" if not defined PYW set "PYW=%%D\pythonw.exe"
    )
)
if not defined PYW (
    for /f "delims=" %%P in ('where python.exe 2^>nul') do (
        echo %%P | findstr /I "WindowsApps" >nul
        if errorlevel 1 if not defined PYW set "PYW=%%P"
    )
)

if not defined PYW (
    echo [ERROR] Python 3.10+ not found. Please install Python 3.10+ and run:
    echo         pip install -r requirements-gui.txt
    pause
    exit /b 1
)

if "%~1"=="" (
    start "" "%PYW%" -m app.main
) else (
    start "" "%PYW%" -m app.main --root "%~1"
)
endlocal
