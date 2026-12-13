# Estadio: final Copa Chile (13 dic 2026). Abrir el domingo antes de salir y dejar la ventana abierta.
# Toma los videos de Drive («Subir aquí · Rayando/SPA»), los edita y los deja pendientes en la app.
# Ver estadio.py. Si la ventana se cierra o el PC se reinicia, volver a abrirla: retoma donde quedó.
#   Sin subir a la app (solo carpeta «Listos»):  estadio.ps1 -SinSubir
param([switch]$SinSubir, [string]$Inicio = "18:00")
$py = "C:\Users\sebap\AppData\Local\Programs\Python\Python312\python.exe"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$Host.UI.RawUI.WindowTitle = "Estadio - Final Copa Chile (no cerrar)"
while ($true) {
    if ($SinSubir) { & $py estadio.py vigilar --inicio $Inicio --sin-subir }
    else { & $py estadio.py vigilar --inicio $Inicio }
    Write-Host "El vigilante se detuvo; se reinicia en 10 s (Ctrl+C para salir)."
    Start-Sleep 10
}
