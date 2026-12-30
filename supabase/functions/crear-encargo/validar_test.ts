import { assertEquals } from 'https://deno.land/std@0.224.0/assert/mod.ts'
import { esCarpetaDrive, extensionAudio, programaEncargo, validarEncargo } from './validar.ts'

const CARPETA = 'https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz_0123'

Deno.test('acepta carpetas de Drive y rechaza otros links', () => {
  assertEquals(esCarpetaDrive(CARPETA), true)
  assertEquals(esCarpetaDrive('https://drive.google.com/drive/u/1/folders/abc_DEF-1'), true)
  assertEquals(esCarpetaDrive('https://drive.google.com/open?id=abc123'), true)
  assertEquals(esCarpetaDrive('https://drive.google.com/file/d/abc/view'), false)
  assertEquals(esCarpetaDrive('https://evil.com/?https://drive.google.com/drive/folders/x'), false)
})

Deno.test('encargo con texto queda listo para insertar', () => {
  const r = validarEncargo({ pedido_por: ' René ', drive_url: CARPETA, instruccion: 'Previa de la U' }, null)
  assertEquals(r, {
    ok: true,
    encargo: {
      pedido_por: 'René',
      drive_url: CARPETA,
      instruccion: 'Previa de la U',
      formato: 'vertical',
      duracion_objetivo_seg: 60,
    },
  })
})

Deno.test('basta el audio, sin texto', () => {
  const r = validarEncargo({ pedido_por: 'Cristián', drive_url: CARPETA }, { size: 300_000, type: 'audio/webm' })
  assertEquals(r.ok, true)
})

Deno.test('sin texto ni audio, o con datos raros, se rechaza', () => {
  assertEquals(validarEncargo({ pedido_por: 'Samuel', drive_url: CARPETA, instruccion: '  ' }, null).ok, false)
  assertEquals(validarEncargo({ pedido_por: '', drive_url: CARPETA, instruccion: 'x' }, null).ok, false)
  assertEquals(validarEncargo({ pedido_por: 'a', drive_url: CARPETA, instruccion: 'x', formato: 'cuadrado' }, null).ok, false)
  assertEquals(validarEncargo({ pedido_por: 'a', drive_url: CARPETA, instruccion: 'x', duracion_objetivo_seg: '45' }, null).ok, false)
  assertEquals(validarEncargo({ pedido_por: 'a', drive_url: CARPETA }, { size: 50 * 1024 * 1024, type: 'audio/webm' }).ok, false)
  assertEquals(validarEncargo({ pedido_por: 'a', drive_url: CARPETA }, { size: 100, type: 'video/mp4' }).ok, false)
})

Deno.test('extensión del audio según el tipo', () => {
  assertEquals(extensionAudio('audio/webm;codecs=opus'), 'webm')
  assertEquals(extensionAudio('audio/mp4'), 'm4a')
})

Deno.test('cada programa con su schema, PIN y bucket', () => {
  assertEquals(programaEncargo(undefined)?.schema, 'rayando_cda')
  assertEquals(programaEncargo('recda')?.pinEnv, 'PUBLISH_PIN')
  const spa = programaEncargo('spa')
  assertEquals([spa?.schema, spa?.pinEnv, spa?.bucketAudio], ['siempre_pasa_algo', 'SPA_PUBLISH_PIN', 'encargos-spa'])
  assertEquals(programaEncargo('otro'), null)
})

Deno.test('hasta 10 minutos, vertical u horizontal', () => {
  const base = { pedido_por: 'Cristián', drive_url: 'https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz_0123', instruccion: 'x' }
  assertEquals(validarEncargo({ ...base, duracion_objetivo_seg: '180' }, null).ok, true)
  assertEquals(validarEncargo({ ...base, duracion_objetivo_seg: '600' }, null).ok, true)
  assertEquals(validarEncargo({ ...base, duracion_objetivo_seg: '900' }, null).ok, false)
  assertEquals(validarEncargo({ ...base, formato: 'horizontal' }, null).ok, true)
})
