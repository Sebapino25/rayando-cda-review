// Línea "Del capítulo N de Rayando el CDA" + hashtag #RECDA<N> en la
// descripción de YouTube. Misma lógica que descripcion_con_capitulo en
// pipeline/publicar.py (y mismos textos que config.CAPITULO_*): al pasar el
// video a público la descripción se reescribe con la de la app, así que hay
// que volver a ponerlas. Sin capítulo, la descripción queda tal cual.
// Idempotente: quita una línea/hashtag de capítulo previo antes de agregar.
const LINEA_RE = /^[ \t]*Del capítulo \d+ de Rayando el CDA[ \t]*$/gm
const HASHTAG_RE = /[ \t]*#RECDA\d+\b/g

export function descripcionConCapitulo(descripcion: string, capitulo: number | null | undefined): string {
  if (capitulo === null || capitulo === undefined) return descripcion
  const limpia = (descripcion || '')
    .replace(LINEA_RE, '')
    .replace(HASHTAG_RE, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
  const cierre = `Del capítulo ${capitulo} de Rayando el CDA\n#RECDA${capitulo}`
  return limpia ? `${limpia}\n\n${cierre}` : cierre
}

// Cuñas en vivo (modo historia): el link va en la primera línea, que es la que se
// ve sin abrir la descripción. En el programa, al vivo; en la previa (cta 'canal'),
// a suscribirse. Idempotente: quita una línea de enlace previa.
export const EN_VIVO_URL = 'https://www.youtube.com/@rayandoelcda/live'
export const SUSCRIBIRSE_URL = 'https://www.youtube.com/@rayandoelcda?sub_confirmation=1'
const PREFIJOS_ENLACE = ['🔴 Míralo EN VIVO', '🔔 Suscríbete al canal']

// YouTube no deja clickear links en Shorts (ni descripción ni comentarios). Mientras el
// canal transmite, su logo en el Short muestra el anillo «EN VIVO» y lleva directo al
// vivo: por eso la línea invita a tocar el logo y deja el link escrito de respaldo.
export function lineaEnlace(
  cta: string | undefined,
  urls: { vivo: string; suscribirse: string } = { vivo: EN_VIVO_URL, suscribirse: SUSCRIBIRSE_URL },
): string {
  return cta === 'canal'
    ? `🔔 Suscríbete al canal: ${urls.suscribirse}`
    : `🔴 Míralo EN VIVO ahora: toca el logo del canal · ${urls.vivo}`
}

export function descripcionEnVivo(descripcion: string, linea: string): string {
  const resto = (descripcion || '')
    .split('\n')
    .filter((l) => !PREFIJOS_ENLACE.some((p) => l.startsWith(p)))
    .join('\n')
    .trim()
  return resto ? `${linea}\n\n${resto}` : linea
}
