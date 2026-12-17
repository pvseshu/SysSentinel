@echo off
rem Starts SysSentinel from source, without a console window.
cd /d "%~dp0"
if not exist venv\Scripts\pythonw.exe (
    python -m venv venv || exit /b 1
    venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt || exit /b 1
)
start "" venv\Scripts\pythonw.exe app.py
