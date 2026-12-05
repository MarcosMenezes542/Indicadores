# CMSeg Frota - Parar ou iniciar o sistema (usado para restaurar um backup)
param([ValidateSet('parar', 'iniciar')][string]$Acao = 'parar')
$adm = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $adm) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Acao $Acao"
    exit
}
$Host.UI.RawUI.WindowTitle = 'CMSeg Frota'
Write-Host ''
if ($Acao -eq 'parar') {
    Write-Host '=== CMSeg Frota - Parar o sistema ===' -ForegroundColor Yellow
    & (Join-Path $PSScriptRoot 'parar.ps1')
    Write-Host ''
    Write-Host '  Sistema PARADO. Agora voce pode restaurar o backup com seguranca.' -ForegroundColor Green
    Write-Host '  Depois use "Iniciar o sistema" (ou reinicie o computador).'
} else {
    Write-Host '=== CMSeg Frota - Iniciar o sistema ===' -ForegroundColor Yellow
    try {
        Start-ScheduledTask -TaskName 'CMSeg Frota' -ErrorAction Stop
        Start-Sleep -Seconds 4
        Write-Host '  Sistema INICIADO.' -ForegroundColor Green
    } catch {
        Write-Host "  [ERRO] Nao foi possivel iniciar: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host '  Reinicie o computador ou reinstale o CMSeg Frota.'
    }
}
Write-Host ''
Read-Host 'Pressione ENTER para fechar'
