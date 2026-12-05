# Para qualquer execução do CMSeg Frota (serviço, versões antigas ou cópias abertas pelo iniciar_windows.bat)
param([int]$Porta = 5000)
$ErrorActionPreference = 'Continue'
Write-Output 'Parando o sistema, se estiver em execucao...'
foreach ($t in 'CMSeg Frota', 'Sistema de Frotas') { Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue }
$alvos = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.CommandLine -and $_.CommandLine -match 'app\.py' -and $_.CommandLine -match '(?i)frota|cmseg' })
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
