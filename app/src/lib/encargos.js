// «Edición por encargo»: textos y reglas que la pestaña comparte.

// Hasta 10 minutos. Vertical hasta 3 min va por el motor de reels de la Agencia; lo horizontal o más
// largo, por el corte horizontal de La Herramienta (pipeline/corte_horizontal.py).
export const DURACIONES = [30, 60, 90, 120, 180, 300, 600]
export const MAX_SEG_VERTICAL = 180

export function etiquetaDuracion(seg) {
  if (seg < 60) return `${seg} s`
  const m = Math.floor(seg / 60)
  const s = seg % 60
  return s ? `${m} min ${s} s` : `${m} min`
}
export const AUDIO_MAX_SEG = 120
export const REFRESCO_ENCARGOS_MS = 30_000

export const ESTADOS = {
  nuevo: { texto: 'En cola', tono: 'neutro' },
  descargando: { texto: 'Bajando videos', tono: 'curso' },
  editando: { texto: 'Editando', tono: 'curso' },
  pendiente: { texto: 'Listo para revisar', tono: 'accion' },
  aprobado: { texto: 'Aprobado', tono: 'ok' },
  cambios: { texto: 'Cambios pedidos', tono: 'curso' },
  rechazado: { texto: 'Descartado', tono: 'neutro' },
  error: { texto: 'Error', tono: 'error' },
}

export const EN_CURSO = ['nuevo', 'descargando', 'editando', 'cambios']

// Mismo criterio que la Edge Function crear-encargo (validar.ts).
export function esCarpetaDrive(url) {
  return /^https:\/\/drive\.google\.com\/(drive\/(u\/\d+\/)?folders\/|open\?id=)[\w-]+/.test((url ?? '').trim())
}

export function fechaCorta(iso) {
  if (!iso) return ''
  return new Date(iso).toLocaleString('es-CL', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  })
}
