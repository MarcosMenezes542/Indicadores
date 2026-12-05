#Requires -Version 5.1
<#
  Instalador do Sistema de Frotas CMSeg (Windows 10/11)
  - Copia o sistema para C:\CMSegFrota (preserva dados existentes: também serve para ATUALIZAR)
  - Instala o Python, se necessário
  - Configura início automático, firewall, energia, backup e atalhos
  - (Opcional) Instala o Tailscale e cria o link HTTPS para os celulares
  Executado pelo INSTALAR.bat (como administrador).
#>
# 'Continue': no PowerShell 5.1, avisos de programas externos (pip, winget) não devem interromper a instalação.
# Cada etapa crítica é verificada explicitamente.
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Destino   = 'C:\CMSegFrota'
$Porta     = 5000
$NomeTarefa = 'CMSeg Frota'
$Origem    = Split-Path -Parent $PSScriptRoot      # pasta "frota" de onde o instalador foi aberto
$LogInst   = Join-Path $env:TEMP 'cmseg_frota_instalacao.log'
Start-Transcript -Path $LogInst -Force | Out-Null
# Arquivos baixados da internet (ZIP) vêm "bloqueados" pelo Windows
Get-ChildItem -Path $Origem -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue

function Titulo($t) { Write-Host ''; Write-Host "=== $t ===" -ForegroundColor Yellow }
function Ok($t)     { Write-Host "  [OK] $t" -ForegroundColor Green }
function Info($t)   { Write-Host "  $t" -ForegroundColor Gray }
function Aviso($t)  { Write-Host "  [!] $t" -ForegroundColor DarkYellow }
function Pergunta($texto, $padraoSim = $true) {
    $sufixo = if ($padraoSim) { '[S/n]' } else { '[s/N]' }
    $r = Read-Host "  $texto $sufixo"
    if ([string]::IsNullOrWhiteSpace($r)) { return $padraoSim }
    return $r.Trim().ToLower().StartsWith('s')
}
function Falha($t) {
    Write-Host ''; Write-Host "  [ERRO] $t" -ForegroundColor Red
    Write-Host "  Registro da instalação: $LogInst" -ForegroundColor Gray
    Stop-Transcript | Out-Null
    Read-Host '  Pressione ENTER para sair'; exit 1
}

Clear-Host
Write-Host '==============================================================' -ForegroundColor DarkYellow
Write-Host '          CMSeg - Sistema de Frotas  |  Instalação'             -ForegroundColor White
Write-Host '==============================================================' -ForegroundColor DarkYellow
Info "O sistema será instalado em $Destino"
Info 'Os dados ficam SOMENTE neste computador.'
Info 'Mantenha a internet ligada durante a instalação.'

# --------------------------------------------------------------------------
Titulo '1/8 Copiando o sistema'
# --------------------------------------------------------------------------
if (-not (Test-Path (Join-Path $Origem 'app.py'))) { Falha "Não encontrei o app.py em $Origem. Execute o INSTALAR.bat de dentro da pasta frota." }
$atualizacao = Test-Path (Join-Path $Destino 'app.py')
if ($atualizacao) { Info 'Instalação existente encontrada: será ATUALIZADA. Os dados serão mantidos.' }

# Para o sistema se estiver rodando (atualização)
if (Get-ScheduledTask -TaskName $NomeTarefa -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $NomeTarefa -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}
Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*$Destino*app.py*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

