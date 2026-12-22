const GRAPH_API_BASE = 'https://graph.instagram.com'

// Instagram no terminó de procesar el video dentro del tiempo que da Supabase
// (la función se corta a los 150 s). No es un fallo: el contenedor sigue
// procesándose en Meta y se puede publicar en el siguiente intento sin volver
// a subir el video. index.ts guarda creationId en clips.instagram_contenedor_id.
export class ContenedorPendienteError extends Error {
  creationId: string
  constructor(creationId: string, timeoutMs: number) {
    super(`Instagram: el contenedor ${creationId} no llegó a FINISHED en ${timeoutMs}ms`)
    this.name = 'ContenedorPendienteError'
    this.creationId = creationId
  }
}

export interface InstagramConfig {
  igUserId: string
  accessToken: string
  containerTimeoutMs: number
  // Recda: graph.instagram.com (inicio de sesión con Instagram, por defecto).
  // SPA: graph.facebook.com/vXX (token de página, inicio de sesión con
  // Facebook). Los endpoints /media y /media_publish son los mismos.
  graphBase?: string
}

export async function crearContenedorReel(
  videoUrl: string,
  caption: string,
  coverUrl: string | null,
  config: InstagramConfig,
  fetchImpl: typeof fetch = fetch,
): Promise<string> {
  const params = new URLSearchParams({
    media_type: 'REELS',
    video_url: videoUrl,
    caption,
    access_token: config.accessToken,
  })
  if (coverUrl) params.set('cover_url', coverUrl)

  const resp = await fetchImpl(`${config.graphBase ?? GRAPH_API_BASE}/${config.igUserId}/media`, {
    method: 'POST',
    body: params,
  })
  if (!resp.ok) {
    throw new Error(`Instagram: error al crear el contenedor de media (${resp.status}): ${await resp.text()}`)
  }
  const data = await resp.json()
  return data.id as string
}

// A diferencia de una foto, un contenedor de Reel no queda FINISHED al
// toque: Instagram tiene que procesar el video primero.
export async function esperarContenedorListo(
  creationId: string,
  config: InstagramConfig,
  fetchImpl: typeof fetch = fetch,
  sleepMs: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
): Promise<void> {
  const inicio = Date.now()
  while (Date.now() - inicio < config.containerTimeoutMs) {
    const resp = await fetchImpl(
      `${config.graphBase ?? GRAPH_API_BASE}/${creationId}?fields=status_code`,
      { headers: { Authorization: `Bearer ${config.accessToken}` } },
    )
    if (!resp.ok) {
      const texto = await resp.text()
      // Límite de consultas de Meta (código 4/17/32/613): esperar y seguir, no cortar la publicación.
      if (/request limit|"code":\s*(4|17|32|613)\b/i.test(texto)) {
        await sleepMs(15000)
        continue
      }
      throw new Error(`Instagram: error consultando el contenedor (${resp.status}): ${texto}`)
    }
    const data = await resp.json()
    if (data.status_code === 'FINISHED') return
    if (data.status_code === 'ERROR') {
      throw new Error(`Instagram: el contenedor de media falló: ${JSON.stringify(data)}`)
    }
    await sleepMs(8000) // cada consulta cuenta para el límite por hora de la app de Meta
  }
  throw new ContenedorPendienteError(creationId, config.containerTimeoutMs)
}

export async function publicarContenedor(
  creationId: string,
  config: InstagramConfig,
  fetchImpl: typeof fetch = fetch,
): Promise<string> {
  const resp = await fetchImpl(`${config.graphBase ?? GRAPH_API_BASE}/${config.igUserId}/media_publish`, {
    method: 'POST',
    body: new URLSearchParams({ creation_id: creationId, access_token: config.accessToken }),
  })
  if (!resp.ok) {
    throw new Error(`Instagram: error al publicar (${resp.status}): ${await resp.text()}`)
  }
  const data = await resp.json()
  return data.id as string
}

// Estado de un contenedor creado en un intento anterior. null = no sirve
// (vencido a las 24 h, con error, o la consulta falló): hay que crear otro.
export async function estadoContenedorPrevio(
  creationId: string,
  config: InstagramConfig,
  fetchImpl: typeof fetch = fetch,
): Promise<'FINISHED' | 'IN_PROGRESS' | null> {
  const resp = await fetchImpl(
    `${config.graphBase ?? GRAPH_API_BASE}/${creationId}?fields=status_code`,
    { headers: { Authorization: `Bearer ${config.accessToken}` } },
  )
  if (!resp.ok) return null
  const data = await resp.json()
  if (data.status_code === 'FINISHED') return 'FINISHED'
  if (data.status_code === 'IN_PROGRESS') return 'IN_PROGRESS'
  return null // ERROR, EXPIRED o PUBLISHED (si ya se publicó, no reusar)
}

export async function publicarReel(
  videoUrl: string,
  caption: string,
  coverUrl: string | null,
  config: InstagramConfig,
  fetchImpl: typeof fetch = fetch,
  sleepMs?: (ms: number) => Promise<void>,
  contenedorPrevio: string | null = null,
): Promise<string> {
  // Reintento después de un ContenedorPendienteError: retomar el mismo
  // contenedor en vez de subir el video de nuevo.
  if (contenedorPrevio) {
    const estado = await estadoContenedorPrevio(contenedorPrevio, config, fetchImpl)
    if (estado === 'FINISHED') return await publicarContenedor(contenedorPrevio, config, fetchImpl)
    if (estado === 'IN_PROGRESS') {
      await esperarContenedorListo(contenedorPrevio, config, fetchImpl, sleepMs)
      return await publicarContenedor(contenedorPrevio, config, fetchImpl)
    }
  }
  const creationId = await crearContenedorReel(videoUrl, caption, coverUrl, config, fetchImpl)
  await esperarContenedorListo(creationId, config, fetchImpl, sleepMs)
  return await publicarContenedor(creationId, config, fetchImpl)
}

// Historia (cuñas en vivo): media_type STORIES, sin caption ni portada
// (las historias no los usan). Mismo flujo de contenedor que el Reel.
export async function crearContenedorHistoria(
  videoUrl: string,
  config: InstagramConfig,
  fetchImpl: typeof fetch = fetch,
): Promise<string> {
  const params = new URLSearchParams({
    media_type: 'STORIES',
    video_url: videoUrl,
    access_token: config.accessToken,
  })
  const resp = await fetchImpl(`${config.graphBase ?? GRAPH_API_BASE}/${config.igUserId}/media`, {
    method: 'POST',
    body: params,
  })
  if (!resp.ok) {
    throw new Error(`Instagram: error al crear el contenedor de historia (${resp.status}): ${await resp.text()}`)
  }
  const data = await resp.json()
  return data.id as string
}

export async function publicarHistoria(
  videoUrl: string,
  config: InstagramConfig,
  fetchImpl: typeof fetch = fetch,
  sleepMs?: (ms: number) => Promise<void>,
): Promise<string> {
  const creationId = await crearContenedorHistoria(videoUrl, config, fetchImpl)
  await esperarContenedorListo(creationId, config, fetchImpl, sleepMs)
  return await publicarContenedor(creationId, config, fetchImpl)
}
