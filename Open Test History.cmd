@echo off
setlocal
python.exe -B "%~dp0manage.py" %*
if errorlevel 1 pause
