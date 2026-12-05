# CMSeg Frota - Redefinir a senha do administrador para admin123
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
Write-Host ''
Write-Host "=== $($Ed.App) - Redefinir senha do administrador ===" -ForegroundColor Yellow
$py = Join-Path $Destino '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) {
    Write-Host '  [ERRO] Sistema não instalado corretamente. Reinstale o sistema.' -ForegroundColor Red
    Read-Host '  Pressione ENTER para fechar'; exit 1
}
$r = Read-Host '  A senha do usuário admin voltará a ser admin123. Continuar? [s/N]'
if (-not $r.Trim().ToLower().StartsWith('s')) { exit 0 }
& $py (Join-Path $PSScriptRoot 'resetar_admin.py')
# Reinicia o sistema para liberar bloqueios por tentativas erradas
& (Join-Path $PSScriptRoot 'parar.ps1') | Out-Null
Start-ScheduledTask -TaskName $Ed.Tarefa -ErrorAction SilentlyContinue
Start-Sleep -Seconds 6
Write-Host ''
Write-Host '  Pronto! Entre com usuário: admin   senha: admin123' -ForegroundColor Green
Write-Host '  O sistema vai pedir para você criar uma senha nova.' -ForegroundColor Green
Read-Host '  Pressione ENTER para fechar'
