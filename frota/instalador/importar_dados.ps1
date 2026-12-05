# CMSeg Frota - Restaurar os dados que vieram dentro do instalador (levar o sistema para outra máquina)
param([Parameter(Mandatory = $true)][string]$Pacote, [string]$Destino = (Split-Path -Parent $PSScriptRoot))
. (Join-Path $PSScriptRoot 'edicao.ps1')
$Host.UI.RawUI.WindowTitle = "$($Ed.App) - Restaurar dados"
$ErrorActionPreference = 'Continue'
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
$env:PYTHONIOENCODING = 'utf-8'
$py = Join-Path $Destino '.venv\Scripts\python.exe'
$imp = Join-Path $PSScriptRoot 'importar_pacote.py'

function Fim([int]$codigo) {
    # A cópia do instalador guardada nesta máquina não precisa levar os dados junto
    $copia = Join-Path $Destino $Ed.Setup
    if (Test-Path $copia) { & $py $imp limpar $copia | Out-Null }
    Write-Host ''
    Read-Host 'Pressione ENTER para fechar'
    exit $codigo
}

Write-Host ''
Write-Host '==============================================================' -ForegroundColor DarkYellow
Write-Host "   $($Ed.App) - Restaurar os dados nesta máquina" -ForegroundColor White
Write-Host '==============================================================' -ForegroundColor DarkYellow
$json = & $py $imp info $Pacote
if ($LASTEXITCODE -ne 0 -or -not $json) {
    Write-Host '  Este instalador não contém dados. Nada a fazer.' -ForegroundColor Gray
    Fim 0
}
$m = ($json | Out-String) | ConvertFrom-Json
Write-Host ''
Write-Host '  Este instalador traz os dados do sistema:' -ForegroundColor Cyan
Write-Host "    Gerado em ........: $($m.gerado_em)  (computador: $($m.origem))"
Write-Host "    Veículos .........: $($m.veiculos)"
Write-Host "    Usuários .........: $($m.usuarios)"
Write-Host "    Check lists ......: $($m.checklists)   Fotos: $($m.fotos)"
Write-Host "    Manutenções ......: $($m.manutencoes)   Abastecimentos: $($m.abastecimentos)"
Write-Host ''
$r = Read-Host '  Restaurar estes dados agora? (S/N)'
if ($r -notmatch '^\s*[sS]') {
    Write-Host ''
    Write-Host '  Os dados NÃO foram restaurados. Para restaurar depois, execute o mesmo instalador de novo.' -ForegroundColor Yellow
    Fim 0
}

$senha = $null
for ($i = 1; $i -le 5; $i++) {
    $seg = Read-Host '  Digite a senha definida ao gerar o instalador' -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($seg)
    try { $tentativa = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    Write-Host '  Conferindo...' -ForegroundColor Gray
    $tentativa | & $py $imp senha $Pacote | Out-Null
    if ($LASTEXITCODE -eq 0) { $senha = $tentativa; break }
    Write-Host "  Senha incorreta ($i de 5)." -ForegroundColor Red
}
if (-not $senha) {
    Write-Host ''
    Write-Host '  Os dados NÃO foram restaurados. Execute o instalador de novo e use a senha correta.' -ForegroundColor Yellow
    Fim 1
}

Write-Host ''
Write-Host '  Parando o sistema...' -ForegroundColor Gray
& (Join-Path $PSScriptRoot 'parar.ps1') -Porta $Ed.Porta -Tarefa $Ed.Tarefa -Pasta $Destino | Out-Null
Write-Host '  Restaurando os dados (pode levar alguns minutos se houver muitas fotos)...' -ForegroundColor Gray
$saida = $senha | & $py $imp importar $Pacote $Destino
$codigo = $LASTEXITCODE
$senha = $null
if ($codigo -ne 0) {
    Write-Host "  [ERRO] $($saida | Out-String)" -ForegroundColor Red
    Write-Host '  Nenhum dado desta máquina foi apagado.' -ForegroundColor Yellow
} else {
    $res = ($saida | Out-String) | ConvertFrom-Json
    Write-Host '  [OK] Dados restaurados em' (Join-Path $Destino 'dados') -ForegroundColor Green
    if ($res.anterior) { Write-Host "  Os dados que já existiam nesta máquina foram guardados em: $($res.anterior)" -ForegroundColor Yellow }
}
Write-Host '  Iniciando o sistema...' -ForegroundColor Gray
Start-ScheduledTask -TaskName $Ed.Tarefa -ErrorAction SilentlyContinue
Start-Sleep -Seconds 5
if ($codigo -eq 0) {
    Write-Host ''
    Write-Host '  Pronto! Entre com os mesmos usuários e senhas da máquina antiga.' -ForegroundColor Green
    Write-Host '  Ainda nesta máquina:' -ForegroundColor Cyan
    Write-Host "   1. Menu Iniciar > $($Ed.App) > Configurar acesso pelos celulares"
    Write-Host '   2. No sistema: Cadastros e configurações > Configurações e backup > configurar a cópia extra'
    Write-Host '   3. Apague o instalador com os dados do pendrive quando não precisar mais dele.'
}
Fim $codigo
