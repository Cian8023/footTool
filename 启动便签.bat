@echo off
setlocal
set "SCRIPT=%~dp0sticky_note.py"
set "PYW="

rem 1) 环境变量 STICKYNOTE_PYTHON 覆盖（可指定任意 pythonw/python 路径）
if defined STICKYNOTE_PYTHON (
  if exist "%STICKYNOTE_PYTHON%" set "PYW=%STICKYNOTE_PYTHON%"
)
if defined PYW goto :found

rem 2) 系统 PATH 中的 pythonw / python
for /f "delims=" %%p in ('where pythonw 2^>nul') do set "PYW=%%p"
if defined PYW goto :found
for /f "delims=" %%p in ('where python 2^>nul') do set "PYW=%%p"
if defined PYW goto :found

rem 3) 常见安装位置（与用户目录相关，不含任何机器特定绝对路径）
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
echo [ERROR] Python 3 not found.
echo Install Python 3 from https://www.python.org/downloads/ and make sure
echo "pythonw.exe" is on PATH, or set STICKYNOTE_PYTHON to its full path.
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
