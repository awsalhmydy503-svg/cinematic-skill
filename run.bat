@echo off
chcp 65001 >nul
echo === Cinema Skill Arabic Factory v2.2.2 ===
if not exist ".venv" (
    python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip show fastapi >nul 2>&1 || pip install fastapi uvicorn pydantic
start "" http://127.0.0.1:8787
python -m uvicorn factory.app:app --host 127.0.0.1 --port 8787
pause
