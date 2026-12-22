import { publicarReel, ContenedorPendienteError } from './instagram.ts'
const cfg = { igUserId: 'u', accessToken: 't', containerTimeoutMs: 50, graphBase: 'https://g' }
const nada = async () => {}
function fake(estados: string[], log: string[]) {
  return (async (url: string, init?: RequestInit) => {
    log.push(`${init?.method ?? 'GET'} ${url}`)
    if (url.endsWith('/media')) return new Response(JSON.stringify({ id: 'NUEVO' }))
    if (url.endsWith('/media_publish')) return new Response(JSON.stringify({ id: 'MEDIA' }))
    return new Response(JSON.stringify({ status_code: estados.shift() ?? 'IN_PROGRESS' }))
  }) as typeof fetch
}
Deno.test('timeout lanza ContenedorPendienteError con id', async () => {
  try { await publicarReel('v','c',null,cfg,fake([],[]),nada); throw new Error('no') }
  catch (e) { if (!(e instanceof ContenedorPendienteError) || e.creationId !== 'NUEVO') throw e }
})
Deno.test('contenedor previo FINISHED: publica sin crear otro', async () => {
  const log: string[] = []
  const id = await publicarReel('v','c',null,cfg,fake(['FINISHED'],log),nada,'VIEJO')
  if (id !== 'MEDIA' || log.some(l => l.endsWith('/media'))) throw new Error(log.join('\n'))
  if (!log.some(l => l.includes('creation') || l.includes('media_publish'))) throw new Error('sin publish')
})
Deno.test('contenedor previo EXPIRED: crea uno nuevo', async () => {
  const log: string[] = []
  const id = await publicarReel('v','c',null,cfg,fake(['EXPIRED','FINISHED'],log),nada,'VIEJO')
  if (id !== 'MEDIA' || !log.some(l => l.endsWith('/media'))) throw new Error(log.join('\n'))
})