New-Item -ItemType Directory -Force -Path $Destino | Out-Null
if ((Resolve-Path $Origem).Path.TrimEnd('\') -ne $Destino) {
    # Copia tudo, exceto dados, ambiente Python e configuração local já existente
    $null = robocopy $Origem $Destino /E /XD dados .venv __pycache__ /XF configuracao.txt *.pyc /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { Falha 'Falha ao copiar os arquivos (robocopy).' }
}
$cfgDestino = Join-Path $Destino 'configuracao.txt'
if (-not (Test-Path $cfgDestino)) { Copy-Item (Join-Path $Origem 'configuracao.txt') $cfgDestino }
Ok "Arquivos em $Destino"

# --------------------------------------------------------------------------
Titulo '2/8 Python'
# --------------------------------------------------------------------------
function Achar-Python {
    $candidatos = @()
    foreach ($base in @("$env:ProgramFiles", "${env:ProgramFiles(x86)}", "$env:LOCALAPPDATA\Programs\Python")) {
        if ($base -and (Test-Path $base)) {
            $candidatos += Get-ChildItem -Path $base -Filter 'Python3*' -Directory -ErrorAction SilentlyContinue |
                Sort-Object Name -Descending | ForEach-Object { Join-Path $_.FullName 'python.exe' }
            $candidatos += Get-ChildItem -Path (Join-Path $base 'Python') -Filter 'Python3*' -Directory -ErrorAction SilentlyContinue |
                ForEach-Object { Join-Path $_.FullName 'python.exe' }
        }
    }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        try { $candidatos += (& $py.Source -3 -c 'import sys; print(sys.executable)' 2>$null) } catch {}
    }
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

$python = Achar-Python
if ($python) {
    Ok "Python encontrado: $python"
} else {
    Info 'Python não encontrado. Instalando o Python 3.12 (pode levar alguns minutos)...'
    $instalado = $false
    if (Get-Command winget.exe -ErrorAction SilentlyContinue) {
        try {
            winget install -e --id Python.Python.3.12 --scope machine --silent --accept-package-agreements --accept-source-agreements | Out-Host
            $instalado = $true
        } catch { Aviso 'winget falhou; tentando download direto.' }
    }
    $python = Achar-Python
    if (-not $python) {
        $url = 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe'
        $exe = Join-Path $env:TEMP 'python-3.12.8-amd64.exe'
        Info "Baixando $url"
        try { Invoke-WebRequest -Uri $url -OutFile $exe -UseBasicParsing -ErrorAction Stop }
        catch { Falha "Não consegui baixar o Python ($($_.Exception.Message)). Verifique a internet." }
        $p = Start-Process -FilePath $exe -ArgumentList '/quiet InstallAllUsers=1 PrependPath=1 Include_launcher=1 Include_test=0' -Wait -PassThru
        if ($p.ExitCode -ne 0) { Falha "Instalador do Python terminou com código $($p.ExitCode)." }
        $python = Achar-Python
    }
    if (-not $python) { Falha 'Não foi possível instalar o Python. Instale manualmente em python.org (marque "Add to PATH") e rode o instalador de novo.' }
    Ok "Python instalado: $python"
}

# --------------------------------------------------------------------------
Titulo '3/8 Componentes do sistema'
# --------------------------------------------------------------------------
$venvPy = Join-Path $Destino '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    & $python -m venv (Join-Path $Destino '.venv')
    if ($LASTEXITCODE -ne 0) { Falha 'Não foi possível criar o ambiente Python.' }
}
& $venvPy -m pip install --upgrade pip --quiet --disable-pip-version-check 2>$null | Out-Null
& $venvPy -m pip install -r (Join-Path $Destino 'requirements.txt') --quiet --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { Falha 'Falha ao instalar os componentes (Flask/Waitress). Verifique a internet.' }
Ok 'Componentes instalados'

# --------------------------------------------------------------------------
Titulo '4/8 Backup em outro disco'
# --------------------------------------------------------------------------
$cfgTexto = Get-Content $cfgDestino -Raw -Encoding UTF8
if ($cfgTexto -match '(?m)^\s*FROTA_BACKUP\s*=\s*\S') {
    Ok 'Pasta de backup já configurada em configuracao.txt'
} else {
    $sistema = $env:SystemDrive.TrimEnd(':')
    $outros = Get-Volume -ErrorAction SilentlyContinue |
        Where-Object { $_.DriveLetter -and $_.DriveType -eq 'Fixed' -and $_.DriveLetter -ne $sistema -and $_.SizeRemaining -gt 2GB }
    $pastaBackup = $null
    if ($outros) {
        $d = ($outros | Sort-Object SizeRemaining -Descending | Select-Object -First 1).DriveLetter
        $sugestao = "${d}:\Backups\CMSegFrota"
        Info "Encontrei outro disco neste computador ($($d):)."
        if (Pergunta "Guardar os backups automáticos em $sugestao ? (recomendado)") { $pastaBackup = $sugestao }
    } else {
        Aviso 'Este computador tem só um disco. Os backups ficarão em C:\CMSegFrota\dados\backups.'
        Aviso 'Recomendação: copie essa pasta para um HD externo/pendrive periodicamente.'
    }
    $outra = Read-Host '  Se quiser outra pasta para os backups (ex.: E:\Backup), digite agora; ou ENTER para continuar'
    if (-not [string]::IsNullOrWhiteSpace($outra)) { $pastaBackup = $outra.Trim().Trim('"') }
    if ($pastaBackup) {
        New-Item -ItemType Directory -Force -Path $pastaBackup | Out-Null
        Add-Content -Path $cfgDestino -Value "`r`nFROTA_BACKUP=$pastaBackup" -Encoding UTF8
        Ok "Backups em $pastaBackup"
    }
}

