@echo off
:: run.bat - Windows launcher for V2Ray/Xray Subscription Engine
:: Checks Python, creates venv, installs requirements, launches main.py

setlocal enabledelayedexpansion

cd /d "%~dp0"

echo ==========================================
echo V2Ray/Xray Subscription Engine
echo ==========================================

:: Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    echo Please install Python 3.11+ from https://python.org
    pause
    exit /b 1
)

echo [OK] Python found:
python --version

:: Create virtual environment if not exists
if not exist "venv\Scripts\activate.bat" (
    echo [INFO] Creating virtual environment...
    python -m venv venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
) else (
    echo [OK] Virtual environment exists.
)

:: Install requirements
echo [INFO] Installing requirements...
call venv\Scripts\activate.bat
pip install -r requirements.txt >nul 2>&1
if errorlevel 1 (
    echo [WARNING] Some requirements may not be installed.
)

echo [INFO] Starting V2Ray/Xray Subscription Engine...
echo.
call venv\Scripts\activate.bat && python main.py

if errorlevel 1 (
    echo.
    echo [ERROR] Program exited with code %errorlevel%.
    pause
)
