# Aplica AHORA, una sola vez, las correcciones pedidas en la app (Recda y SPA)
# y cierra. Es el primer paso de «Activar La Herramienta» (activar_herramienta.ps1
# lo corre apenas se abre), y lo que corre Claude cuando Seba dice «aplica los
# cambios» con la ventana cerrada (ver CLAUDE.md).
#
# Qué aplica (lo mismo que hace «Activar La Herramienta» cada 5 min, pero sin
# esperar ni quedarse abierto):
#   - Corrección de video (estado='correccion_video', texto en comentarios_video):
#     reprocesar_video.py --apply. Interpreta el pedido con la IA por la
#     suscripción de Claude (claude -p, vía ia_cliente.py); la API solo es
#     respaldo. Corta con ffmpeg en este PC y sube el video nuevo no listado.
#     Sin --uno: procesa TODOS los pendientes y reintenta los que fallaron
#     antes (apretar el botón es pedir un intento nuevo).
#   - Subtítulos editados en la app (transcripcion != transcripcion_original):
#     reprocesar_subtitulos.py --apply. No usa IA.
# Qué NO hace: no procesa grabaciones nuevas, no limpia la cola, no publica
# en redes ni aprueba nada.
#
# Uso:
#   powershell -ExecutionPolicy Bypass -File pipeline\aplicar_correcciones.ps1
#   ... -Revisar          solo muestra qué haría (no corta, no sube, no toca la base)
#   ... -Programa rayando solo Recda (o spa); por defecto los dos
#   ... -SinPausa         no espera Enter al final (para Claude o tareas)
#   ... -SinTraba         no toma la traba (solo para activar_herramienta.ps1, que ya la tiene)
# Código de salida: 0 = todo bien (haya o no habido trabajo), 1 = algo falló.
param(
    [switch]$Revisar,
    [ValidateSet("todos", "rayando", "spa")][string]$Programa = "todos",
    [switch]$SinPausa,
    [switch]$SinTraba
)

$ErrorActionPreference = "Continue"
$PSDefaultParameterValues['Out-File:Encoding'] = 'utf8'
$PSDefaultParameterValues['Add-Content:Encoding'] = 'utf8'
try { $Host.UI.RawUI.WindowTitle = "La Herramienta - Aplicar correcciones" } catch {}
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"

function Terminar($codigo) {
    if (-not $SinPausa) { Write-Host ""; Read-Host "Pulsa Enter para cerrar" | Out-Null }
    exit $codigo
}

# Misma traba que «Activar La Herramienta»: si esa ventana está abierta, ella
# ya aplica las correcciones y no conviene correr dos reprocesos a la vez.
$mutex = $null
$libre = $true
if (-not $SinTraba) {
    $mutex = New-Object System.Threading.Mutex($false, "Local\LaHerramientaRecda")
    try { $libre = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $libre = $true }
}
if (-not $libre) {
    Write-Host "«Activar La Herramienta» está abierta: ella aplica las correcciones cada 5 minutos." -ForegroundColor Yellow
    Write-Host "Mira esa ventana, o ciérrala y vuelve a usar este botón." -ForegroundColor Yellow
    Terminar 0
}

$py = "C:\Users\sebap\AppData\Local\Programs\Python\Python312"
if (Test-Path $py) { $env:PATH = "$py;$py\Scripts;$env:PATH" }
# claude.exe (suscripción) vive en .local\bin; la tarea o el acceso directo
# pueden no tenerlo en el PATH.
$claudeBin = Join-Path $env:USERPROFILE ".local\bin"
if (Test-Path $claudeBin) { $env:PATH = "$claudeBin;$env:PATH" }

$PipelineDir = $PSScriptRoot
$LogsDir = Join-Path $PipelineDir "logs_auto"
if (-not (Test-Path $LogsDir)) { New-Item -ItemType Directory -Path $LogsDir | Out-Null }
$log = Join-Path $LogsDir ("aplicar_correcciones_{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))

function Hora { Get-Date -Format "HH:mm" }
function Escribir($texto, $color = "Gray") {
    Write-Host $texto -ForegroundColor $color
    Add-Content -Path $log -Value $texto
}

$modo = if ($Revisar) { "REVISIÓN (no se cambia nada)" } else { "aplicar" }
Escribir "`n=== $(Get-Date -Format 'yyyy-MM-dd HH:mm') Aplicar correcciones — modo: $modo ===" "Cyan"

$programas = if ($Programa -eq "todos") { @("rayando", "spa") } else { @($Programa) }
$nombre = @{ rayando = "Rayando el CDA"; spa = "SPAreírse" }
$aplicar = @(); if (-not $Revisar) { $aplicar = @("--apply") }

$resumen = @()
$huboFallo = $false
Push-Location $PipelineDir
try {
    foreach ($prog in $programas) {
        foreach ($paso in @(
            @{ Script = "reprocesar_video.py"; Que = "cortes y títulos (video)" },
            @{ Script = "reprocesar_subtitulos.py"; Que = "subtítulos editados" }
        )) {
            $etiqueta = "$($nombre[$prog]): $($paso.Que)"
            Escribir "`n$(Hora) $etiqueta..." "White"
            $argumentos = @($paso.Script, "--programa", $prog) + $aplicar
            & python @argumentos 2>&1 | ForEach-Object {
                $linea = "$_"
                Add-Content -Path $log -Value $linea
                Write-Host "  $linea"
            }
            $codigo = $LASTEXITCODE
            switch ($codigo) {
                0 { $estado = if ($Revisar) { "revisado" } else { "nada pendiente" }; $color = "DarkGray" }
                3 { $estado = "APLICADO"; $color = "Green" }
                default { $estado = "FALLÓ (código $codigo)"; $color = "Red"; $huboFallo = $true }
            }
            $resumen += [pscustomobject]@{ Paso = $etiqueta; Estado = $estado; Color = $color }
        }
    }
} finally {
    Pop-Location
}

Escribir "`n=== Resumen ===" "Cyan"
foreach ($r in $resumen) { Escribir ("  {0,-45} {1}" -f $r.Paso, $r.Estado) $r.Color }
if ($huboFallo) {
    Escribir "`nAlgo falló. El detalle quedó arriba y en $log" "Red"
    Escribir "El clip queda como estaba (o restaurado a su versión anterior) y en la app sigue pidiendo corrección." "Red"
} elseif (-not $Revisar) {
    Escribir "`nListo. Revisa los clips en la app." "Green"
}
if ($mutex) { try { $mutex.ReleaseMutex() } catch {} }
Terminar ($(if ($huboFallo) { 1 } else { 0 }))