# --------------------------------------------------------------------------
Titulo '5/8 Rede, energia e início automático'
# --------------------------------------------------------------------------
if (-not (Get-NetFirewallRule -DisplayName 'CMSeg Frota' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName 'CMSeg Frota' -Direction Inbound -Protocol TCP -LocalPort $Porta -Action Allow -Profile Private,Domain | Out-Null
}
Ok "Firewall liberado na porta $Porta (rede local)"

powercfg /change standby-timeout-ac 0   | Out-Null
powercfg /change hibernate-timeout-ac 0 | Out-Null
Ok 'Suspensão desativada quando ligado na tomada (o sistema precisa ficar sempre no ar)'

$acao = New-ScheduledTaskAction -Execute 'cmd.exe' -WorkingDirectory $Destino `
    -Argument "/c `"`"$venvPy`" `"$Destino\app.py`" >> `"$Destino\dados\sistema.log`" 2>&1`""
$gatilho = New-ScheduledTaskTrigger -AtStartup
$usuario = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$config  = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
New-Item -ItemType Directory -Force -Path (Join-Path $Destino 'dados') | Out-Null
try {
    Register-ScheduledTask -TaskName $NomeTarefa -Action $acao -Trigger $gatilho -Principal $usuario -Settings $config -Force -ErrorAction Stop | Out-Null
    Start-ScheduledTask -TaskName $NomeTarefa -ErrorAction Stop
} catch { Falha "Não consegui configurar o início automático: $($_.Exception.Message)" }
# Remove a tarefa da versão anterior do script manual, se existir
Unregister-ScheduledTask -TaskName 'Sistema de Frotas' -Confirm:$false -ErrorAction SilentlyContinue
Ok 'Início automático configurado (liga junto com o computador, mesmo sem ninguém logado)'

Info 'Aguardando o sistema iniciar...'
$no_ar = $false
for ($i = 0; $i -lt 40; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:$Porta/login" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -eq 200) { $no_ar = $true; break }
    } catch {}
    Start-Sleep -Seconds 2
}
if (-not $no_ar) { Falha "O sistema não respondeu. Veja o registro em $Destino\dados\sistema.log" }
Ok "Sistema no ar em http://localhost:$Porta"

