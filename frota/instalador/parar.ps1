# Para qualquer execução do sistema desta edição (serviço, versões antigas ou cópias abertas pelo iniciar_windows.bat)
# CMSeg (padrão): porta 5000, pasta C:\CMSegFrota. Edição para clientes: -Porta 5001 -Tarefa 'Sistema de Frota'.
# Uma edição nunca encerra a outra: as duas podem estar instaladas no mesmo computador.
param([int]$Porta = 5000, [string]$Tarefa = 'CMSeg Frota', [string]$Pasta = '')
$ErrorActionPreference = 'Continue'
Write-Output 'Parando o sistema, se estiver em execucao...'
$clientes = ($Tarefa -eq 'Sistema de Frota')
$tarefas = if ($clientes) { @('Sistema de Frota') } else { @('CMSeg Frota', 'Sistema de Frotas') }
foreach ($t in $tarefas) { Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue }
$alvos = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $cl = $_.CommandLine
    if (-not $cl -or $cl -notmatch 'app\.py') { return $false }
    if ($clientes) { return ($cl -match '(?i)SistemaFrota') -or ($Pasta -and $cl -match [regex]::Escape($Pasta)) }
    return ($cl -match '(?i)frota|cmseg') -and ($cl -notmatch '(?i)SistemaFrota') })
# Quem estiver ocupando a porta do sistema (ex.: Python iniciado por um ambiente virtual)
foreach ($c in @(Get-NetTCPConnection -LocalPort $Porta -State Listen -ErrorAction SilentlyContinue)) {
    $p = Get-CimInstance Win32_Process -Filter "ProcessId = $($c.OwningProcess)" -ErrorAction SilentlyContinue
    if ($p -and $p.Name -match '^pythonw?\.exe$') { $alvos += $p }
}
foreach ($p in $alvos) {
    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    Write-Output "  Encerrado processo $($p.ProcessId) ($($p.Name))"
}
Start-Sleep -Seconds 2
exit 0
