@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo.
echo   ============================================================
echo    演练模式 - 只识别, 不点击, 不改时钟
echo   ------------------------------------------------------------
echo    用来先确认识别区域贴不贴合, 倒计时读得对不对.
echo    不会发出任何鼠标点击, 也不会修改系统时钟.
echo   ============================================================
echo.
echo    按任意键 = 开始演练
echo    直接关闭本窗口 = 退出
pause >nul

call "%~dp0run.cmd" snipe-flow --burst --clock-warp
set "RC=%errorlevel%"
echo.
echo.  [exit code %RC%]
pause
endlocal
