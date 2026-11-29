@echo off
title 团队工作台 - 服务端
cd /d "%~dp0"

if not exist "config.json" if not exist "飞书配置.json" (
  echo 找不到 config.json，先看 使用说明.md 的「第一次运行」。
  pause
  exit /b 1
)

echo.
echo   本机打开：   http://127.0.0.1:8790/
echo   手机/同事：  http://本机IP:8790/    ^(同一个 Wi-Fi^)
echo.
echo   数据存在 工作台.db（复制它 = 备份），不连飞书。
echo.
echo   本机 IP（找 192.168.x.x 那一行）：
echo   ------------------------------------------------------------
ipconfig | findstr /i "IPv4"
echo   ------------------------------------------------------------
echo.
echo   关掉这个窗口 = 停止服务。
echo.

start "" http://127.0.0.1:8790/
"C:\Users\LYHch\AppData\Local\Programs\Python\Python313\python.exe" -u server.py --port 8790 --host 0.0.0.0
pause