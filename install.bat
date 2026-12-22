@echo off
:: install.bat - Install V2Ray/Xray Subscription Engine dependencies
:: Checks Python, creates venv, installs requirements, downloads Xray-core

setlocal enabledelayedexpansion

cd /d "%~dp0"

echo ==========================================
echo V2Ray/Xray Subscription Engine - Installer
echo ==========================================

:: Check Python
where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python not found in PATH.
    echo Please install Python 3.11+ from https://python.org
    echo and ensure "Add Python to PATH" is checked during installation.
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
    echo [OK] Virtual environment created.
) else (
    echo [OK] Virtual environment already exists.
)

:: Install requirements
echo [INFO] Installing Python dependencies...
call venv\Scripts\activate.bat
pip install --upgrade pip
pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install requirements.
    pause
    exit /b 1
)
echo [OK] Requirements installed.

:: Download Xray-core
echo [INFO] Downloading Xray-core binary...
python -c "
import asyncio, sys
sys.path.insert(0, '.')
from tester import download_xray
import aiohttp
async def main():
    async with aiohttp.ClientSession() as s:
        ok = await download_xray(s)
        print('Xray download:' + (' OK' if ok else ' FAILED'))
asyncio.run(main())
"
if errorlevel 1 (
    echo [WARNING] Xray download failed. You can download it manually later.
) else (
    echo [OK] Xray-core downloaded.
)

echo.
echo [INFO] Installation complete!
echo Run: .\run.bat
echo Run: .\update.bat  (to fetch and test proxies)
pause
