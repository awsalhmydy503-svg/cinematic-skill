@echo off
chcp 65001 >nul
echo === Cinematic Skill Arabic v2.0 - Windows Setup ===
if not exist ".venv" (
    python -m venv .venv
)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
echo.
echo [Optional] For free Arabic neural voiceover, run: pip install edge-tts
echo.
python skills\cinematic-film\scripts\check_setup.py
pause
