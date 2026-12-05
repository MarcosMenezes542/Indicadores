# Executado pelo desinstalador: remove o serviço e a configuração (os dados são tratados pelo desinstalador)
$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot 'edicao.ps1')
& (Join-Path $PSScriptRoot 'parar.ps1') -Porta $Ed.Porta -Tarefa $Ed.Tarefa -Pasta $raizEdicao | Out-Null
$tarefas = if ($Ed.Clientes) { @($Ed.Tarefa) } else { @('CMSeg Frota', 'Sistema de Frotas') }
foreach ($t in $tarefas) { Unregister-ScheduledTask -TaskName $t -Confirm:$false -ErrorAction SilentlyContinue }
Remove-NetFirewallRule -DisplayName $Ed.App -ErrorAction SilentlyContinue
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (Test-Path $ts) { & $ts funnel "--https=$($Ed.Funnel)" off 2>$null | Out-Null }
Write-Output 'Servico removido.'
exit 0
