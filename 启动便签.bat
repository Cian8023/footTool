@echo off
setlocal enabledelayedexpansion
set "SCRIPT=%~dp0sticky_note.py"
set "PYW="

rem 1) Override via environment variable STICKYNOTE_PYTHON
if defined STICKYNOTE_PYTHON (
  if exist "%STICKYNOTE_PYTHON%" set "PYW=%STICKYNOTE_PYTHON%"
)
if defined PYW goto :found

rem 2) Bundled pythonw under %USERPROFILE%\.workbuddy-ai (any version folder)
for /d %%d in ("%USERPROFILE%\.workbuddy-ai\binaries\python\versions\*") do (
  if exist "%%~d\pythonw.exe" set "PYW=%%~d\pythonw.exe"
)
if defined PYW goto :found

rem 3) pythonw on PATH
for /f "delims=" %%p in ('where pythonw 2^>nul') do set "PYW=%%p"
if defined PYW goto :found

rem 4) Common install locations under LOCALAPPDATA
if exist "%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe" (
  set "PYW=%LOCALAPPDATA%\Programs\Python\Python313\pythonw.exe"
  goto :found
)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe" (
  set "PYW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
  goto :found
)
if exist "%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe" (
  set "PYW=%LOCALAPPDATA%\Programs\Python\Python311\pythonw.exe"
  goto :found
)

echo.
echo [ERROR] Python 3 with pythonw.exe not found.
echo - Install Python 3 from https://www.python.org/downloads/
echo   and make sure pythonw.exe is on PATH, or
echo - set STICKYNOTE_PYTHON to the full path of pythonw.exe
echo Note: python.exe from Microsoft Store is only an alias and cannot run scripts.
echo.
pause
exit /b 1

:found
echo Found Python: %PYW%
start "" "%PYW%" "%SCRIPT%"
if errorlevel 1 (
  echo Failed to start the sticky note.
  pause
)
