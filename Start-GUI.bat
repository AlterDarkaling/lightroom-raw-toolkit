@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYW="
set "FIRST_PY="

for /f "delims=" %%P in ('where python.exe 2^>nul') do (
    echo %%P | findstr /I "WindowsApps" >nul
    if errorlevel 1 (
        if not defined FIRST_PY set "FIRST_PY=%%P"
        if not defined PYW (
            "%%P" -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PySide6','PIL','send2trash')) else 1)" >nul 2>&1
            if not errorlevel 1 (
                if exist "%%~dpPpythonw.exe" (set "PYW=%%~dpPpythonw.exe") else (set "PYW=%%P")
            )
        )
    )
)

if not defined PYW (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%D\python.exe" (
            if not defined FIRST_PY set "FIRST_PY=%%D\python.exe"
            if not defined PYW (
                "%%D\python.exe" -c "import importlib.util as u, sys; sys.exit(0 if all(u.find_spec(m) for m in ('PySide6','PIL','send2trash')) else 1)" >nul 2>&1
                if not errorlevel 1 (
                    if exist "%%D\pythonw.exe" (set "PYW=%%D\pythonw.exe") else (set "PYW=%%D\python.exe")
                )
            )
        )
    )
)

if not defined PYW (
    if defined FIRST_PY (
        echo [ERROR] Found Python at "%FIRST_PY%" but GUI dependencies are missing.
        echo         Please run: "%FIRST_PY%" -m pip install -r requirements-gui.txt
    ) else (
        echo [ERROR] Python 3.10+ not found. Please install Python 3.10+ and run:
        echo         pip install -r requirements-gui.txt
    )
    pause
    exit /b 1
)

if "%~1"=="" (
    start "" "%PYW%" -m app.main
) else (
    start "" "%PYW%" -m app.main --root "%~1"
)
endlocal
