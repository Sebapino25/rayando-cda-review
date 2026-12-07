# Cuñas en vivo de Rayando el CDA. Abrir ANTES de apretar "Iniciar grabación" en OBS
# (o después: toma la grabación que se está escribiendo). Dejar la ventana abierta;
# se cierra sola cuando OBS deja de grabar. Ver en_vivo.py.
#   Prueba sin subir nada:  cunas_en_vivo.ps1 -Prueba
#   Previa (antes del programa, grabada):  cunas_en_vivo.ps1 -Previa
param([switch]$Prueba, [switch]$Previa)
$py = "C:\Users\sebap\AppData\Local\Programs\Python\Python312\python.exe"
Set-Location $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$Host.UI.RawUI.WindowTitle = "Cunas en vivo - Rayando el CDA"
if ($Prueba) { & $py en_vivo.py --sin-publicar --intervalo 60 }
elseif ($Previa) { $Host.UI.RawUI.WindowTitle = "Cunas en vivo - PREVIA"; & $py en_vivo.py --previa }
else { & $py en_vivo.py }
Write-Host ""
Read-Host "Listo. Enter para cerrar"
