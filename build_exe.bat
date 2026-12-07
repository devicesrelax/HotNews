@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Đang đóng gói ứng dụng HotNews.exe...
python -m PyInstaller --noconfirm --clean --onefile --windowed --distpath "." --name "HotNews" --icon "data\hotnews.ico" --add-data "app\static;app\static" --exclude-module numpy --exclude-module av --exclude-module grpcio --exclude-module google --exclude-module pytest --exclude-module Pygments --exclude-module sounddevice --exclude-module mutagen --exclude-module PySide6.QtQml --exclude-module PySide6.QtQuick --exclude-module PySide6.QtOpenGL main.py
echo.
echo Hoàn tất! File thực thi đã được tạo tại: %~dp0HotNews.exe
pause
