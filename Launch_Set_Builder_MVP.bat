@echo off
cd /d "%~dp0"
set "PY_EXE=%LOCALAPPDATA%\Python\bin\python.exe"
if not exist "%PY_EXE%" set "PY_EXE=python"
"%PY_EXE%" set_builder_mvp.py
if errorlevel 1 pause
