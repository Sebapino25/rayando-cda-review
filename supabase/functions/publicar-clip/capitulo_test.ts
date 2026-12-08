import { assertEquals } from 'https://deno.land/std@0.224.0/assert/mod.ts'
import { descripcionConCapitulo, descripcionEnVivo, lineaEnlace } from './capitulo.ts'

Deno.test('sin capítulo la descripción queda tal cual', () => {
  assertEquals(descripcionConCapitulo('Hola  \n', null), 'Hola  \n')
  assertEquals(descripcionConCapitulo('Hola', undefined), 'Hola')
})

Deno.test('agrega la línea y el hashtag al final', () => {
  assertEquals(
    descripcionConCapitulo('Texto del clip.', 81),
    'Texto del clip.\n\nDel capítulo 81 de Rayando el CDA\n#RECDA81',
  )
})

Deno.test('es idempotente y reemplaza un capítulo anterior', () => {
  const con80 = descripcionConCapitulo('Texto del clip.', 80)
  assertEquals(descripcionConCapitulo(con80, 80), con80)
  assertEquals(
    descripcionConCapitulo(con80, 81),
    'Texto del clip.\n\nDel capítulo 81 de Rayando el CDA\n#RECDA81',
  )
})

Deno.test('descripción vacía queda solo con el cierre', () => {
  assertEquals(descripcionConCapitulo('', 81), 'Del capítulo 81 de Rayando el CDA\n#RECDA81')
})

Deno.test('descripcionEnVivo pone el link arriba una sola vez y cambia vivo por canal', () => {
  const vivo = lineaEnlace(undefined)
  const una = descripcionEnVivo('Texto\n\nDel capítulo 86 de Rayando el CDA\n#RECDA86', vivo)
  assertEquals(una.split('\n')[0], '🔴 Míralo EN VIVO ahora: toca el logo del canal · https://www.youtube.com/@rayandoelcda/live')
  assertEquals(descripcionEnVivo(una, vivo), una)
  const canal = descripcionEnVivo(una, lineaEnlace('canal'))
  assertEquals(canal.split('\n')[0], '🔔 Suscríbete al canal: https://www.youtube.com/@rayandoelcda?sub_confirmation=1')
  assertEquals(canal.includes('/live'), false)
  assertEquals(descripcionEnVivo('', vivo), vivo)
})

Deno.test('lineaEnlace usa los links del programa (SPA)', () => {
  const urls = {
    vivo: 'https://www.youtube.com/channel/UCetzYersvsFAAeu26R7kL9g/live',
    suscribirse: 'https://www.youtube.com/channel/UCetzYersvsFAAeu26R7kL9g?sub_confirmation=1',
  }
  assertEquals(lineaEnlace(undefined, urls).endsWith('UCetzYersvsFAAeu26R7kL9g/live'), true)
  assertEquals(lineaEnlace('canal', urls).includes('@rayandoelcda'), false)
})
