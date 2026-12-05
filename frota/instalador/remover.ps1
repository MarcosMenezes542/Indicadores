# Executado pelo desinstalador: remove o serviço e a configuração (os dados são tratados pelo desinstalador)
$ErrorActionPreference = 'Continue'
& (Join-Path $PSScriptRoot 'parar.ps1') | Out-Null
foreach ($t in 'CMSeg Frota', 'Sistema de Frotas') { Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue }
Remove-NetFirewallRule -DisplayName 'CMSeg Frota' -ErrorAction SilentlyContinue
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (Test-Path $ts) { & $ts funnel --https=443 off 2>$null | Out-Null }
Write-Output 'Servico removido.'
exit 0
