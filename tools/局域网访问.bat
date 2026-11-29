@echo off
chcp 65001 >nul
title 飞书团队工作台 · 局域网(手机可访问)
cd /d "%~dp0"

if not exist "飞书配置.json" (
  echo 找不到 飞书配置.json —— 先双击 一键建表.ps1
  pause
  exit /b 1
)

echo.
echo   本机地址（找 192.168.x.x 那一行）：
echo   ------------------------------------------------------------
ipconfig | findstr /i "IPv4"
echo   ------------------------------------------------------------
echo.
echo   手机连同一个 Wi-Fi，浏览器里打开：http://这台电脑的IP:8790/
echo   例：http://192.168.1.8:8790/     （打开就是登录页，用自己的账号登）
echo.
echo   注意：现在有账号密码，同网段的人只能看到登录页。
echo   但局域网是 http，密码在网内是明文传输 —— 只在自己的 Wi-Fi 里用。
echo.

start "" http://127.0.0.1:8790/
"C:\Users\LYHch\AppData\Local\Programs\Python\Python313\python.exe" -u server.py --port 8790 --host 0.0.0.0

pause
