@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    call .venv\Scripts\activate.bat
) else (
    echo Using system Python. Create .venv with: python -m venv .venv
)
pip install -r requirements.txt -q
python run.py
