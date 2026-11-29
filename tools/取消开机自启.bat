@echo off
chcp 65001 >nul
title 取消开机自启 · 飞书团队工作台
cd /d "%~dp0"

schtasks /delete /f /tn "飞书团队工作台" >nul 2>&1
if errorlevel 1 (
  echo   本来就没设置开机自启。
) else (
  echo   已取消。以后要用手点「启动工作台.bat」。
)
echo.
pause
