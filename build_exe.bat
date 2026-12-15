@echo off
title Macro Maker — Build .exe
echo.
echo  ========================================
echo   Macro Maker — Build Standalone .exe
echo  ========================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo  [ERROR] Python not found. Install from https://python.org
    pause
    exit /b 1
)

echo  Installing build dependencies...
pip install pyinstaller "customtkinter<6" pyautogui pynput pillow pystray --quiet --upgrade

echo  Getting the AutoHotkey v2 engine for the Scripts page...
python tools\get_ahk.py
if errorlevel 1 (
    echo  [ERROR] Could not download the AutoHotkey engine.
    pause
    exit /b 1
)

echo.
echo  Building .exe (this takes ~30 seconds)...
echo.

pyinstaller ^
    --onefile ^
    --windowed ^
    --name "MacroMaker" ^
    --icon icon.ico ^
    --add-data "icon.ico;." ^
    --add-binary "ahk\AutoHotkey64.exe;ahk" ^
    --add-data "ahk\license.txt;ahk" ^
    --add-data "ahk\version.txt;ahk" ^
    --add-data "auto_clicker.py;." ^
    --add-data "macro_runner.py;." ^
    --add-data "hotkeys.py;." ^
    --add-data "macro_recorder.py;." ^
    --add-data "mouse_jiggler.py;." ^
    --add-data "tray.py;." ^
    --hidden-import pystray._win32 ^
    --hidden-import pynput.keyboard._win32 ^
    --hidden-import pynput.mouse._win32 ^
    --collect-all customtkinter ^
    main.py

if errorlevel 1 (
    echo.
    echo  [ERROR] Build failed. See output above.
    pause
    exit /b 1
)

echo.
echo  ========================================
echo   SUCCESS!
echo   Your .exe is at:  dist\MacroMaker.exe
echo  ========================================
echo.
echo  Share the file at dist\MacroMaker.exe with anyone.
echo  They do NOT need Python installed.
echo.
pause
