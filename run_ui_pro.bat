@echo off
cd /d "%~dp0"
echo Iniciando FaceNVR Local Monitor...
if exist .venv\Scripts\activate.bat (
    call .venv\Scripts\activate.bat
)
python app_ui\main.py
pause
