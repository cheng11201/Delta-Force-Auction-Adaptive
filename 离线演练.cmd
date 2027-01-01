@echo off
setlocal
cd /d "%~dp0"
call run.cmd snipe-flow --rehearse
set "rc=%errorlevel%"
echo [exit code %rc%]
pause
exit /b %rc%
