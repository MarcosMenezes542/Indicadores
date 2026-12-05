# Gera LINKS-DE-ACESSO.txt com os endereços do sistema
param([string]$Destino = (Split-Path -Parent $PSScriptRoot))
. (Join-Path $PSScriptRoot 'edicao.ps1')
$Porta = $Ed.Porta
$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.IPAddress -notlike '100.*' -and $_.InterfaceAlias -notlike '*Tailscale*' } |
    Select-Object -First 1).IPAddress
$celular = $null
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (Test-Path $ts) {
    try {
        $st = & $ts status --json 2>$null | ConvertFrom-Json
        $funnel = (& $ts funnel status 2>$null) -join "`n"
        if ($st.Self.DNSName) { $celular = Get-LinkFunnel $st.Self.DNSName.TrimEnd('.') $funnel }
    } catch {}
}
$linhas = @(
    "$($Ed.App) - ENDEREÇOS DE ACESSO",
    "Atualizado em $(Get-Date -Format 'dd/MM/yyyy HH:mm')",
    '',
    "Neste computador (administrador):          http://localhost:$Porta",
    "Outros PCs da rede da empresa (admin):     http://$($ip):$Porta",
    ''
)
if ($celular) {
    $linhas += "CELULARES (supervisores e vigilantes):     $celular"
    $linhas += '(o mesmo endereço funciona para o administrador fora da empresa)'
} else {
    $linhas += 'CELULARES: ainda não configurado.'
    $linhas += "Menu Iniciar > $($Ed.App) > `"Configurar acesso pelos celulares`"."
}
$primeiro = if ($Ed.Clientes) { "Primeiro acesso: abra http://localhost:$Porta NESTE computador e siga o assistente de configuração." } else { 'Primeiro acesso: usuário admin / senha admin123 (o sistema pede para trocar).' }
$linhas += @('', $primeiro,
             "Dados: $Destino\dados")
$linhas | Set-Content -Path (Join-Path $Destino 'LINKS-DE-ACESSO.txt') -Encoding UTF8
return $celular
