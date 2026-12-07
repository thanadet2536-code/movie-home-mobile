@echo off
setlocal
chcp 65001 >nul 2>&1
cd /d "%~dp0"

set "SCRIPT=%~dp0home_stream_pc.py"
if not exist "%SCRIPT%" (
    echo [ERROR] Could not find "%SCRIPT%".
    pause
    exit /b 1
)

rem If arguments were provided (e.g. --headless, --help), run in console mode
if not "%~1"=="" goto :run_console

rem GUI mode: prefer pythonw / pyw -3 so no extra console window stays open
py -3 -c "import sys; raise SystemExit(0 if sys.version_info[0] >= 3 else 1)" >nul 2>&1
if %ERRORLEVEL%==0 (
    where pyw >nul 2>&1
    if %ERRORLEVEL%==0 (
        start "" pyw -3 "%SCRIPT%"
        exit /b 0
    )
    start "" py -3 "%SCRIPT%"
    exit /b 0
)

python -c "import sys; raise SystemExit(0 if sys.version_info[0] >= 3 else 1)" >nul 2>&1
if %ERRORLEVEL%==0 (
    where pythonw >nul 2>&1
    if %ERRORLEVEL%==0 (
        start "" pythonw "%SCRIPT%"
        exit /b 0
    )
    start "" python "%SCRIPT%"
    exit /b 0
)

goto :missing_python

:run_console
py -3 -c "import sys; raise SystemExit(0 if sys.version_info[0] >= 3 else 1)" >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 "%SCRIPT%" %*
    exit /b %ERRORLEVEL%
)

python -c "import sys; raise SystemExit(0 if sys.version_info[0] >= 3 else 1)" >nul 2>&1
if %ERRORLEVEL%==0 (
    python "%SCRIPT%" %*
    exit /b %ERRORLEVEL%
)

:missing_python
echo ============================================================
echo   HomeStream PC - Python 3 is required / ไม่พบ Python 3
echo ============================================================
echo.
echo   Please install Python 3 from:
echo     https://www.python.org/downloads/
echo.
echo   IMPORTANT: Check "Add python.exe to PATH" during setup!
echo   (สำคัญ: กรุณาติ๊กถูกช่อง "Add python.exe to PATH" ตอนติดตั้ง)
echo.
pause
exit /b 1
