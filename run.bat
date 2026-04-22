@echo off
setlocal

cd /d "%~dp0"

if not exist venv (
    echo Creating virtual environment...
    python -m venv venv
)

call venv\Scripts\activate

echo Installing dependencies from requirements.txt...
python -m pip install -r requirements.txt

echo Starting bot...
python transfer.py

pause
