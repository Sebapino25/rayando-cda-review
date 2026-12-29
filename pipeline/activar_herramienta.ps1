# «Activar La Herramienta»: el único botón. Sirve para los dos programas
# (Rayando el CDA y SPAreírse). Acceso directo en el Escritorio.
#
# Al abrirse:
#   1. Aplica de inmediato TODAS las correcciones pedidas en la app, de Recda
#      y de SPA (aplicar_correcciones.ps1: cortes, títulos y subtítulos;
#      reintenta las que fallaron antes). La IA va por la suscripción de Claude.
#   2. Después, cada 5 minutos mientras la ventana siga abierta, corre
#      auto_procesar.ps1: procesa la grabación nueva de Recda y aplica las
#      correcciones que vayan llegando (Recda y SPA).
#   3. En cada vuelta, si hay un encargo nuevo en la pestaña «Encargos» (solo
#      Recda), lo arma en segundo plano con encargos.py (Drive -> Agencia ->
#      pendiente en la app). Uno a la vez, y nunca con OBS abierto: el
#      programa y sus shorts van primero.
# Cerrar la ventana la detiene (no cerrarla mientras diga "Trabajando").
#
# Antes del 27/12/2026 este script vivía fuera del repo
# (C:\Audiovisual\la-herramienta\activar-herramienta.ps1); ese archivo ahora
# solo llama a este.
$Host.UI.RawUI.WindowTitle = "La Herramienta - Rayando el CDA y SPAreírse"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$mutex = New-Object System.Threading.Mutex($false, "Local\LaHerramientaRecda")
try { $libre = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $libre = $true }
if (-not $libre) { Write-Host "La Herramienta ya está abierta en otra ventana." -ForegroundColor Yellow; Start-Sleep 6; exit }

$py = "C:\Users\sebap\AppData\Local\Programs\Python\Python312"
$env:PATH = "$py;$py\Scripts;$env:PATH"
$claudeBin = Join-Path $env:USERPROFILE ".local\bin"
if (Test-Path $claudeBin) { $env:PATH = "$claudeBin;$env:PATH" }
$pipeline = $PSScriptRoot
$logs = Join-Path $pipeline "logs_auto"
$fLoop = Join-Path $logs "loop.log"
$fErr = Join-Path $logs "auto_procesar_errores.log"
function Leer($f) { if (Test-Path $f) { @(Get-Content $f -Encoding UTF8) } else { @() } }
function Hora { Get-Date -Format "HH:mm" }
$procEncargo = $null

# Encargos: arranca encargos.py en segundo plano si no hay uno corriendo y OBS está cerrado.
function Revisar-Encargos {
    if ($script:procEncargo) {
        if (-not $script:procEncargo.HasExited) { Write-Host "  Encargo en curso (se arma en segundo plano)." -ForegroundColor DarkCyan; return }
        $fin = if ($script:procEncargo.ExitCode -eq 0) { "terminó" } else { "terminó con error (ver logs_auto\encargos_ultimo.log)" }
        Write-Host "$(Hora) Encargo $fin." -ForegroundColor $(if ($script:procEncargo.ExitCode -eq 0) { "Green" } else { "Red" })
        $script:procEncargo = $null
    }
    if (Get-Process obs64 -ErrorAction SilentlyContinue) { return }
    $out = Join-Path $logs "encargos_ultimo.log"
    $script:procEncargo = Start-Process -FilePath (Join-Path $py "python.exe") -ArgumentList "encargos.py" `
        -WorkingDirectory $pipeline -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput $out -RedirectStandardError "$out.err"
}

Write-Host "La Herramienta está activa (Rayando el CDA y SPAreírse). Deja esta ventana abierta; ciérrala cuando termines.`n" -ForegroundColor Cyan

# 1. Correcciones pendientes de los dos programas, ya.
Write-Host "$(Hora) Aplicando las correcciones pendientes de la app (no cierres la ventana)..." -ForegroundColor White
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $pipeline "aplicar_correcciones.ps1") -SinPausa -SinTraba
Write-Host ""

# 2. Vigilancia cada 5 minutos.
$primera = $true
while ($true) {
    $nLoop = (Leer $fLoop).Count; $nErr = (Leer $fErr).Count
    Write-Host "$(Hora) Trabajando (no cierres la ventana)..."
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $pipeline "auto_procesar.ps1")
    Leer $fLoop | Select-Object -Skip $nLoop | Where-Object { $_ -notmatch 'intervalo del disparador' } | ForEach-Object { Write-Host "  $_" -ForegroundColor Green }
    Leer $fErr | Select-Object -Skip $nErr | ForEach-Object { Write-Host "  ERROR: $_" -ForegroundColor Red }
    Revisar-Encargos
    # La grabación se confirma en dos corridas. Sin OBS abierto, la segunda va al minuto.
    $espera = 300
    if ($primera -and -not (Get-Process obs64 -ErrorAction SilentlyContinue)) { $espera = 60 }
    $primera = $false
    Write-Host "$(Hora) En espera. Próxima revisión en $([int]($espera / 60)) min."
    Start-Sleep -Seconds $espera
}
