# Configuração do CMSeg Frota, executada pelo instalador (CMSeg-Frota-Setup.exe).
# Mensagens sem acentos de propósito: aparecem na janela do instalador.
param([string]$Destino = (Split-Path -Parent $PSScriptRoot))
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
. (Join-Path $PSScriptRoot 'edicao.ps1')
$Porta = $Ed.Porta
$NomeTarefa = $Ed.Tarefa
$LogInst = Join-Path $env:TEMP $(if ($Ed.Clientes) { 'sistema_frota_instalacao.log' } else { 'cmseg_frota_instalacao.log' })
Start-Transcript -Path $LogInst -Force | Out-Null

function Falha($t) {
    Write-Output "ERRO: $t"
    Write-Output "Registro: $LogInst"
    Stop-Transcript | Out-Null
    exit 1
}

function Achar-Python {
    $candidatos = @()
    foreach ($base in @("$env:ProgramFiles", "${env:ProgramFiles(x86)}", "$env:LOCALAPPDATA\Programs\Python")) {
        if ($base -and (Test-Path $base)) {
            $candidatos += Get-ChildItem -Path $base -Filter 'Python3*' -Directory -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName 'python.exe' }
            $candidatos += Get-ChildItem -Path (Join-Path $base 'Python') -Filter 'Python3*' -Directory -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName 'python.exe' }
        }
    }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) { try { $candidatos += (& $py.Source -3 -c 'import sys; print(sys.executable)' 2>$null) } catch {} }
    foreach ($c in $candidatos) {
        if ($c -and (Test-Path $c) -and ($c -notlike '*WindowsApps*')) {
            try {
                $v = & $c -c 'import sys; print(sys.version_info[0]*100+sys.version_info[1])' 2>$null
                if ($v -and ([int]$v -ge 310)) { return $c }
            } catch {}
        }
    }
    return $null
}

Write-Output "Pasta do sistema: $Destino"
$dados = Join-Path $Destino 'dados'
New-Item -ItemType Directory -Force -Path $dados | Out-Null

# Arquivos da versão antiga (instalador por .bat), substituídos por este programa
foreach ($f in 'INSTALAR.bat', 'DESINSTALAR.bat', 'DIAGNOSTICO.bat', 'RESETAR-SENHA.bat', 'iniciar_windows.bat',
               'iniciar_linux.sh', 'README.md', 'ACESSO_REMOTO.md', '.gitignore', 'instalador\instalar.ps1',
               'instalador\desinstalar.ps1', 'instalar_inicio_automatico_windows.bat') {
    Remove-Item (Join-Path $Destino $f) -Force -ErrorAction SilentlyContinue
}
if (-not $Ed.Clientes) {  # restos de versoes antigas do CMSeg Frota (a edicao para clientes nao mexe neles)
    $pub = [Environment]::GetFolderPath('CommonDesktopDirectory')
    Remove-Item (Join-Path $pub 'CMSeg Frota.url'), (Join-Path $pub 'CMSeg Frota - Links.txt') -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName 'Sistema de Frotas' -Confirm:$false -ErrorAction SilentlyContinue
}

# ---------------------------------------------------------------- Python
Write-Output 'Verificando o Python...'
$python = Achar-Python
if (-not $python) {
    Write-Output 'Python nao encontrado. Instalando o Python 3.12 (alguns minutos, precisa de internet)...'
    if (Get-Command winget.exe -ErrorAction SilentlyContinue) {
        winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements 2>&1 | Out-Null
    }
    $python = Achar-Python
    if (-not $python) {
        $exe = Join-Path $env:TEMP 'python-3.12.8-amd64.exe'
        try {
            Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' -OutFile $exe -UseBasicParsing -ErrorAction Stop
        } catch { Falha 'Nao foi possivel baixar o Python. Verifique a internet e instale novamente.' }
        $p = Start-Process -FilePath $exe -ArgumentList '/quiet InstallAllUsers=1 PrependPath=1 Include_launcher=1 Include_test=0' -Wait -PassThru
        $python = Achar-Python
    }
    if (-not $python) { Falha 'Nao foi possivel instalar o Python. Instale-o em python.org e rode o instalador de novo.' }
}
Write-Output "Python: $python"

