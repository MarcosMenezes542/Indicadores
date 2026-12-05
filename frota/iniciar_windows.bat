@echo off
REM Inicia o Sistema de Frotas no Windows
cd /d "%~dp0"
if not exist .venv (
    echo Criando ambiente Python pela primeira vez...
    python -m venv .venv || (echo Instale o Python 3 em https://www.python.org e marque "Add to PATH". & pause & exit /b 1)
    .venv\Scripts\pip install -r requirements.txt
)
.venv\Scripts\python app.py
pause
