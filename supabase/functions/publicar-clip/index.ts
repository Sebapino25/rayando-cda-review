import { getSupabaseAdmin } from '../_shared/supabaseAdmin.ts'
import { enviarAlerta } from '../_shared/email.ts'
import { excedeLimite, VENTANA_MINUTOS_PIN, MAX_INTENTOS_PIN } from './pin.ts'
import { obtenerAccessTokenYoutube, publicarYoutube } from './youtube.ts'
import { descripcionConCapitulo, descripcionEnVivo, lineaEnlace } from './capitulo.ts'
import { ContenedorPendienteError, publicarHistoria, publicarReel } from './instagram.ts'
import { publicarTiktok, obtenerCreatorInfoParaUI, consultarEstadoPublicacion, TikTokPostOpciones } from './tiktok.ts'
import { publicarReelFacebook } from './facebook.ts'
import { configPrograma, normalizarPrograma, secretosFaltantes } from './programa.ts'

const CLAIM_EXPIRA_MINUTOS = 10

// CORS: la función se llama desde el navegador (app React) vía
// supabase.functions.invoke(), que dispara un preflight OPTIONS porque
// manda Authorization + Content-Type: application/json entre orígenes
// distintos. Sin estos headers en TODAS las respuestas (incluidas las de
// error), el navegador bloquea la request antes de que llegue al handler.
const corsHeaders = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Headers': 'authorization, x-client-info, apikey, content-type',
  'Access-Control-Allow-Methods': 'POST, OPTIONS',
}
const jsonHeaders = { ...corsHeaders, 'Content-Type': 'application/json' }

// Lo que manda la pantalla de TikTok de la app (snake_case, tal cual el JSON).
interface TikTokClientPayload {
  privacy_level?: string
  disable_comment?: boolean
  disable_duet?: boolean
  disable_stitch?: boolean
  brand_content_toggle?: boolean
  brand_organic_toggle?: boolean
  caption?: string
}

function tiktokAuditoriaAprobada(): boolean {
  return Deno.env.get('TIKTOK_AUDITORIA_APROBADA') === 'true'
}