# ---------------------------------------------------------------- Componentes
$venvPy = Join-Path $Destino '.venv\Scripts\python.exe'
if (Test-Path $venvPy) {
    & $venvPy -c 'import sys' 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Output 'Ambiente anterior invalido, recriando...'; Remove-Item (Join-Path $Destino '.venv') -Recurse -Force -ErrorAction SilentlyContinue }
}
if (-not (Test-Path $venvPy)) {
    Write-Output 'Preparando o ambiente do sistema...'
    & $python -m venv (Join-Path $Destino '.venv') 2>&1 | Out-Null
    if (-not (Test-Path $venvPy)) { Falha 'Nao foi possivel criar o ambiente Python.' }
}
Write-Output 'Instalando componentes...'
$wheels = Join-Path $Destino 'wheels'
& $venvPy -m pip install --disable-pip-version-check -q --no-index --find-links $wheels -r (Join-Path $Destino 'requirements.txt') 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Output 'Baixando componentes da internet...'
    & $venvPy -m pip install --disable-pip-version-check -q --find-links $wheels -r (Join-Path $Destino 'requirements.txt') 2>&1 | ForEach-Object { "  $_" }
    if ($LASTEXITCODE -ne 0) { Falha 'Falha ao instalar os componentes do sistema.' }
}
Write-Output 'Componentes OK'

# ---------------------------------------------------------------- Dados
Write-Output 'Verificando os dados ja registrados (nada sera apagado)...'
& $venvPy (Join-Path $Destino 'instalador\migrar_dados.py') 2>&1 | ForEach-Object { "  $_" }
if ($LASTEXITCODE -ne 0) { Falha 'Problema ao verificar os dados. Nenhum dado foi apagado.' }

# ---------------------------------------------------------------- Backup em outro disco
$cfg = Join-Path $Destino 'configuracao.txt'
$cfgTexto = if (Test-Path $cfg) { Get-Content $cfg -Raw -Encoding UTF8 } else { '' }
if ($cfgTexto -notmatch '(?m)^\s*FROTA_BACKUP\s*=\s*\S') {
    $sistema = $env:SystemDrive.TrimEnd(':')
    $outro = Get-Volume -ErrorAction SilentlyContinue |
        Where-Object { $_.DriveLetter -and $_.DriveType -eq 'Fixed' -and "$($_.DriveLetter)" -ne $sistema -and $_.SizeRemaining -gt 2GB } |
        Sort-Object SizeRemaining -Descending | Select-Object -First 1
    if ($outro) {
        $pastaBkp = "$($outro.DriveLetter):\Backups\$($Ed.PastaBkp)"
        New-Item -ItemType Directory -Force -Path $pastaBkp | Out-Null
        Add-Content -Path $cfg -Value "`r`nFROTA_BACKUP=$pastaBkp" -Encoding UTF8
        Write-Output "Backups automaticos configurados no outro disco: $pastaBkp"
    } else {
        Write-Output 'Backups automaticos em dados\backups (computador com um unico disco).'
    }
}

# ---------------------------------------------------------------- Servidor
if (-not (Get-NetFirewallRule -DisplayName $Ed.App -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName $Ed.App -Direction Inbound -Protocol TCP -LocalPort $Porta -Action Allow -Profile Private,Domain | Out-Null
}
# Energia: nunca suspender (nem com a tampa fechada), na tomada e na bateria
& (Join-Path $PSScriptRoot 'energia.ps1') -Silencioso

$log = Join-Path $dados 'sistema.log'
if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) { Move-Item $log "$log.old" -Force }
$acao = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $Destino `
    -Argument "/c `"`"$venvPy`" `"$Destino\app.py`" >> `"$log`" 2>&1`""
$gatilho = New-ScheduledTaskTrigger -AtStartup
$usuario = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
try {
    Register-ScheduledTask -TaskName $NomeTarefa -Description "Servidor do sistema $($Ed.App)" -Action $acao -Trigger $gatilho `
        -Principal $usuario -Settings $config -Force -ErrorAction Stop | Out-Null
    Start-ScheduledTask -TaskName $NomeTarefa -ErrorAction Stop
} catch { Falha "Nao foi possivel configurar o inicio automatico: $($_.Exception.Message)" }
Write-Output 'Inicio automatico configurado. Iniciando o sistema...'

$noAr = $false
for ($i = 0; $i -lt 45; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Porta/login" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -eq 200) { $noAr = $true; break }
    } catch {}
    Start-Sleep -Seconds 2
}
if (-not $noAr) { Falha "O sistema nao respondeu. Veja $log" }
Write-Output "Sistema no ar: http://localhost:$Porta"

# ---------------------------------------------------------------- Endereços
& (Join-Path $PSScriptRoot 'links.ps1') -Destino $Destino | Out-Null
Write-Output 'Instalacao concluida.'
Stop-Transcript | Out-Null
exit 0
