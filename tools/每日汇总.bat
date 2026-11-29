@echo off
chcp 65001 >nul
cd /d "%~dp0"
"C:\Users\LYHch\AppData\Local\Programs\Python\Python313\pythonw.exe" "%~dp0digest.py" %*