# --------------------------------------------------------------------------
Titulo '6/8 Link para os celulares (Tailscale)'
# --------------------------------------------------------------------------
$linkCelular = $null
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
Info 'Supervisores e vigilantes acessam pelo 4G usando um link HTTPS seguro.'
Info 'O Tailscale cria esse link sem abrir portas no roteador (criptografia ponta a ponta).'
if (Pergunta 'Configurar agora o link para os celulares?') {
    if (-not (Test-Path $ts)) {
        Info 'Instalando o Tailscale...'
        $okTs = $false
        if (Get-Command winget.exe -ErrorAction SilentlyContinue) {
            try { winget install -e --id Tailscale.Tailscale --silent --accept-package-agreements --accept-source-agreements | Out-Host; $okTs = Test-Path $ts } catch {}
        }
        if (-not $okTs) {
            $msi = Join-Path $env:TEMP 'tailscale.msi'
            try {
                Invoke-WebRequest -Uri 'https://pkgs.tailscale.com/stable/tailscale-setup-latest-amd64.msi' -OutFile $msi -UseBasicParsing -ErrorAction Stop
                Start-Process msiexec.exe -ArgumentList "/i `"$msi`" /qn" -Wait
            } catch { Aviso "Download do Tailscale falhou: $($_.Exception.Message)" }
        }
        Start-Sleep -Seconds 5
    }
    if (-not (Test-Path $ts)) {
        Aviso 'Não foi possível instalar o Tailscale automaticamente. Veja ACESSO_REMOTO.md para fazer manualmente.'
    } else {
        Ok 'Tailscale instalado'
        Write-Host ''
        Write-Host '  >>> Agora é preciso ENTRAR NA CONTA do Tailscale (use uma conta da empresa: Google/Microsoft).' -ForegroundColor Cyan
        Write-Host '      Vai aparecer um endereço https://login.tailscale.com/... abaixo.' -ForegroundColor Cyan
        Write-Host '      Selecione-o com o mouse, copie (botão direito ou Ctrl+C), abra no navegador e faça o login.' -ForegroundColor Cyan
        Write-Host '      A instalação continua sozinha depois do login.' -ForegroundColor Cyan
        & $ts up --unattended | Out-Host
        Write-Host ''
        Write-Host '  >>> Se aparecer um link para HABILITAR o Funnel/HTTPS, abra-o e clique em habilitar.' -ForegroundColor Cyan
        & $ts funnel --bg $Porta | Out-Host
        try {
            $st = & $ts status --json | ConvertFrom-Json
            $dns = $st.Self.DNSName.TrimEnd('.')
            if ($dns) { $linkCelular = "https://$dns" }
        } catch {}
        if ($linkCelular) { Ok "Link dos celulares: $linkCelular" } else { Aviso 'Não consegui ler o link. Rode "tailscale funnel status" para ver.' }
    }
} else {
    Info 'Pulado. Você pode rodar o INSTALAR.bat de novo depois para configurar.'
}

# --------------------------------------------------------------------------
Titulo '7/8 Atalhos'
# --------------------------------------------------------------------------
$desk = [Environment]::GetFolderPath('CommonDesktopDirectory')
Set-Content -Path (Join-Path $desk 'CMSeg Frota.url') -Encoding ASCII -Value @(
    '[InternetShortcut]', "URL=http://localhost:$Porta/", "IconFile=$Destino\static\favicon.ico", 'IconIndex=0')
Ok 'Atalho "CMSeg Frota" criado na Área de Trabalho'

$ipLocal = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.InterfaceAlias -notlike '*Tailscale*' -and $_.PrefixOrigin -ne 'WellKnown' } |
    Select-Object -First 1).IPAddress

$linhas = @(
    'CMSeg - Sistema de Frotas - ENDEREÇOS DE ACESSO',
    "Gerado em $(Get-Date -Format 'dd/MM/yyyy HH:mm')",
    '',
    "Neste computador (administrador):  http://localhost:$Porta",
    "Outros PCs na rede da empresa (administrador):  http://$($ipLocal):$Porta",
    ''
)
if ($linkCelular) {
    $linhas += "CELULARES (supervisores e vigilantes) e acesso externo:  $linkCelular"
} else {
    $linhas += 'CELULARES: link ainda não configurado (rode o INSTALAR.bat novamente e responda S no passo 6).'
}
$linhas += @('', 'Primeiro acesso: usuário admin / senha admin123 (o sistema pede para trocar).',
             "Dados: $Destino\dados   |   Configuração: $Destino\configuracao.txt")
$linhas | Set-Content -Path (Join-Path $Destino 'LINKS-DE-ACESSO.txt') -Encoding UTF8
Copy-Item (Join-Path $Destino 'LINKS-DE-ACESSO.txt') (Join-Path $desk 'CMSeg Frota - Links.txt') -Force
Ok 'Arquivo "CMSeg Frota - Links.txt" criado na Área de Trabalho'

# --------------------------------------------------------------------------
Titulo '8/8 Verificação'
# --------------------------------------------------------------------------
if ($Destino -like "*OneDrive*") { Aviso 'A pasta está dentro do OneDrive: os dados seriam enviados à nuvem!' }
Ok 'Instalação concluída'
Write-Host ''
Write-Host '==============================================================' -ForegroundColor DarkYellow
$linhas | ForEach-Object { Write-Host "  $_" -ForegroundColor White }
Write-Host '==============================================================' -ForegroundColor DarkYellow
Stop-Transcript | Out-Null
Start-Process "http://localhost:$Porta/"
Read-Host '  Pressione ENTER para fechar'
