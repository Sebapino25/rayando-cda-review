// Crea un encargo de «Edición por encargo» desde la app (Rayando o SPA, campo `programa`).
// Pide el PIN de publicar de cada programa (PUBLISH_PIN o SPA_PUBLISH_PIN) y comparte el límite de intentos
// de publicar-clip (tabla pin_intentos del schema del programa). Recibe multipart/form-data: programa, pin, pedido_por,
// drive_url, instruccion, formato, duracion_objetivo_seg y, opcional, audio.
// El audio va al bucket privado del programa («encargos» o «encargos-spa»); el PC lo transcribe después.
import { getSupabaseAdmin } from '../_shared/supabaseAdmin.ts'
import { enviarAlerta } from '../_shared/email.ts'
import { excedeLimite, VENTANA_MINUTOS_PIN, MAX_INTENTOS_PIN } from '../publicar-clip/pin.ts'
import { extensionAudio, programaEncargo, validarEncargo } from './validar.ts'

const corsHeaders = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Headers': 'authorization, x-client-info, apikey, content-type',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
}
const jsonHeaders = { ...corsHeaders, 'Content-Type': 'application/json' }

function responder(status: number, cuerpo: Record<string, unknown>): Response {
  return new Response(JSON.stringify(cuerpo), { status, headers: jsonHeaders })
}

Deno.serve(async (req: Request) => {
  if (req.method === 'OPTIONS') return new Response('ok', { headers: corsHeaders })
  if (req.method !== 'POST') return responder(405, { error: 'Método no permitido' })

  let form: FormData
  try {
    form = await req.formData()
  } catch {
    return responder(400, { error: 'Se espera un formulario (multipart/form-data)' })
  }

  const texto = (k: string) => {
    const v = form.get(k)
    return typeof v === 'string' ? v : undefined
  }
  const audioCampo = form.get('audio')
  const audio = audioCampo instanceof File && audioCampo.size > 0 ? audioCampo : null

  const pin = texto('pin')
  if (!pin) return responder(400, { error: 'Falta el PIN.' })

  const programa = programaEncargo(texto('programa'))
  if (!programa) return responder(400, { error: 'Programa desconocido.' })
  const supabase = getSupabaseAdmin(programa.schema)

  // --- Límite de intentos (el mismo de publicar-clip) ---
  const desde = new Date(Date.now() - VENTANA_MINUTOS_PIN * 60_000).toISOString()
  const { count: intentos, error: countError } = await supabase
    .from('pin_intentos')
    .select('*', { count: 'exact', head: true })
    .gte('creado_en', desde)
  if (countError) return responder(500, { error: `No se pudo chequear el límite de intentos: ${countError.message}` })
  if (excedeLimite(intentos ?? 0)) return responder(429, { error: 'Demasiados intentos fallidos, espera unos minutos.' })

  const pinEsperado = Deno.env.get(programa.pinEnv)
  if (!pinEsperado || pin !== pinEsperado) {
    const alcanzaLimite = (intentos ?? 0) + 1 === MAX_INTENTOS_PIN
    await supabase.from('pin_intentos').insert({})
    if (alcanzaLimite) {
      await enviarAlerta(
        `${programa.nombre}: demasiados intentos de PIN`,
        `Se alcanzó el límite de intentos de PIN (${MAX_INTENTOS_PIN} en ${VENTANA_MINUTOS_PIN} minutos) en Encargos.`,
      )
    }
    return responder(401, { error: 'PIN incorrecto' })
  }

  // --- Formulario ---
  const campos: Record<string, string | undefined> = {}
  for (const k of ['pedido_por', 'drive_url', 'instruccion', 'formato', 'duracion_objetivo_seg']) campos[k] = texto(k)
  const v = validarEncargo(campos, audio ? { size: audio.size, type: audio.type } : null)
  if (!v.ok) return responder(400, { error: v.error })

  // --- Audio al bucket privado ---
  let audioPath: string | null = null
  if (audio) {
    audioPath = `instrucciones/${crypto.randomUUID()}.${extensionAudio(audio.type)}`
    const { error: subidaError } = await supabase.storage
      .from(programa.bucketAudio)
      .upload(audioPath, audio, { contentType: audio.type, upsert: false })
    if (subidaError) return responder(500, { error: `No se pudo guardar el audio: ${subidaError.message}` })
  }

  const { data, error } = await supabase
    .from('encargos')
    .insert({ ...v.encargo, instruccion_audio_path: audioPath })
    .select('id')
    .single()
  if (error) return responder(500, { error: `No se pudo crear el encargo: ${error.message}` })

  return responder(200, { ok: true, id: data.id })
})
