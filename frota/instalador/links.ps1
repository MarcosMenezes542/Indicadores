# Gera LINKS-DE-ACESSO.txt com os endereços do sistema
param([string]$Destino = (Split-Path -Parent $PSScriptRoot))
$Porta = 5000
$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.IPAddress -notlike '100.*' -and $_.InterfaceAlias -notlike '*Tailscale*' } |
    Select-Object -First 1).IPAddress
$celular = $null
$ts = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
if (Test-Path $ts) {
    try {
        $st = & $ts status --json 2>$null | ConvertFrom-Json
        $funnel = (& $ts funnel status 2>$null) -join "`n"
        if ($st.Self.DNSName -and $funnel -match 'https://') { $celular = 'https://' + $st.Self.DNSName.TrimEnd('.') }
    } catch {}
}
$linhas = @(
    'CMSeg Frota - ENDEREÇOS DE ACESSO',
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
    $linhas += 'Menu Iniciar > CMSeg Frota > "Configurar acesso pelos celulares".'
}
$linhas += @('', 'Primeiro acesso: usuário admin / senha admin123 (o sistema pede para trocar).',
             "Dados: $Destino\dados")
$linhas | Set-Content -Path (Join-Path $Destino 'LINKS-DE-ACESSO.txt') -Encoding UTF8
return $celular
