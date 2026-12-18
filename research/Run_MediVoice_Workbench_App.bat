@echo off
cd /d "%~dp0"
echo Starting MediVoice Edge Native Offline Desktop App...
start "" ".venv\Scripts\pythonw.exe" medivoice_desktop_app.py
