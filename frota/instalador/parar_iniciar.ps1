# CMSeg Frota - Parar ou iniciar o sistema (usado para restaurar um backup)
param([ValidateSet('parar', 'iniciar')][string]$Acao = 'parar')
$adm = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $adm) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Acao $Acao"
    exit
}
. (Join-Path $PSScriptRoot 'edicao.ps1')
$Host.UI.RawUI.WindowTitle = $Ed.App
Write-Host ''
if ($Acao -eq 'parar') {
    Write-Host "=== $($Ed.App) - Parar o sistema ===" -ForegroundColor Yellow
    & (Join-Path $PSScriptRoot 'parar.ps1') -Porta $Ed.Porta -Tarefa $Ed.Tarefa -Pasta $raizEdicao
    Write-Host ''
    Write-Host '  Sistema PARADO. Agora voce pode restaurar o backup com seguranca.' -ForegroundColor Green
    Write-Host '  Depois use "Iniciar o sistema" (ou reinicie o computador).'
} else {
    Write-Host "=== $($Ed.App) - Iniciar o sistema ===" -ForegroundColor Yellow
    try {
        Start-ScheduledTask -TaskName $Ed.Tarefa -ErrorAction Stop
        Start-Sleep -Seconds 4
        Write-Host '  Sistema INICIADO.' -ForegroundColor Green
    } catch {
        Write-Host "  [ERRO] Nao foi possivel iniciar: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host "  Reinicie o computador ou reinstale o $($Ed.App)."
    }
}
Write-Host ''
Read-Host 'Pressione ENTER para fechar'
