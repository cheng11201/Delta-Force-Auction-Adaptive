@echo off
cd /d "%~dp0"
call run.cmd overlay --cards --snapshot
if errorlevel 1 pause
