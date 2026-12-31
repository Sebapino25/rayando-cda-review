// Validación del formulario «Nuevo encargo» (sin red ni base: se prueba aparte).

export const DURACIONES = [30, 60, 90, 120, 180, 300, 600] // hasta 10 min: el check de la tabla admite 15 a 600 s
export const FORMATOS = ['vertical', 'horizontal'] // horizontal o > 3 min: pipeline/corte_horizontal.py
export const AUDIO_MAX_BYTES = 10 * 1024 * 1024 // ~2 minutos de audio del celular, con margen

export interface EncargoEntrada {
  pedido_por: string
  drive_url: string
  instruccion: string | null
  formato: string
  duracion_objetivo_seg: number
}

export function esCarpetaDrive(url: string): boolean {
  return /^https:\/\/drive\.google\.com\/(drive\/(u\/\d+\/)?folders\/|open\?id=)[\w-]+/.test(url.trim())
}

// Devuelve el encargo listo para insertar o el error que ve el equipo.
export function validarEncargo(
  campos: Record<string, string | undefined>,
  audio: { size: number; type: string } | null,
): { ok: true; encargo: EncargoEntrada } | { ok: false; error: string } {
  const pedidoPor = (campos.pedido_por ?? '').trim()
  const driveUrl = (campos.drive_url ?? '').trim()
  const instruccion = (campos.instruccion ?? '').trim()
  const formato = (campos.formato ?? 'vertical').trim()
  const duracion = Number(campos.duracion_objetivo_seg ?? 60)

  if (!pedidoPor) return { ok: false, error: 'Falta tu nombre.' }
  if (!esCarpetaDrive(driveUrl)) {
    return { ok: false, error: 'El link tiene que ser una carpeta de Google Drive.' }
  }
  if (!instruccion && !audio) {
    return { ok: false, error: 'Escribe qué video quieres o graba la instrucción.' }
  }
  if (instruccion.length > 12000) return { ok: false, error: 'La instrucción es muy larga (máximo 12.000 letras).' }
  if (audio) {
    if (audio.size > AUDIO_MAX_BYTES) return { ok: false, error: 'El audio es muy largo (máximo 2 minutos).' }
    if (!audio.type.startsWith('audio/')) return { ok: false, error: 'El archivo de la instrucción no es un audio.' }
  }
  if (!FORMATOS.includes(formato)) return { ok: false, error: 'Formato desconocido.' }
  if (!DURACIONES.includes(duracion)) return { ok: false, error: 'Duración desconocida.' }

  return {
    ok: true,
    encargo: {
      pedido_por: pedidoPor.slice(0, 80),
      drive_url: driveUrl,
      instruccion: instruccion || null,
      formato,
      duracion_objetivo_seg: duracion,
    },
  }
}

export function extensionAudio(tipo: string): string {
  if (tipo.includes('webm')) return 'webm'
  if (tipo.includes('ogg')) return 'ogg'
  if (tipo.includes('mp4') || tipo.includes('m4a') || tipo.includes('aac')) return 'm4a'
  if (tipo.includes('mpeg')) return 'mp3'
  if (tipo.includes('wav')) return 'wav'
  return 'audio'
}

// Cada programa con su schema, su PIN y su bucket (no se mezclan).
export interface ProgramaEncargo {
  id: 'rayando' | 'spa'
  nombre: string
  schema: string
  pinEnv: string
  bucketAudio: string
}

export function programaEncargo(valor: string | undefined): ProgramaEncargo | null {
  const v = (valor ?? '').trim().toLowerCase()
  if (v === '' || v === 'rayando' || v === 'recda') {
    return { id: 'rayando', nombre: 'Rayando el CDA', schema: 'rayando_cda', pinEnv: 'PUBLISH_PIN', bucketAudio: 'encargos' }
  }
  if (v === 'spa') {
    return { id: 'spa', nombre: 'SPAreírse', schema: 'siempre_pasa_algo', pinEnv: 'SPA_PUBLISH_PIN', bucketAudio: 'encargos-spa' }
  }
  return null
}
