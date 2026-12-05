@echo off
REM CMSeg Frota - RESETAR-SENHA (clique duas vezes)
cd /d "%~dp0"
if not exist "%~dp0instalador\resetar_senha.ps1" (
    echo.
    echo ERRO: arquivo instalador\resetar_senha.ps1 nao encontrado.
    echo Extraia o ZIP inteiro antes ^(botao direito no ZIP - Extrair tudo^) e rode o RESETAR-SENHA.bat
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
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalador\resetar_senha.ps1"
if %errorlevel% neq 0 (
    echo.
    echo Ocorreu um erro. Tire uma foto desta tela e envie ao suporte.
    pause
)
