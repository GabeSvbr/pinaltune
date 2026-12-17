@echo off
REM ============================================================
REM  Builds Pinaltune.exe (manager) + PinaltuneTray.exe (tray icon)
REM  and installs them to %LOCALAPPDATA%\Pinaltune
REM
REM  Pinaltune.exe is built in FOLDER mode (--onedir): nothing is unpacked to %TEMP%
REM  on every launch, so it opens much faster than --onefile.
REM
REM  The manager does NOT run as Administrator all the time: the few things that need it
REM  (Update Windows, the 'ls' shortcut) ask for UAC on their own (scripts/elevate.py).
REM
REM  A copy of the Python source is also installed (%LOCALAPPDATA%\Pinaltune\src).
REM  Windows "Smart App Control" blocks unsigned .exe files; when it is ON, the
REM  "pinaltune" command opens that Python copy instead, so you do NOT have to turn
REM  Smart App Control off.
REM
REM  Missing pieces are installed automatically: Python (winget, or python.org as a
REM  fallback) and ffmpeg (needed by the YouTube downloader).
REM
REM  After the build:
REM    - "Boot on startup" is always reset to OFF (turn it on in Setup Options)
REM    - typing  pinaltune  in any NEW terminal opens Pinaltune
REM ============================================================
cd /d "%~dp0"
set "INSTALL_DIR=%LOCALAPPDATA%\Pinaltune"

echo [1/8] Checking Python...
call :ensure_python || goto :error

echo [2/8] Checking ffmpeg (YouTube downloader)...
powershell -NoProfile -ExecutionPolicy Bypass -File "ps1\install-ffmpeg.ps1"
if errorlevel 1 echo [warning] ffmpeg was not installed. The build goes on, but YouTube downloads will be limited.

echo [3/8] Installing build requirements...
%PY% -m pip install --upgrade -r requirements.txt || goto :error

echo [4/8] Building Pinaltune.exe (folder mode) ...
%PY% -m PyInstaller --noconfirm --clean --onedir --console ^
  --name Pinaltune --icon "icons\Eva_Icon_Main.ico" ^
  --paths scripts ^
  --add-data "Sounds;Sounds" --add-data "ps1;ps1" --add-data "icons;icons" ^
  --collect-all yt_dlp --collect-all gallery_dl ^
  --hidden-import tkinter --hidden-import PIL.ImageTk --hidden-import pygame.mixer ^
  main.py || goto :error

echo [5/8] Building PinaltuneTray.exe ...
%PY% -m PyInstaller --noconfirm --onefile --noconsole ^
  --name PinaltuneTray --icon "icons\Eva_Icon_Tray.ico" ^
  --paths scripts ^
  --add-data "Sounds;Sounds" --add-data "icons;icons" ^
  --hidden-import tkinter --hidden-import PIL.ImageTk --hidden-import pygame.mixer ^
  tray.py || goto :error

echo [6/8] Installing to %INSTALL_DIR% ...
taskkill /f /im PinaltuneTray.exe >nul 2>&1
taskkill /f /im Pinaltune.exe >nul 2>&1
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
if exist "%INSTALL_DIR%\_internal" rmdir /s /q "%INSTALL_DIR%\_internal"
robocopy "dist\Pinaltune" "%INSTALL_DIR%" /e /njh /njs /ndl /nfl /np >nul
if errorlevel 8 goto :error
copy /y "dist\PinaltuneTray.exe" "%INSTALL_DIR%\" >nul || goto :error

echo [7/8] Installing the Python copy (used when Smart App Control blocks the .exe) ...
call :copy_source || goto :error

echo [8/8] Final setup ...
call :reset_startup || goto :error
call :install_cli || goto :error
echo.
%PY% scripts\integration.py sac-status

echo.
echo Done! Installed at: %INSTALL_DIR%
echo.
echo Next steps:
echo   1. Open a NEW terminal and type:  pinaltune     (or open "%INSTALL_DIR%\Pinaltune.exe")
echo   2. Setup Options ^> 4  (Create Shortcuts)  -  then pin it from the Start Menu
echo   3. Setup Options ^> 7  (Boot on startup)   -  currently OFF; turn it ON to start the tray with the PC
echo.
pause
exit /b 0

:error
echo.
echo [error] Build failed. See the messages above.
pause
exit /b 1

REM ------------------------------------------------------------
REM  Function: makes sure Python exists; sets PY to the command that runs it.
REM  Not found -> installs it with winget, or from python.org if winget is missing/fails.
REM ------------------------------------------------------------
:ensure_python
call :detect_python
if defined PY goto :python_ready

echo Python was not found - installing it automatically...
where winget >nul 2>&1
if not errorlevel 1 (
  winget install -e --id Python.Python.3.14 --scope user --silent --accept-source-agreements --accept-package-agreements
  call :refresh_path
  call :detect_python
)
if defined PY goto :python_ready

echo winget could not install Python - downloading the installer from python.org...
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing -Uri 'https://www.python.org/ftp/python/3.14.0/python-3.14.0-amd64.exe' -OutFile \"$env:TEMP\python-installer.exe\""
if exist "%TEMP%\python-installer.exe" (
  "%TEMP%\python-installer.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0
  del /q "%TEMP%\python-installer.exe" >nul 2>&1
  call :refresh_path
  call :detect_python
)
if defined PY goto :python_ready

echo [error] Could not install Python automatically. Install it from https://www.python.org/downloads/ and run this file again.
exit /b 1

:python_ready
echo Using Python: %PY%
exit /b 0

REM  Looks for a working Python: the "py" launcher, then python on PATH (ignoring the
REM  Microsoft Store stub), then the usual per-user / system install folders.
:detect_python
set "PY="
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY exit /b 0
for /f "delims=" %%P in ('where python 2^>nul') do (
  if not defined PY echo %%P | find /i "WindowsApps" >nul || (
    "%%P" -c "import sys" >nul 2>&1 && set "PY="%%P""
  )
)
if defined PY exit /b 0
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
  if not defined PY if exist "%%~D\python.exe" set "PY="%%~D\python.exe""
)
exit /b 0

REM  A program installed during this run is not in this window's PATH yet: reload it.
:refresh_path
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine')+';'+[Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%P"
exit /b 0

REM ------------------------------------------------------------
REM  Function: installs a clean copy of the source next to the .exe.
REM ------------------------------------------------------------
:copy_source
if exist "%INSTALL_DIR%\src" rmdir /s /q "%INSTALL_DIR%\src"
robocopy "." "%INSTALL_DIR%\src" main.py tray.py desktop_shortcut.py requirements.txt /njh /njs /ndl /nfl /np >nul
if errorlevel 8 exit /b 1
for %%d in (scripts Sounds ps1 icons) do (
  robocopy "%%d" "%INSTALL_DIR%\src\%%d" /e /xd __pycache__ /njh /njs /ndl /nfl /np >nul
  if errorlevel 8 exit /b 1
)
exit /b 0

REM ------------------------------------------------------------
REM  Function: makes "pinaltune" work in any terminal.
REM  Creates %INSTALL_DIR%\bin\pinaltune.cmd and adds that folder to the user PATH.
REM ------------------------------------------------------------
:install_cli
%PY% scripts\integration.py install-cli
exit /b %errorlevel%

REM ------------------------------------------------------------
REM  Function: "Boot on startup" must be OFF after every build.
REM  Removes a leftover startup entry (e.g. one created by an older version
REM  that pointed to the Python script).
REM ------------------------------------------------------------
:reset_startup
%PY% scripts\integration.py disable-autostart
exit /b %errorlevel%
