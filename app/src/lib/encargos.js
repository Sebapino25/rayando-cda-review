// «Edición por encargo»: textos y reglas que la pestaña comparte.

export const DURACIONES = [30, 60, 90]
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
