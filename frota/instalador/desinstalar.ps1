# Desinstalador do Sistema de Frotas CMSeg - mantém os dados, a menos que o usuário peça para apagar
$ErrorActionPreference = 'Continue'
$Destino = 'C:\CMSegFrota'
$NomeTarefa = 'CMSeg Frota'
Write-Host ''
Write-Host '=== CMSeg Frota - Desinstalação ===' -ForegroundColor Yellow
$r = Read-Host '  Deseja realmente desinstalar o sistema? [s/N]'
if (-not $r.Trim().ToLower().StartsWith('s')) { exit 0 }

Stop-ScheduledTask -TaskName $NomeTarefa -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $NomeTarefa -Confirm:$false -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*$Destino*app.py*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Host '  [OK] Sistema parado e início automático removido' -ForegroundColor Green

Remove-NetFirewallRule -DisplayName 'CMSeg Frota' -ErrorAction SilentlyContinue
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (Test-Path $ts) { & $ts funnel --https=443 off 2>$null | Out-Null; Write-Host '  [OK] Link dos celulares desligado' -ForegroundColor Green }
$desk = [Environment]::GetFolderPath('CommonDesktopDirectory')
Remove-Item (Join-Path $desk 'CMSeg Frota.url'), (Join-Path $desk 'CMSeg Frota - Links.txt') -ErrorAction SilentlyContinue

$dados = Join-Path $Destino 'dados'
Write-Host ''
Write-Host "  Os DADOS (banco, fotos e backups) estão em $dados" -ForegroundColor White
$r = Read-Host '  Digite APAGAR para excluir os dados permanentemente, ou ENTER para MANTER'
if ($r -ceq 'APAGAR') {
    Remove-Item -Recurse -Force $Destino -ErrorAction SilentlyContinue
    Write-Host '  [OK] Sistema e dados apagados' -ForegroundColor Green
} else {
    Get-ChildItem $Destino -Exclude dados, configuracao.txt -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "  [OK] Sistema removido. Dados mantidos em $dados" -ForegroundColor Green
    Write-Host '       Para reinstalar com os mesmos dados, basta rodar o INSTALAR.bat novamente.' -ForegroundColor Gray
}
Read-Host '  Pressione ENTER para fechar'
