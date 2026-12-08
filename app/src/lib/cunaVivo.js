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

// Historias por compartir a mano en Instagram (con sticker de enlace).
const CLAVE_COMPARTIR = 'cunas-por-compartir'

export function leerPorCompartir() {
  try {
    const v = JSON.parse(sessionStorage.getItem(CLAVE_COMPARTIR) ?? '[]')
    return Array.isArray(v) ? v : []
  } catch {
    return []
  }
}

export function guardarPorCompartir(lista) {
  try {
    sessionStorage.setItem(CLAVE_COMPARTIR, JSON.stringify(lista))
  } catch {
    // sin storage: se pierde al recargar, la cuña ya quedó en YouTube
  }
}

// Instagram con enlace (manual) por defecto: la API no permite el sticker de enlace.
const CLAVE_MANUAL = 'cunas-instagram-manual'

export function leerInstagramManual() {
  try {
    return localStorage.getItem(CLAVE_MANUAL) !== 'no'
  } catch {
    return true
  }
}

export function guardarInstagramManual(v) {
  try {
    localStorage.setItem(CLAVE_MANUAL, v ? 'si' : 'no')
  } catch {
    // sin storage
  }
}
