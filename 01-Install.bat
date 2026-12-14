@echo off
setlocal
title Ninja Sage Mission Runner - Setup
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1"
set "setupResult=%errorlevel%"
echo.
if not "%setupResult%"=="0" echo Setup belum selesai. Baca pesan kesalahan di atas.
pause
exit /b %setupResult%
