@echo off
chcp 65001 >nul
setlocal
set "SCRIPT=%~dp0sticky_note.py"
set "PY="

rem 1) Override via environment variable STICKYNOTE_PYTHON
if defined STICKYNOTE_PYTHON (
  if exist "%STICKYNOTE_PYTHON%" set "PY=%STICKYNOTE_PYTHON%"
)
if defined PY goto :menu

rem 2) Bundled python under %USERPROFILE%\.workbuddy-ai (any version folder)
for /d %%d in ("%USERPROFILE%\.workbuddy-ai\binaries\python\versions\*") do (
  if exist "%%~d\python.exe" set "PY=%%~d\python.exe"
)
if defined PY goto :menu

rem 3) python on PATH (skip Microsoft Store alias)
for /f "delims=" %%p in ('where python 2^>nul') do (
  echo %%p | findstr /i "WindowsApps" >nul || set "PY=%%p"
)
if defined PY goto :menu

rem 4) Common install locations
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if exist "%LOCALAPPDATA%\Programs\Python\Python311\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
if defined PY goto :menu

echo [ERROR] Python 3 not found.
pause
exit /b 1

:menu
cls
echo ============================================
echo        Sticky Note - Autostart Setup
echo ============================================
echo.
echo   [1] Enable autostart (run at Windows login)
echo   [2] Disable autostart
echo   [3] Check current status
echo   [4] Exit
echo.
choice /c 1234 /n /m "Choose 1-4: "
if errorlevel 4 exit /b 0
if errorlevel 3 goto :status
if errorlevel 2 goto :disable
if errorlevel 1 goto :enable

:enable
"%PY%" "%SCRIPT%" --install-autostart
goto :done

:disable
"%PY%" "%SCRIPT%" --uninstall-autostart
goto :done

:status
"%PY%" "%SCRIPT%" --autostart-status
goto :done

:done
echo.
pause
exit /b 0
