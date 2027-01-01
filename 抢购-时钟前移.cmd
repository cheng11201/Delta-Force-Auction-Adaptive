@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo.
echo   ============================================================
echo    交易行工具 自动适配版 - 时钟前移抢购
echo   ------------------------------------------------------------
echo    按任意键之后会发生:
echo      1. 发送真实鼠标点击，可能消耗游戏货币
echo      2. 倒计时读到 2.5 秒时, 本机系统时钟快进 2 秒
echo      3. 同一刻开始连点, 目标周期 10 毫秒, 实际取决于抓屏耗时
echo      4. 需要管理员, 稍后会弹 UAC 窗口, 请点"是"
echo    游戏窗口会被自动置前，运行中按 F12 急停
echo   ============================================================
echo.
echo    按任意键 = 立刻开始抢购
echo    直接关闭本窗口 = 什么也不做
pause >nul

call "%~dp0run.cmd" snipe-flow --live --burst --clock-warp --elevate
set "RC=%errorlevel%"
echo.
echo.  [exit code %RC%]
pause
endlocal
