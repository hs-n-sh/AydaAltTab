@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
rem ================================================================
rem  AydaAltTab - запуск из исходников (без сборки).
rem  При первом запуске ставит PySide6 в папку lib рядом с программой.
rem  Аргументы передаются программе: run.bat --debug, --show, --exit
rem ================================================================
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo ERROR: Python not found. Install Python 3.11+ x64 from python.org
    pause
    exit /b 1
)
set "NEED="
if not exist lib\PySide6 set "NEED=1"
if not exist lib\comtypes set "NEED=1"
if defined NEED (
    echo Installing dependencies into lib\ ...
    %PY% -m pip install --target lib -r requirements.txt || (pause & exit /b 1)
)
set "PYTHONPATH=%~dp0lib"
%PY% AydaAltTab.py %*
