@echo off
REM ============================================================
REM  Builds Pinaltune.exe (manager) + PinaltuneTray.exe (tray icon)
REM  and installs them to %LOCALAPPDATA%\Pinaltune
REM
REM  Pinaltune.exe is built in FOLDER mode (--onedir): nothing is unpacked to %TEMP%
REM  on every launch, so it opens much faster than --onefile. It also asks for
REM  admin straight from the .exe (--uac-admin), so it no longer starts twice.
REM
REM  A copy of the Python source is also installed (%LOCALAPPDATA%\Pinaltune\src).
REM  Windows "Smart App Control" blocks unsigned .exe files; when it is ON, the
REM  "pinaltune" command opens that Python copy instead, so you do NOT have to turn
REM  Smart App Control off.
REM
REM  After the build:
REM    - "Boot on startup" is always reset to OFF (turn it on in Setup Options)
REM    - typing  pinaltune  in any NEW terminal opens Pinaltune
REM ============================================================
cd /d "%~dp0"
set "INSTALL_DIR=%LOCALAPPDATA%\Pinaltune"

echo [1/6] Installing build requirements...
py -m pip install --upgrade -r requirements.txt || goto :error

echo [2/6] Building Pinaltune.exe (folder mode, asks for admin) ...
py -m PyInstaller --noconfirm --clean --onedir --console --uac-admin ^
  --name Pinaltune --icon "icons\Eva_Icon_Main.ico" ^
  --paths scripts ^
  --add-data "Sounds;Sounds" --add-data "ps1;ps1" --add-data "icons;icons" ^
  --collect-all yt_dlp --collect-all gallery_dl ^
  main.py || goto :error

echo [3/6] Building PinaltuneTray.exe ...
py -m PyInstaller --noconfirm --onefile --noconsole ^
  --name PinaltuneTray --icon "icons\Eva_Icon_Tray.ico" ^
  --paths scripts ^
  --add-data "Sounds;Sounds" --add-data "icons;icons" ^
  tray.py || goto :error

echo [4/6] Installing to %INSTALL_DIR% ...
taskkill /f /im PinaltuneTray.exe >nul 2>&1
taskkill /f /im Pinaltune.exe >nul 2>&1
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"
if exist "%INSTALL_DIR%\_internal" rmdir /s /q "%INSTALL_DIR%\_internal"
robocopy "dist\Pinaltune" "%INSTALL_DIR%" /e /njh /njs /ndl /nfl /np >nul
if errorlevel 8 goto :error
copy /y "dist\PinaltuneTray.exe" "%INSTALL_DIR%\" >nul || goto :error

echo [5/6] Installing the Python copy (used when Smart App Control blocks the .exe) ...
call :copy_source || goto :error

echo [6/6] Final setup ...
call :reset_startup || goto :error
call :install_cli || goto :error
echo.
py scripts\integration.py sac-status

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
