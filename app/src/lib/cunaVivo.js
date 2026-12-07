// Cuñas cortadas durante el programa (pipeline/en_vivo.py): la razón parte
// con esta marca.
export const MARCA_VIVO = '[EN VIVO]'

export const MARCA_PREVIA = '[PREVIA]'

export function esCunaVivo(clip) {
  return (clip.razon ?? '').startsWith(MARCA_VIVO)
}

// Previa (grabada antes del programa): el Short lleva el link de suscripción.
export function esPrevia(clip) {
  return (clip.razon ?? '').slice(MARCA_VIVO.length).trimStart().startsWith(MARCA_PREVIA)
}
