@echo off
rem Creates dist\PageDesk\PageDesk.exe
cd /d "%~dp0"
.venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --name PageDesk --icon assets\icon.ico --collect-all pypdfium2_raw --collect-all pypdfium2 --exclude-module tkinter main.py
