@echo off
REM Faz o Sistema de Frotas iniciar sozinho quando o servidor ligar (mesmo sem ninguem logado).
REM Clique com o botao direito > "Executar como administrador".
REM Rode o iniciar_windows.bat ao menos uma vez antes (para instalar as dependencias).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Execute primeiro o iniciar_windows.bat & pause & exit /b 1)
schtasks /create /tn "Sistema de Frotas" /tr "\"%~dp0.venv\Scripts\python.exe\" \"%~dp0app.py\"" /sc onstart /ru SYSTEM /rl HIGHEST /f
if errorlevel 1 (echo Falhou. Execute como administrador. & pause & exit /b 1)
schtasks /run /tn "Sistema de Frotas"
echo.
echo Pronto! O sistema vai iniciar automaticamente sempre que o computador ligar.
pause
