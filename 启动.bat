@echo off
REM 双击启动 GUI (无控制台黑窗)
cd /d "%~dp0"
start "" pythonw app.py
