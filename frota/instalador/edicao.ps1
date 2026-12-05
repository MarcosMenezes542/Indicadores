# Configurações da edição instalada (CMSeg ou clientes). Lido ("dot-source") pelos outros scripts.
# A edição "clientes" é marcada pelo instalador com o arquivo edicao.txt na pasta do sistema.
$raizEdicao = Split-Path -Parent $PSScriptRoot
$arqEdicao = Join-Path $raizEdicao 'edicao.txt'
if ((Test-Path $arqEdicao) -and ((Get-Content $arqEdicao -Raw).Trim() -eq 'clientes')) {
    $Ed = @{ App = 'Sistema de Frota'; Tarefa = 'Sistema de Frota'; Porta = 5001; Funnel = 8443
             Setup = 'Sistema-Frota-Setup.exe'; PastaBkp = 'SistemaFrota'; Clientes = $true }
} else {
    $Ed = @{ App = 'CMSeg Frota'; Tarefa = 'CMSeg Frota'; Porta = 5000; Funnel = 443
             Setup = 'CMSeg-Frota-Setup.exe'; PastaBkp = 'CMSegFrota'; Clientes = $false }
}
# Endereço do link HTTPS dos celulares (porta 443 = sem número no endereço)
function Get-LinkFunnel([string]$dns, [string]$status) {
    $base = 'https://' + $dns
    if ($Ed.Funnel -eq 443) { if ($status -match ([regex]::Escape($base) + '(?!:\d)')) { return $base } }
    elseif ($status -match [regex]::Escape("$($base):$($Ed.Funnel)")) { return "$($base):$($Ed.Funnel)" }
    return $null
}
