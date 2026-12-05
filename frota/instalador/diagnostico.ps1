# CMSeg Frota - Diagnóstico: gera um relatório na Área de Trabalho para enviar ao suporte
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
$Porta = $Ed.Porta; $NomeTarefa = $Ed.Tarefa

$desk = [Environment]::GetFolderPath('Desktop')
$saida = Join-Path $desk "$($Ed.App) - Diagnostico.txt"
$r = New-Object System.Collections.Generic.List[string]
function Item($nome, $ok, $detalhe) { $r.Add(('[{0}] {1}{2}' -f ($(if ($ok) { 'OK  ' } else { 'FALHA' })), $nome, $(if ($detalhe) { " - $detalhe" } else { '' }))) }
function Secao($t) { $r.Add(''); $r.Add("===== $t =====") }

$r.Add("$($Ed.App) - Diagnóstico"); $r.Add("Data: $(Get-Date -Format 'dd/MM/yyyy HH:mm:ss')")
try { $os = Get-CimInstance Win32_OperatingSystem; $r.Add("Windows: $($os.Caption) $($os.Version)") } catch {}
$r.Add("Pasta do sistema: $Destino")

Secao 'Instalação'
Item 'Arquivos do sistema' (Test-Path "$Destino\app.py") $Destino
$venvPy = "$Destino\.venv\Scripts\python.exe"
Item 'Ambiente Python do sistema' (Test-Path $venvPy) $venvPy
if (Test-Path $venvPy) {
    $v = & $venvPy -c 'import sys, flask, waitress; print(sys.version.split()[0])' 2>&1
    Item 'Python e componentes (Flask/Waitress)' ($LASTEXITCODE -eq 0) ($v -join ' ')
}
$t = Get-ScheduledTask -TaskName $NomeTarefa -ErrorAction SilentlyContinue
if ($t) {
    $i = Get-ScheduledTaskInfo -TaskName $NomeTarefa
    Item 'Início automático (tarefa agendada)' $true "estado: $($t.State); último resultado: $($i.LastTaskResult); última execução: $($i.LastRunTime)"
} else { Item 'Início automático (tarefa agendada)' $false "não existe - reinstale o $($Ed.App)" }

Secao 'Funcionamento'
$proc = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue | Where-Object { $_.CommandLine -like '*app.py*' }
Item 'Processo do sistema rodando' ([bool]$proc) (($proc | ForEach-Object { "PID $($_.ProcessId)" }) -join ', ')
$porta = Get-NetTCPConnection -LocalPort $Porta -State Listen -ErrorAction SilentlyContinue
Item "Porta $Porta aberta" ([bool]$porta) (($porta | ForEach-Object { "$($_.LocalAddress) (PID $($_.OwningProcess))" }) -join ', ')
foreach ($u in "http://127.0.0.1:$Porta/login", "http://localhost:$Porta/login") {
    try { $h = Invoke-WebRequest -Uri $u -UseBasicParsing -TimeoutSec 5; Item "Resposta de $u" ($h.StatusCode -eq 200) "HTTP $($h.StatusCode)" }
    catch { Item "Resposta de $u" $false $_.Exception.Message }
}
$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | ForEach-Object { "$($_.IPAddress) ($($_.InterfaceAlias))" }) -join '; '
$r.Add("IPs deste computador: $ip")
$fw = Get-NetFirewallRule -DisplayName $Ed.App -ErrorAction SilentlyContinue
Item 'Regra de firewall' ([bool]$fw) ''

Secao 'Link dos celulares (Tailscale)'
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (Test-Path $ts) {
    Item 'Tailscale instalado' $true ''
    $r.Add('--- tailscale status ---'); (& $ts status 2>&1) | Select-Object -First 8 | ForEach-Object { $r.Add("$_") }
    $r.Add('--- tailscale funnel status ---'); (& $ts funnel status 2>&1) | ForEach-Object { $r.Add("$_") }
} else { Item 'Tailscale instalado' $false 'link dos celulares não configurado' }

Secao 'Últimas linhas do registro do sistema'
$log = "$Destino\dados\sistema.log"
if (Test-Path $log) { Get-Content $log -Tail 40 | ForEach-Object { $r.Add($_) } } else { $r.Add('(sem registro)') }
Secao 'Últimas linhas do registro da instalação'
$li = Join-Path $env:TEMP 'cmseg_frota_instalacao.log'
if (Test-Path $li) { Get-Content $li -Tail 60 | ForEach-Object { $r.Add($_) } } else { $r.Add('(sem registro - a instalação não chegou a iniciar)') }

$r | Set-Content -Path $saida -Encoding UTF8
Write-Host ''; $r | Select-Object -First 30 | ForEach-Object {
    $cor = if ($_ -like '[FALHA]*') { 'Red' } elseif ($_ -like '[OK*') { 'Green' } else { 'Gray' }; Write-Host $_ -ForegroundColor $cor }
Write-Host ''; Write-Host "Relatório salvo em: $saida" -ForegroundColor Yellow
Start-Process notepad.exe $saida
Read-Host 'Pressione ENTER para fechar'
