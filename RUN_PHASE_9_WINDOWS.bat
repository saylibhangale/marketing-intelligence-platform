@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 run_phase9.py
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python 3.10 or newer is required.
        pause
        exit /b 1
    )
    python run_phase9.py
)
set "STATUS=%ERRORLEVEL%"
echo.
if "%STATUS%"=="0" (
    echo Phase 9 completed successfully.
) else (
    echo Phase 9 failed. Review the logs folder.
)
pause
exit /b %STATUS%
