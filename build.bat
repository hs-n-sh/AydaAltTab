@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
rem ================================================================
rem  AydaAltTab - сборка портативной версии
rem  Использование: build.bat [/clean] [/debug] [/zip]
rem    /clean  - удалить build\ и dist\ перед сборкой
rem    /debug  - exe с окном консоли (видны ошибки и лог)
rem    /zip    - дополнительно упаковать dist\AydaAltTab_portable.zip
rem  Результат: dist\AydaAltTab\
rem ================================================================
set "APP=AydaAltTab"
set "CLEAN=0"
set "DEBUG=0"
set "ZIP=0"

:args
if "%~1"=="" goto args_done
if /i "%~1"=="/clean" set "CLEAN=1"
if /i "%~1"=="/debug" set "DEBUG=1"
if /i "%~1"=="/zip" set "ZIP=1"
shift
goto args
:args_done

set "LOG=%~dp0build.log"
echo [%date% %time%] Build started > "%LOG%"

echo [1/6] Searching for Python 3.11+ x64...
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo ERROR: Python not found. Install Python 3.11+ x64 from python.org
    goto fail
)
%PY% -c "import sys,struct;sys.exit(0 if sys.version_info>=(3,11) and struct.calcsize('P')==8 else 1)"
if errorlevel 1 (
    echo ERROR: Python 3.11+ 64-bit is required.
    %PY% --version
    goto fail
)
for /f "delims=" %%v in ('%PY% --version') do echo       %%v

if "%CLEAN%"=="1" (
    echo [2/6] Cleaning build\ and dist\...
    if exist build rmdir /s /q build
    if exist dist rmdir /s /q dist
) else (
    echo [2/6] Cleaning skipped
)

echo [3/6] Preparing virtual environment build\venv...
if not exist build\venv\Scripts\python.exe (
    %PY% -m venv build\venv >>"%LOG%" 2>&1 || goto fail
)
set "VPY=%~dp0build\venv\Scripts\python.exe"
"%VPY%" -m pip install --upgrade pip >>"%LOG%" 2>&1
"%VPY%" -m pip install -r requirements-build.txt >>"%LOG%" 2>&1 || goto fail

echo [4/6] Building with PyInstaller (this takes a minute)...
set "AYDA_DEBUG=%DEBUG%"
"%VPY%" -m PyInstaller --noconfirm --clean --distpath dist --workpath build\work AydaAltTab.spec >>"%LOG%" 2>&1 || goto fail

echo [5/6] Copying Lang, Themes, README, LICENSE, default settings...
set "OUT=%~dp0dist\%APP%"
xcopy /e /i /y /q Lang "%OUT%\Lang" >nul || goto fail
if exist Themes xcopy /e /i /y /q Themes "%OUT%\Themes" >nul
copy /y README.md "%OUT%\" >nul
copy /y LICENSE "%OUT%\" >nul
if not exist "%OUT%\data" mkdir "%OUT%\data"
if not exist "%OUT%\logs" mkdir "%OUT%\logs"
"%VPY%" -c "import sys;sys.path.insert(0,'.');from pathlib import Path;from app.config import Config;Config(Path(sys.argv[1])).save()" "%OUT%\setting.json" >>"%LOG%" 2>&1

if "%ZIP%"=="1" (
    echo [6/6] Creating dist\%APP%_portable.zip...
    powershell -NoProfile -Command "Compress-Archive -Path '%OUT%' -DestinationPath '%~dp0dist\%APP%_portable.zip' -Force" >>"%LOG%" 2>&1 || goto fail
) else (
    echo [6/6] ZIP skipped ^(use /zip^)
)

for /f "delims=" %%s in ('powershell -NoProfile -Command "[math]::Round((Get-ChildItem -Recurse -File '%OUT%' | Measure-Object Length -Sum).Sum / 1MB, 1)"') do set "SIZE=%%s"
echo.
echo DONE: %OUT%\%APP%.exe  (folder size %SIZE% MB)
echo Log: %LOG%
echo [%date% %time%] Build finished >> "%LOG%"
pause
exit /b 0

:fail
echo.
echo BUILD FAILED. Details: %LOG%
echo [%date% %time%] Build FAILED >> "%LOG%"
pause
exit /b 1
