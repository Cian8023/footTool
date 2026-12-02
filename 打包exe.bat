@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ============================================
echo    Sticky Note - Build standalone EXE
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python 3 not found on PATH.
  pause
  exit /b 1
)

python -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
  echo [INFO] PyInstaller not found, installing...
  python -m pip install pyinstaller
  if errorlevel 1 (
    echo [ERROR] Failed to install PyInstaller.
    pause
    exit /b 1
  )
)

echo [INFO] Building single-file EXE (no console window)...
python -m PyInstaller --noconfirm --clean --onefile --noconsole ^
  --name StickyNote sticky_note.py
if errorlevel 1 (
  echo [ERROR] Build failed.
  pause
  exit /b 1
)

echo.
echo [OK] Done: dist\StickyNote.exe
echo Note: notes\ and config.json stay next to the EXE at runtime.
pause
