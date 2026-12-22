@echo off
:: update.bat - One-shot subscription update for Windows
:: Runs harvester -> tester -> builder in sequence

setlocal enabledelayedexpansion

cd /d "%~dp0"

echo ==========================================
echo V2Ray/Xray Subscription Engine - Updater
echo ==========================================

:: Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    pause
    exit /b 1
)

:: Activate venv if exists
if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
) else (
    echo [WARNING] Virtual environment not found. Using system Python.
)

:: Install requirements
echo [INFO] Installing requirements...
pip install -r requirements.txt

:: Run complete update pipeline
echo [INFO] Running complete update pipeline (harvest + test + build)...
python main.py

echo.
echo [INFO] Update complete.
echo Check the sub/ folder for your subscription files.
pause
