# Cuñas en vivo de Rayando el CDA y de SPAreírse (-Programa spa). Abrir ANTES de apretar "Iniciar grabación" en OBS
# (o después: toma la grabación que se está escribiendo). Dejar la ventana abierta;
# se cierra sola cuando OBS deja de grabar. Ver en_vivo.py.
#   Prueba sin subir nada:  cunas_en_vivo.ps1 -Prueba
#   Previa (antes del programa, grabada):  cunas_en_vivo.ps1 -Previa
#   SPAreírse (online o presencial):  cunas_en_vivo.ps1 -Programa spa
param([switch]$Prueba, [switch]$Previa, [string]$Programa = "rayando")
$py = "C:\Users\sebap\AppData\Local\Programs\Python\Python312\python.exe"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$Host.UI.RawUI.WindowTitle = "Cunas en vivo - $Programa"
if ($Prueba) { & $py en_vivo.py --programa $Programa --sin-publicar --intervalo 60 }
elseif ($Previa) { $Host.UI.RawUI.WindowTitle = "Cunas en vivo - PREVIA"; & $py en_vivo.py --programa $Programa --previa }
else { & $py en_vivo.py --programa $Programa }
Write-Host ""
Read-Host "Listo. Enter para cerrar"
