# Redefine a senha do administrador do Sistema de Frotas CMSeg para admin123
$ErrorActionPreference = 'Continue'
$Destino = 'C:\CMSegFrota'
Write-Host ''
Write-Host '=== CMSeg Frota - Redefinir senha do administrador ===' -ForegroundColor Yellow
$py = "$Destino\.venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host '  [ERRO] Sistema não instalado em C:\CMSegFrota. Rode o INSTALAR.bat primeiro.' -ForegroundColor Red
    Read-Host '  Pressione ENTER para fechar'; exit 1
}
$r = Read-Host '  A senha do usuário admin voltará a ser admin123. Continuar? [s/N]'
if (-not $r.Trim().ToLower().StartsWith('s')) { exit 0 }
$script = "$Destino\instalador\resetar_admin.py"
if (-not (Test-Path $script)) { $script = Join-Path $PSScriptRoot 'resetar_admin.py' }
& $py $script
# Reinicia o sistema para liberar bloqueios por tentativas erradas
Stop-ScheduledTask -TaskName 'CMSeg Frota' -ErrorAction SilentlyContinue
Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*$Destino*app.py*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 2
Start-ScheduledTask -TaskName 'CMSeg Frota' -ErrorAction SilentlyContinue
Start-Sleep -Seconds 5
Write-Host ''
Write-Host '  Pronto! Entre com usuario: admin   senha: admin123' -ForegroundColor Green
Write-Host '  O sistema vai pedir para você criar uma senha nova.' -ForegroundColor Green
Start-Process 'http://localhost:5000/login'
Read-Host '  Pressione ENTER para fechar'
