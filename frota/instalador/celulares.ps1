# CMSeg Frota - Configurar o acesso pelos celulares (link HTTPS via Tailscale Funnel)
# Pede permissão de administrador, se necessário
$adm = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $adm) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}
. (Join-Path $PSScriptRoot 'edicao.ps1')
$Host.UI.RawUI.WindowTitle = $Ed.App
$ErrorActionPreference = 'Continue'
$Destino = Split-Path -Parent $PSScriptRoot
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Porta = $Ed.Porta
Clear-Host
Write-Host '==============================================================' -ForegroundColor DarkYellow
Write-Host "   $($Ed.App) - Acesso pelos celulares (4G / outras redes)" -ForegroundColor White
Write-Host '==============================================================' -ForegroundColor DarkYellow
Write-Host '  Cria um endereço HTTPS seguro para supervisores e vigilantes.' -ForegroundColor Gray
Write-Host '  Os dados continuam somente neste computador (criptografia ponta a ponta).' -ForegroundColor Gray
Write-Host ''
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (-not (Test-Path $ts)) {
    Write-Host '  Instalando o Tailscale...' -ForegroundColor Yellow
    if (Get-Command winget.exe -ErrorAction SilentlyContinue) {
        winget install -e --id Tailscale.Tailscale --silent --accept-package-agreements --accept-source-agreements | Out-Host
    }
    if (-not (Test-Path $ts)) {
        $msi = Join-Path $env:TEMP 'tailscale.msi'
        try {
            Invoke-WebRequest -Uri 'https://pkgs.tailscale.com/stable/tailscale-setup-latest-amd64.msi' -OutFile $msi -UseBasicParsing -ErrorAction Stop
            Start-Process msiexec.exe -ArgumentList "/i `"$msi`" /qn" -Wait
        } catch { Write-Host "  Falha no download: $($_.Exception.Message)" -ForegroundColor Red }
    }
    Start-Sleep -Seconds 5
}
if (-not (Test-Path $ts)) {
    Write-Host '  [ERRO] Não foi possível instalar o Tailscale. Verifique a internet e tente novamente.' -ForegroundColor Red
    Read-Host '  Pressione ENTER para fechar'; exit 1
}
Write-Host '  [OK] Tailscale instalado' -ForegroundColor Green
Write-Host ''
Write-Host '  PASSO 1 - Entrar na conta do Tailscale (use uma conta da empresa: Google ou Microsoft).' -ForegroundColor Cyan
Write-Host '  Se aparecer um endereço https://login.tailscale.com/... abaixo: selecione com o mouse,' -ForegroundColor Cyan
Write-Host '  copie (Ctrl+C), abra no navegador e faça o login. Depois volte para esta janela.' -ForegroundColor Cyan
Write-Host ''
& $ts up --unattended | Out-Host
Write-Host ''
Write-Host '  PASSO 2 - Ativando o endereço público HTTPS.' -ForegroundColor Cyan
Write-Host '  Se aparecer um link para HABILITAR o Funnel/HTTPS, abra-o, clique em habilitar e volte.' -ForegroundColor Cyan
Write-Host ''
if ($Ed.Funnel -eq 443) { & $ts funnel --bg $Porta | Out-Host } else { & $ts funnel --bg "--https=$($Ed.Funnel)" $Porta | Out-Host }
$link = & (Join-Path $PSScriptRoot 'links.ps1') -Destino $Destino
Write-Host ''
if ($link) {
    Set-Clipboard -Value $link -ErrorAction SilentlyContinue
    Write-Host '==============================================================' -ForegroundColor DarkYellow
    Write-Host "  LINK DOS CELULARES:  $link" -ForegroundColor Green
    Write-Host '  (já copiado - é só colar no WhatsApp/e-mail para a equipe)' -ForegroundColor Gray
    Write-Host '==============================================================' -ForegroundColor DarkYellow
} else {
    Write-Host '  Não consegui confirmar o link. Rode esta opção novamente ou use "Diagnóstico".' -ForegroundColor DarkYellow
}
Start-Process notepad.exe (Join-Path $Destino 'LINKS-DE-ACESSO.txt')
Read-Host '  Pressione ENTER para fechar'
