@echo off
:: diagnose.bat - Run connection diagnostics and system health check

setlocal enabledelayedexpansion

cd /d "%~dp0"

echo ==========================================
echo V2Ray/Xray Subscription Engine - Diagnostics
echo ==========================================

:: Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    pause
    exit /b 1
)

call venv\Scripts\activate.bat 2>nul || (
    echo [WARNING] Virtual environment not found. Using system Python.
)

echo [INFO] Running system health check...
python -c "
import sys
sys.path.insert(0, '.')
from scheduler import perform_health_check, print_health_check
print_health_check()
"

echo.
echo [INFO] Checking subscription files...
python -c "
import sys, os
sys.path.insert(0, '.')
from subscription import print_file_summary
print_file_summary()
"

echo.
echo [INFO] Checking Xray binary...
python -c "
import sys, os
sys.path.insert(0, '.')
from config import XRAY_EXE_WINDOWS, XRAY_BIN_LINUX, IS_WINDOWS
path = XRAY_EXE_WINDOWS if IS_WINDOWS else XRAY_BIN_LINUX
if os.path.exists(path):
    print(f'[OK] Xray binary found: {path} ({os.path.getsize(path)} bytes)')
else:
    print(f'[WARNING] Xray binary not found at: {path}')
    print('          Run install.bat to download it.')
"

echo.
echo [INFO] Done. Check logs/engine.log for detailed logs.
pause
