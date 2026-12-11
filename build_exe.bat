@echo off
REM ============================================================
REM  Builds Pinaltune.exe (manager) + PinaltuneTray.exe (tray icon)
REM  and installs them to %LOCALAPPDATA%\Pinaltune
REM
REM  Pinaltune.exe is built in FOLDER mode (--onedir): nothing is unpacked to %TEMP%
REM  on every launch, so it opens much faster than --onefile. It also asks for
REM  admin straight from the .exe (--uac-admin), so it no longer starts twice.
REM
REM  After the build:
REM    - "Boot on startup" is always reset to OFF (turn it on in Setup Options)
REM    - typing  pinaltune  in any NEW terminal opens Pinaltune
REM ============================================================
cd /d "%~dp0"
set "INSTALL_DIR=%LOCALAPPDATA%\Pinaltune"

echo [1/5] Installing build requirements...
py -m pip install --upgrade -r requirements.txt || goto :error

echo [2/5] Building Pinaltune.exe (folder mode, asks for admin) ...
py -m PyInstaller --noconfirm --clean --onedir --console --uac-admin ^
  --name Pinaltune --icon "Sounds\icon.ico" ^
  --paths scripts ^
  --add-data "Sounds;Sounds" --add-data "ps1;ps1" ^
  --collect-all yt_dlp --collect-all gallery_dl ^
  main.py || goto :error

echo [3/5] Building PinaltuneTray.exe ...
py -m PyInstaller --noconfirm --onefile --noconsole ^
  --name PinaltuneTray --icon "Sounds\icon.ico" ^
  --paths scripts ^
  --add-data "Sounds;Sounds" ^
  tray.py || goto :error

echo [4/5] Installing to %INSTALL_DIR% ...
taskkill /f /im PinaltuneTray.exe >nul 2>&1
taskkill /f /im Pinaltune.exe >nul 2>&1
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
if exist "%INSTALL_DIR%\_internal" rmdir /s /q "%INSTALL_DIR%\_internal"
robocopy "dist\Pinaltune" "%INSTALL_DIR%" /e /njh /njs /ndl /nfl /np >nul
if errorlevel 8 goto :error
copy /y "dist\PinaltuneTray.exe" "%INSTALL_DIR%\" >nul || goto :error

echo [5/5] Final setup ...
call :reset_startup || goto :error
call :install_cli || goto :error

echo.
echo Done! Installed at: %INSTALL_DIR%
echo.
echo Next steps:
echo   1. Open a NEW terminal and type:  pinaltune     (or open "%INSTALL_DIR%\Pinaltune.exe")
echo   2. Setup Options ^> 4  (Create Shortcuts)  -  then pin it from the Start Menu
echo   3. Setup Options ^> 6  (Boot on startup)   -  currently OFF; turn it ON to start the tray with the PC
echo.
pause
exit /b 0

:error
echo.
echo [error] Build failed. See the messages above.
pause
exit /b 1

REM ------------------------------------------------------------
REM  Function: makes "pinaltune" work in any terminal.
REM  Creates %INSTALL_DIR%\bin\pinaltune.cmd and adds that folder to the user PATH.
REM ------------------------------------------------------------
:install_cli
py scripts\integration.py install-cli
exit /b %errorlevel%

REM ------------------------------------------------------------
REM  Function: "Boot on startup" must be OFF after every build.
REM  Removes a leftover startup entry (e.g. one created by an older version
REM  that pointed to the Python script).
REM ------------------------------------------------------------
:reset_startup
py scripts\integration.py disable-autostart
exit /b %errorlevel%
