@echo off
chcp 65001 >nul
title 设开机自启 · 飞书团队工作台
cd /d "%~dp0"

echo.
echo   这会把工作台注册成「登录后自动启动」的计划任务：
echo     - 后台运行，没有黑窗口
echo     - 开机 / 重新登录后自己起来，不用手点
echo     - 端口 8790，局域网可访问
echo.
choice /c YN /n /m "  现在设置吗？(Y/N) "
if errorlevel 2 goto :bye

set PY=C:\Users\LYHch\AppData\Local\Programs\Python\Python313\pythonw.exe
if not exist "%PY%" (
  echo   找不到 pythonw.exe，先把 Python 装好再来。
  pause
  exit /b 1
)

schtasks /create /f /tn "飞书团队工作台" /sc onlogon /rl highest ^
 /tr "\"%PY%\" \"%~dp0server.py\" --port 8790 --host 0.0.0.0" ^
 /d "%DATE%" >nul 2>&1
if errorlevel 1 (
  schtasks /create /f /tn "飞书团队工作台" /sc onlogon ^
   /tr "\"%PY%\" \"%~dp0server.py\" --port 8790 --host 0.0.0.0" >nul
)

schtasks /query /tn "飞书团队工作台" >nul 2>&1
if errorlevel 1 (
  echo   没设置成功。可以手动：Win+R 输入 shell:startup，把「启动工作台.bat」的快捷方式丢进去。
) else (
  echo   设置好了。现在也立刻启动一次……
  schtasks /run /tn "飞书团队工作台" >nul 2>&1
  echo   已启动。打开 http://127.0.0.1:8790/ 看看。
  echo   想取消：双击「取消开机自启.bat」
)
echo.
pause
exit /b 0

:bye
echo   好的，什么都没改。
pause
