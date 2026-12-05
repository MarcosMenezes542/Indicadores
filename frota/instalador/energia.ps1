# CMSeg Frota - Manter o sistema ativo com a tampa do notebook fechada
# - Fechar a tampa: "Nada a fazer" (na tomada e na bateria)
# - Sem suspensão/hibernação por tempo parado (na tomada e na bateria)
# - A tela apaga sozinha e pede senha ao voltar (fica bloqueada)
# - Bateria crítica: mantém a ação padrão do Windows (hiberna/desliga com segurança, sem corromper os dados)
param([switch]$Silencioso)
$adm = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $adm) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    exit
}
$ErrorActionPreference = 'Continue'
if (-not $Silencioso) {
    . (Join-Path $PSScriptRoot 'edicao.ps1')
    $Host.UI.RawUI.WindowTitle = $Ed.App
    Write-Host ''
    Write-Host "=== $($Ed.App) - Manter ativo com a tampa fechada ===" -ForegroundColor Yellow
}

# Aplica em todos os planos de energia (caso o plano seja trocado depois)
$planos = @(powercfg /list | Select-String -Pattern '([0-9a-fA-F-]{36})' | ForEach-Object { $_.Matches[0].Groups[1].Value })
if (-not $planos) { $planos = @('SCHEME_CURRENT') }
foreach ($p in $planos) {
    foreach ($modo in '/setacvalueindex', '/setdcvalueindex') {
        powercfg $modo $p SUB_BUTTONS LIDACTION 0      2>$null | Out-Null   # fechar a tampa: nada a fazer
        powercfg $modo $p SUB_SLEEP STANDBYIDLE 0      2>$null | Out-Null   # nunca suspender por tempo parado
        powercfg $modo $p SUB_SLEEP HIBERNATEIDLE 0    2>$null | Out-Null   # nunca hibernar por tempo parado
        powercfg $modo $p SUB_NONE CONSOLELOCK 1       2>$null | Out-Null   # pedir senha quando a tela voltar
    }
    powercfg /setacvalueindex $p SUB_VIDEO VIDEOIDLE 600 2>$null | Out-Null  # tela apaga em 10 min (tomada)
    powercfg /setdcvalueindex $p SUB_VIDEO VIDEOIDLE 300 2>$null | Out-Null  # tela apaga em 5 min (bateria)
}
powercfg /setactive SCHEME_CURRENT 2>$null | Out-Null

# Placa de rede: não deixar o Windows desligá-la para economizar energia
Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object Status -eq 'Up' | ForEach-Object {
    try { Disable-NetAdapterPowerManagement -Name $_.Name -NoRestart -ErrorAction Stop | Out-Null } catch {}
}

if (-not $Silencioso) {
    Write-Host ''
    Write-Host '  Pronto! Agora voce pode fechar a tampa do notebook:' -ForegroundColor Green
    Write-Host '   - o sistema continua acessivel pelos celulares (na tomada ou na bateria);'
    Write-Host '   - a tela apaga sozinha e pede a senha do Windows ao voltar;'
    Write-Host '   - para bloquear na hora, aperte Windows + L antes de fechar a tampa.'
    Write-Host ''
    Write-Host '  Com a bateria quase no fim, o Windows hiberna/desliga com seguranca para nao corromper os dados.' -ForegroundColor Yellow
    Write-Host '  Ao ligar o notebook novamente, o sistema volta sozinho.'
    Write-Host ''
    Read-Host 'Pressione ENTER para fechar'
}
