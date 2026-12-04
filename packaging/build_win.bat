@echo off
REM UNIGRID Windows build (Phase 7 step 6-B, 2026-08-19)
REM
REM   packaging\build_win.bat
REM
REM Makes: packaging\dist\UNIGRID\   -> then unigrid.iss makes setup.exe
REM
REM Needs
REM   1) Python 3.12 venv (set PY below to its python.exe)
REM   2) the pinned packages from requirements.txt, plus pyinstaller:
REM         "%PY%" -m pip install -r requirements.txt pyinstaller
REM      PySide6 MUST be 6.9.1 - 6.11.1 fails to import at all on Windows
REM      (Qt6Core.dll wants an ICU symbol the wheel does not ship).
REM   3) engine\unigrid_app_win\unigrid_app_win.ctf   (Windows engine, 21st build)
REM   4) MATLAB Runtime R2024b to actually run a calculation
REM
REM NOTE: this file must stay ASCII-only with CRLF line endings.
REM       cmd.exe misreads UTF-8 Korean and chokes on LF-only blocks.
setlocal
cd /d "%~dp0.."

REM Which python: the repo-local .venv first (what README tells people to
REM make), then the old shared venv. 2026-09-11: a clean clone made .venv
REM as README says and this file only looked in %USERPROFILE%\venvs.
set "PY=%CD%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%USERPROFILE%\venvs\unigrid-acdc\Scripts\python.exe"
if not exist "%PY%" (
    echo [UNIGRID] Python not found. Looked in:
    echo           %CD%\.venv\Scripts\python.exe
    echo           %USERPROFILE%\venvs\unigrid-acdc\Scripts\python.exe
    echo           Make one: python -m venv .venv
    exit /b 1
)
echo [UNIGRID] python: %PY%

REM Check the inputs first. Building without them gives an app that
REM starts but cannot calculate, and you find out on a customer's PC.
if not exist "src\app.py" echo [UNIGRID] missing: src\app.py & exit /b 1
if not exist "src\app_worker.py" echo [UNIGRID] missing: src\app_worker.py & exit /b 1
if not exist "engine\unigrid_app_win\unigrid_app_win.ctf" echo [UNIGRID] missing: engine\unigrid_app_win\unigrid_app_win.ctf & exit /b 1
if not exist "EULA.txt" echo [UNIGRID] missing: EULA.txt & exit /b 1

REM The app imports pandas/openpyxl to read cases. If they are not in the
REM venv they are not frozen in either, and the app opens but cannot read
REM any grid file. Check here instead of finding out on a demo machine.
"%PY%" -c "import numpy, pandas, openpyxl, PySide6, PyInstaller, dss" 2>nul
if errorlevel 1 (
    echo [UNIGRID] missing packages in %PY%
    echo           run: "%PY%" -m pip install -r requirements.txt pyinstaller
    exit /b 1
)

echo [UNIGRID] freezing... (2-5 min)
"%PY%" -m PyInstaller packaging\unigrid.spec --noconfirm --distpath packaging\dist --workpath packaging\build
if errorlevel 1 exit /b 1

echo.
echo [UNIGRID] checking what went in
set OK=1
if exist "packaging\dist\UNIGRID\_internal\src\app_worker.py" (echo    [O] src\app_worker.py) else (echo    [X] src\app_worker.py MISSING & set OK=0)
if exist "packaging\dist\UNIGRID\_internal\engine\unigrid_app_win\unigrid_app_win.ctf" (echo    [O] engine\unigrid_app_win\unigrid_app_win.ctf) else (echo    [X] engine\unigrid_app_win\unigrid_app_win.ctf MISSING & set OK=0)
if exist "packaging\dist\UNIGRID\_internal\EULA.txt" (echo    [O] EULA.txt) else (echo    [X] EULA.txt MISSING & set OK=0)
REM OpenDSS engine (.dss import, 2026-12-03). No PyInstaller hook for it, so a missing
REM file is silent - the app starts but every .dss fails. Look for the files by name.
dir /s /b "packaging\dist\UNIGRID\_internal\_dss_capi*.pyd" >nul 2>&1 && (echo    [O] _dss_capi.pyd OpenDSS engine) || (echo    [X] _dss_capi.pyd MISSING & set OK=0)
dir /s /b "packaging\dist\UNIGRID\_internal\*dss_capi.dll" >nul 2>&1 && (echo    [O] dss_capi.dll OpenDSS engine) || (echo    [X] dss_capi.dll MISSING & set OK=0)
dir /s /b "packaging\dist\UNIGRID\_internal\_cffi_backend*.pyd" >nul 2>&1 && (echo    [O] _cffi_backend.pyd) || (echo    [X] _cffi_backend.pyd MISSING & set OK=0)
if "%OK%"=="0" (
    echo [UNIGRID] something is missing - do NOT ship this
    exit /b 1
)

echo.
echo [UNIGRID] done: packaging\dist\UNIGRID\UNIGRID.exe
echo    try it:  packaging\dist\UNIGRID\UNIGRID.exe
echo.
echo    for setup.exe, install Inno Setup then:
echo       ISCC.exe packaging\unigrid.iss
