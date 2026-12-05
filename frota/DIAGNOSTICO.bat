@echo off
REM CMSeg Frota - DIAGNOSTICO (clique duas vezes)
cd /d "%~dp0"
if not exist "%~dp0instalador\diagnostico.ps1" (
    echo.
    echo ERRO: arquivo instalador\diagnostico.ps1 nao encontrado.
    echo Extraia o ZIP inteiro antes ^(botao direito no ZIP - Extrair tudo^) e rode o DIAGNOSTICO.bat
    echo de dentro da pasta frota extraida, nao de dentro do ZIP.
    echo.
    pause
    exit /b 1
)
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Solicitando permissao de administrador...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalador\diagnostico.ps1"
if %errorlevel% neq 0 (
    echo.
    echo Ocorreu um erro. Tire uma foto desta tela e envie ao suporte.
    pause
)
