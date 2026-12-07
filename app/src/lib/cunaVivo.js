// Cuñas cortadas durante el programa (pipeline/en_vivo.py): la razón parte
// con esta marca.
export const MARCA_VIVO = '[EN VIVO]'

export function esCunaVivo(clip) {
  return (clip.razon ?? '').startsWith(MARCA_VIVO)
}