Deno.serve(async (req: Request) => {
  if (req.method === 'OPTIONS') {
    return new Response('ok', { headers: corsHeaders })
  }

  if (req.method !== 'POST') {
    return new Response(JSON.stringify({ error: 'Método no permitido' }), { status: 405, headers: jsonHeaders })
  }

  let body: {
    clip_id?: string
    pin?: string
    dry_run?: boolean
    action?: string
    tiktok?: TikTokClientPayload | null
    publish_id?: string
    programa?: string
    modo?: string
    cta?: string
    instagram_manual?: boolean
  }
  try {
    body = await req.json()
  } catch {
    return new Response(JSON.stringify({ error: 'Body inválido, se espera JSON' }), { status: 400, headers: jsonHeaders })
  }

  // Programa: la app manda "spa" desde ?p=spa; sin campo es Recda, igual
  // que siempre. Define schema, PIN, secretos y redes (ver programa.ts).
  const programaId = normalizarPrograma(body.programa)
  if (!programaId) {
    return new Response(JSON.stringify({ error: `Programa desconocido: ${body.programa}` }), {
      status: 400,
      headers: jsonHeaders,
    })
  }
  const programa = configPrograma(programaId)
  const supabase = getSupabaseAdmin(programa.schema)

  // --- Datos para la pantalla de publicación de TikTok de la app ---
  // No pide PIN ni reclama la fila: solo lee creator_info de TikTok para que
  // la app pueda mostrar el selector de privacidad, los toggles y la cuenta.
  // Las Content Sharing Guidelines de TikTok exigen que estas opciones salgan
  // de creator_info en vivo, no hardcodeadas.
  if (body.action === 'tiktok_creator_info') {
    if (!programa.tiktokPermitido || Deno.env.get('PUBLICAR_TIKTOK') !== 'true') {
      return new Response(JSON.stringify({ ok: true, habilitado: false }), { status: 200, headers: jsonHeaders })
    }
    const { data: tokenRow, error: tokenError } = await supabase
      .from('tiktok_token')
      .select('access_token')
      .eq('id', true)
      .maybeSingle()
    if (tokenError || !tokenRow) {
      return new Response(
        JSON.stringify({ ok: false, error: 'No hay token de TikTok guardado — revisar refrescar-token-tiktok.' }),
        { status: 200, headers: jsonHeaders },
      )
    }
    try {
      const info = await obtenerCreatorInfoParaUI(
        { accessToken: tokenRow.access_token },
        tiktokAuditoriaAprobada(),
      )
      return new Response(
        JSON.stringify({
          ok: true,
          habilitado: true,
          auditoria_aprobada: info.auditoriaAprobada,
          data: {
            creator_nickname: info.creatorNickname,
            creator_username: info.creatorUsername,
            creator_avatar_url: info.creatorAvatarUrl,
            privacy_level_options: info.privacyLevelOptions,
            comment_disabled: info.commentDisabled,
            duet_disabled: info.duetDisabled,
            stitch_disabled: info.stitchDisabled,
            max_video_post_duration_sec: info.maxVideoPostDurationSec,
          },
        }),
        { status: 200, headers: jsonHeaders },
      )
    } catch (e) {
      return new Response(
        JSON.stringify({ ok: false, error: e instanceof Error ? e.message : String(e) }),
        { status: 200, headers: jsonHeaders },
      )
    }
  }

  // --- Estado real de una publicación ya iniciada en TikTok ---
  // La app hace polling acá después de publicar (ver TikTokStatusBadge.jsx)
  // para saber cuándo terminó de procesarse (o si falló), tal como exige el
  // punto 5.e de las Content Sharing Guidelines. No pide PIN: es una lectura,
  // no una acción sobre la cuenta.
  if (body.action === 'tiktok_publish_status') {
    if (!programa.tiktokPermitido) {
      return new Response(JSON.stringify({ ok: false, error: 'TikTok no está habilitado para este programa.' }), {
        status: 200,
        headers: jsonHeaders,
      })
    }
    const publishId = body.publish_id
    if (!publishId) {
      return new Response(JSON.stringify({ error: 'Falta publish_id' }), { status: 400, headers: jsonHeaders })
    }
    const { data: tokenRow, error: tokenError } = await supabase
      .from('tiktok_token')
      .select('access_token')
      .eq('id', true)
      .maybeSingle()
    if (tokenError || !tokenRow) {
      return new Response(
        JSON.stringify({ ok: false, error: 'No hay token de TikTok guardado — revisar refrescar-token-tiktok.' }),
        { status: 200, headers: jsonHeaders },
      )
    }
    try {
      const estado = await consultarEstadoPublicacion(publishId, { accessToken: tokenRow.access_token })
      return new Response(
        JSON.stringify({ ok: true, status: estado.status, fail_reason: estado.failReason }),
        { status: 200, headers: jsonHeaders },
      )
    } catch (e) {
      return new Response(
        JSON.stringify({ ok: false, error: e instanceof Error ? e.message : String(e) }),
        { status: 200, headers: jsonHeaders },
      )
    }
  }

  const { clip_id: clipId, pin, dry_run: dryRun = false } = body
  if (!clipId || !pin) {
    return new Response(JSON.stringify({ error: 'Faltan clip_id y/o pin' }), { status: 400, headers: jsonHeaders })
  }

  // --- Rate limit de intentos fallidos de PIN ---
  const desde = new Date(Date.now() - VENTANA_MINUTOS_PIN * 60_000).toISOString()
  const { count: intentosRecientes, error: countError } = await supabase
    .from('pin_intentos')
    .select('*', { count: 'exact', head: true })
    .gte('creado_en', desde)
  if (countError) {
    return new Response(
      JSON.stringify({ error: `No se pudo chequear el límite de intentos: ${countError.message}` }),
      { status: 500, headers: jsonHeaders },
    )
  }
  if (excedeLimite(intentosRecientes ?? 0)) {
    // La alerta NO se manda acá: mientras se está bloqueado por este 429 no
    // se llega nunca al insert de pin_intentos, así que intentosRecientes
    // queda congelado y este bloque se ejecutaría en cada request del
    // bloqueo (o ninguna, si varias requests concurrentes empujan el
    // conteo de un salto por encima del umbral). La alerta se manda una
    // sola vez, en el momento exacto en que el insert cruza el umbral —
    // ver más abajo, en la rama de PIN incorrecto.
    return new Response(JSON.stringify({ error: 'Demasiados intentos fallidos, esperá unos minutos.' }), {
      status: 429,
      headers: jsonHeaders,
    })
  }

  // --- Validar PIN ---
  const pinEsperado = programa.pin
  if (!pinEsperado || pin !== pinEsperado) {
    // Se manda la alerta solo en el insert que empuja el conteo al umbral
    // por primera vez: una vez alcanzado, todas las requests siguientes se
    // frenan en el 429 de arriba antes de llegar a este insert, así que
    // esto ocurre a lo sumo una vez por breach (salvo carreras en paralelo,
    // que son un caso raro y acotado, no el spam sin límite del bug original).
    const alcanzaLimite = (intentosRecientes ?? 0) + 1 === MAX_INTENTOS_PIN
    await supabase.from('pin_intentos').insert({})
    if (alcanzaLimite) {
      await enviarAlerta(
        `${programa.nombre}: demasiados intentos de PIN`,
        `Se alcanzó el límite de intentos de PIN (${MAX_INTENTOS_PIN} en los últimos ${VENTANA_MINUTOS_PIN} minutos). Alguien podría estar intentando adivinarlo.`,
      )
    }
    return new Response(JSON.stringify({ error: 'PIN incorrecto' }), { status: 401, headers: jsonHeaders })
  }

  // --- Secretos de las redes prendidas: revisar ANTES de reclamar ---
  const faltan = secretosFaltantes(programa)
  if (faltan.length > 0) {
    return new Response(
      JSON.stringify({ error: `Faltan secretos en Supabase para ${programa.nombre}: ${faltan.join(', ')}` }),
      { status: 500, headers: jsonHeaders },
    )
  }

  // --- Reclamar la fila de forma atómica (evita duplicados por doble click) ---
  const expiraAntes = new Date(Date.now() - CLAIM_EXPIRA_MINUTOS * 60_000).toISOString()
  const { data: reclamada, error: claimError } = await supabase
    .from('clips')
    .update({ publicando_en: new Date().toISOString() })
    .eq('id', clipId)
    .eq('estado', 'aprobado')
    .eq('publicado', false)
    .or(`publicando_en.is.null,publicando_en.lt.${expiraAntes}`)
    .select()
    .maybeSingle()

  if (claimError) {
    return new Response(JSON.stringify({ error: `No se pudo reclamar el clip: ${claimError.message}` }), {
      status: 500,
      headers: jsonHeaders,
    })
  }
  if (!reclamada) {
    return new Response(
      JSON.stringify({ error: 'El clip ya se está publicando, ya se publicó, o no está en estado aprobado.' }),
      { status: 409, headers: jsonHeaders },
    )
  }

  if (!reclamada.video_url) {
    await supabase.from('clips').update({ publicando_en: null }).eq('id', clipId)
    return new Response(
      JSON.stringify({
        error: 'Falta video_url en este clip (es anterior a este subsistema) — re-procesar el clip o subir el video a Storage a mano.',
      }),
      { status: 422, headers: jsonHeaders },
    )
  }

  if (dryRun) {
    await supabase.from('clips').update({ publicando_en: null }).eq('id', clipId)
    return new Response(
      JSON.stringify({
        dry_run: true,
        clip: reclamada,
        mensaje: 'Dry-run OK: PIN válido, clip reclamable, video_url presente. No se publicó nada real.',
      }),
      { status: 200, headers: jsonHeaders },
    )
  }

  // modo 'historia' (cuñas en vivo): YouTube pasa a público como Short y en
  // Instagram va como historia, no como Reel. Facebook y TikTok no corren.
  const modoHistoria = body.modo === 'historia'
  // Clips del estadio (pipeline/estadio.py): no pasan por YouTube (cuota de ~6 subidas al
  // día por canal). Sin youtube_video_id se publican solo en Instagram y Facebook.
  const sinYoutubeEstadio = (reclamada.razon ?? '').startsWith('[ESTADIO]') && !reclamada.youtube_video_id
  const publicarYoutubeFlag = programa.youtube.activo && !sinYoutubeEstadio
  // instagram_manual (cuñas en vivo): la API de Instagram no deja poner el sticker de
  // enlace, así que la historia la sube la persona desde la app (compartir -> Instagram)
  // con el link copiado. Aquí solo se marca, para que un reintento no la duplique.
  const instagramManual = modoHistoria && body.instagram_manual === true
  const publicarInstagramFlag = programa.instagram.activo && !instagramManual
  const publicarFacebookFlag = programa.facebook.activo && !modoHistoria
  const publicarTiktokFlag = programa.tiktokPermitido && Deno.env.get('PUBLICAR_TIKTOK') === 'true' && !modoHistoria

  const errores: string[] = []
  let instagramPendiente = false
  const actualizacion: Record<string, unknown> = {}
  if (instagramManual && !reclamada.instagram_media_id) actualizacion.instagram_media_id = 'historia-manual'

  if (publicarYoutubeFlag) {
    try {
      const accessToken = await obtenerAccessTokenYoutube({
        clientId: programa.youtube.clientId!,
        clientSecret: programa.youtube.clientSecret!,
        refreshToken: programa.youtube.refreshToken!,
      })
      let descripcion = programa.usaCapitulo
        ? descripcionConCapitulo(reclamada.youtube_descripcion || '', reclamada.capitulo)
        : reclamada.youtube_descripcion || ''
      if (modoHistoria && programa.enVivoUrl) {
        descripcion = descripcionEnVivo(
          descripcion,
          lineaEnlace(body.cta, { vivo: programa.enVivoUrl, suscribirse: programa.suscribirseUrl ?? programa.enVivoUrl }),
        )
      }
      await publicarYoutube(
        reclamada.youtube_video_id,
        reclamada.youtube_titulo || reclamada.titulo || '',
        descripcion,
        accessToken,
      )
    } catch (e) {
      errores.push(`YouTube: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  // Facebook va antes que Instagram: son tres llamadas rápidas (Facebook baja
  // el mp4 por su cuenta), mientras que Instagram puede esperar casi 2 min a
  // que el Reel quede procesado. facebook_video_id evita duplicar el Reel en
  // la página si se reintenta después de un error en otra red.
  if (publicarFacebookFlag && !reclamada.facebook_video_id) {
    try {
      const videoIdFacebook = await publicarReelFacebook(reclamada.video_url, reclamada.copy_instagram || '', {
        pageId: programa.facebook.pageId!,
        pageToken: programa.facebook.pageToken!,
      })
      actualizacion.facebook_video_id = videoIdFacebook
    } catch (e) {
      errores.push(`Facebook: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  if (publicarInstagramFlag && !reclamada.instagram_media_id) {
    try {
      let tokenInstagram: string
      if (programa.instagram.origenToken === 'secreto') {
        tokenInstagram = programa.instagram.tokenFijo!
      } else {
        const { data: tokenRow, error: tokenError } = await supabase
          .from('instagram_token')
          .select('access_token')
          .eq('id', true)
          .maybeSingle()
        if (tokenError || !tokenRow) {
          throw new Error('No hay token de Instagram guardado — revisar refrescar-token-instagram.')
        }
        tokenInstagram = tokenRow.access_token
      }
      const configIg = {
        igUserId: programa.instagram.igUserId!,
        accessToken: tokenInstagram,
        graphBase: programa.instagram.graphBase,
        containerTimeoutMs: programa.instagram.containerTimeoutMs,
      }
      const mediaId = modoHistoria ? await publicarHistoria(reclamada.video_url, configIg) : await publicarReel(
        reclamada.video_url,
        reclamada.copy_instagram || '',
        reclamada.portada_url ?? null,
        {
          igUserId: programa.instagram.igUserId!,
          accessToken: tokenInstagram,
          graphBase: programa.instagram.graphBase,
          // Instagram no deja FINISHED un Reel al toque: tiene que procesar el
          // video primero, y a veces tarda más de 60s (caso real 2026-08-05:
          // un contenedor tardó ~65s y esto lo cortaba antes de tiempo, aunque
          // el video terminaba bien). 120s dejan margen real sin acercarse al
          // límite duro de la plataforma: Supabase corta la función a los 150s
          // si no responde nada (Request idle timeout), y todavía falta lugar
          // en ese presupuesto para YouTube/TikTok en el mismo request.
          // (SPA: 110 s, porque Facebook ya usó parte del presupuesto.)
          containerTimeoutMs: programa.instagram.containerTimeoutMs,
        },
        undefined,
        undefined,
        reclamada.instagram_contenedor_id ?? null,
      )
      actualizacion.instagram_media_id = mediaId
      actualizacion.instagram_contenedor_id = null
    } catch (e) {
      if (e instanceof ContenedorPendienteError) {
        // Instagram sigue procesando: guardar el contenedor para retomarlo
        // en el próximo intento (no se sube el video de nuevo ni se duplica).
        actualizacion.instagram_contenedor_id = e.creationId
        instagramPendiente = true
        errores.push(
          'Instagram todavía está procesando el video (lo demás ya quedó). Vuelve a apretar «Publicar en redes» en 1 o 2 minutos: retoma el mismo video y no se duplica.',
        )
      } else {
        errores.push(`Instagram: ${e instanceof Error ? e.message : String(e)}`)
      }
    }
  }

  // TikTok es opt-in por clip: solo se publica si el flag maestro está prendido
  // Y la persona configuró la publicación a TikTok en la pantalla de la app
  // (body.tiktok). Sin body.tiktok se saltea en silencio — no es un error.
  if (publicarTiktokFlag && body.tiktok) {
    try {
      // El access token de TikTok vence a las 24hs (a diferencia del de
      // Instagram, que dura 60 días) — no alcanza con un secret estático,
      // se lee de rayando_cda.tiktok_token, que refrescar-token-tiktok
      // mantiene al día.
      const { data: tiktokTokenRow, error: tiktokTokenError } = await supabase
        .from('tiktok_token')
        .select('access_token')
        .eq('id', true)
        .maybeSingle()
      if (tiktokTokenError || !tiktokTokenRow) {
        throw new Error('No hay token de TikTok guardado — revisar refrescar-token-tiktok.')
      }
      const tk = body.tiktok
      if (!tk.privacy_level) {
        throw new Error('Falta privacy_level en la configuración de TikTok.')
      }
      const opciones: TikTokPostOpciones = {
        title: tk.caption ?? reclamada.copy_tiktok ?? '',
        privacyLevel: tk.privacy_level,
        disableComment: Boolean(tk.disable_comment),
        disableDuet: Boolean(tk.disable_duet),
        disableStitch: Boolean(tk.disable_stitch),
        brandContentToggle: Boolean(tk.brand_content_toggle),
        brandOrganicToggle: Boolean(tk.brand_organic_toggle),
        auditoriaAprobada: tiktokAuditoriaAprobada(),
      }
      // timestamp_inicio/timestamp_fin son los cortes del clip sobre el video
      // original (ver pipeline/publicar.py) — su diferencia es la duración
      // real del archivo que se está por subir.
      const duracionSeg = Number(reclamada.timestamp_fin) - Number(reclamada.timestamp_inicio)
      if (!Number.isFinite(duracionSeg) || duracionSeg <= 0) {
        // No confiar en el chequeo de duración de publicarTiktok si no hay con
        // qué compararlo: sin esto, un timestamp_inicio/fin faltante daría
        // NaN y el chequeo del punto 1.c se saltearía en silencio.
        throw new Error(
          `No se pudo calcular la duración del clip (timestamp_inicio=${reclamada.timestamp_inicio}, timestamp_fin=${reclamada.timestamp_fin}) — no se puede validar contra el máximo de TikTok.`,
        )
      }
      const publishId = await publicarTiktok(
        reclamada.video_url,
        { accessToken: tiktokTokenRow.access_token },
        opciones,
        duracionSeg,
      )
      actualizacion.tiktok_publish_id = publishId
    } catch (e) {
      errores.push(`TikTok: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  if (errores.length > 0) {
    await supabase.from('clips').update({ ...actualizacion, publicando_en: null }).eq('id', clipId)
    // Si lo único pendiente es Instagram procesando, no es una falla: sin correo de alerta.
    if (!(instagramPendiente && errores.length === 1)) {
      await enviarAlerta(`${programa.nombre}: falló la publicación de un clip (${clipId})`, errores.join('\n'))
    }
    return new Response(JSON.stringify({ error: errores.join(' | '), instagram_pendiente: instagramPendiente }), {
      status: 502,
      headers: jsonHeaders,
    })
  }

  const { data: publicado, error: finalError } = await supabase
    .from('clips')
    .update({ ...actualizacion, publicado: true, publicado_en: new Date().toISOString(), publicando_en: null })
    .eq('id', clipId)
    .select()
    .single()

  if (finalError) {
    await enviarAlerta(
      `${programa.nombre}: clip ${clipId} se publicó pero no se pudo marcar publicado=true`,
      finalError.message,
    )
    return new Response(
      JSON.stringify({ error: `Se publicó pero no se pudo actualizar el registro: ${finalError.message}` }),
      { status: 500, headers: jsonHeaders },
    )
  }

  // Antes acá se borraba el vertical.mp4 de Storage apenas se publicaba, para
  // que el bucket clips-video no creciera sin límite. Se dejó de hacer: TikTok
  // sigue sin publicar por API (auditoría de Direct Post pendiente, ver
  // pipeline/README.md) y hay que subir cada clip a mano, cosa que a veces se
  // hace después de "Publicar en redes". Si el video se borra en este punto,
  // el botón "Descargar clip" de la pestaña "Publicados" queda con un link
  // roto. Ahora el video se conserva hasta que alguien toque "Eliminar" en el
  // clip publicado (ese botón ya limpia el archivo de Storage, ver
  // handleDelete en app/src/App.jsx).

  return new Response(JSON.stringify({ ok: true, clip: publicado }), { status: 200, headers: jsonHeaders })
})
