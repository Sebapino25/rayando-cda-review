import { useEffect, useState, useCallback, useRef } from 'react'
import { ClockCounterClockwise, ListChecks, ArrowsClockwise, SpinnerGap, Question, CheckCircle, Archive, FilmSlate } from '@phosphor-icons/react'
import EncargosTab from './components/EncargosTab'
import { supabase } from './lib/supabaseClient'
import { PROGRAMA } from './lib/programa'
import { ORDER_COLUMN, RESERVA_DIAS } from './lib/constants'
import { getReviewerName, setReviewerName } from './lib/reviewer'
import ReviewerGate from './components/ReviewerGate'
import ClipCard from './components/ClipCard'
import HistoryCard from './components/HistoryCard'
import CunaVivoCard from './components/CunaVivoCard'
import CompartirHistoriaCard from './components/CompartirHistoriaCard'
import { esCunaVivo, leerPorCompartir, guardarPorCompartir } from './lib/cunaVivo'
import CapituloFiltro from './components/CapituloFiltro'
import { TODOS, filtrarPorCapitulo } from './lib/capitulo'

const FECHA_SEMANA = /^\d{4}-\d{2}-\d{2}$/

// "Programa vigente" = el MAX(semana) que sea una fecha real. `semana` es
// texto libre en la tabla (hay filas de prueba tipo 'qa-fixture'), por eso
// se traen varias y se descarta lo que no parsea. Todo lo que tenga una
// `semana` anterior a esta es de un programa pasado.
async function fetchProgramaVigente() {
  const { data } = await supabase
    .from('clips')
    .select('semana')
    .order('semana', { ascending: false })
    .limit(50)
  return (data ?? []).find((r) => FECHA_SEMANA.test(r.semana ?? ''))?.semana ?? null
}

// Cuñas en vivo: la pestaña Pendientes se refresca sola y avisa con sonido y
// vibración cuando llega una nueva, para aprobar durante el programa.
const REFRESCO_VIVO_MS = 30_000

function avisarCunaNueva() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext
    const ctx = new Ctx()
    for (const [i, f] of [880, 1320].entries()) {
      const osc = ctx.createOscillator()
      const gain = ctx.createGain()
      osc.frequency.value = f
      gain.gain.value = 0.2
      osc.connect(gain).connect(ctx.destination)
      osc.start(ctx.currentTime + i * 0.18)
      osc.stop(ctx.currentTime + i * 0.18 + 0.15)
    }
  } catch {
    // sin audio (el navegador lo bloquea hasta que se toca la página)
  }
  navigator.vibrate?.([200, 100, 200])
}

const EDITABLE_FIELDS = [
  'copy_instagram',
  'copy_tiktok',
  'youtube_titulo',
  'youtube_descripcion',
  'comentarios_video',
  'transcripcion',
]

function App() {
  const [reviewer, setReviewer] = useState(() => getReviewerName())
  const [tab, setTab] = useState('pendientes')
  const [capituloFiltro, setCapituloFiltro] = useState(TODOS)
  const [pendingClips, setPendingClips] = useState([])
  const [historyClips, setHistoryClips] = useState([])
  const [reservaClips, setReservaClips] = useState([])
  const [publishedClips, setPublishedClips] = useState([])
  const [encargosPendientes, setEncargosPendientes] = useState(0)
  // Cuñas ya publicadas en YouTube cuya historia de Instagram (con enlace) falta
  // compartir a mano. Se guarda en sessionStorage: al volver de Instagram el
  // navegador puede recargar la página.
  const [porCompartir, setPorCompartir] = useState(leerPorCompartir)
  useEffect(() => guardarPorCompartir(porCompartir), [porCompartir])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const vivoVistos = useRef(null)

  const loadPending = useCallback(async ({ silencioso = false } = {}) => {
    if (!silencioso) setLoading(true)
    setError('')
    const vigente = await fetchProgramaVigente()
    let query = supabase.from('clips').select('*').eq('estado', 'pendiente')
    // Solo el programa vigente: los pendientes de programas anteriores los
    // borra la limpieza automática (nadie los aprobó a tiempo).
    if (vigente) query = query.eq('semana', vigente)
    const { data, error: fetchError } = await query.order(ORDER_COLUMN, { ascending: false })
    if (fetchError) {
      setError(fetchError.message)
    } else {
      const lista = data ?? []
      const vivos = lista.filter(esCunaVivo).map((c) => c.id)
      if (vivoVistos.current && vivos.some((id) => !vivoVistos.current.has(id))) avisarCunaNueva()
      vivoVistos.current = new Set([...(vivoVistos.current ?? []), ...vivos])
      setPendingClips(lista)
    }
    setLoading(false)
  }, [])

  const loadHistory = useCallback(async () => {
    setLoading(true)
    setError('')
    const vigente = await fetchProgramaVigente()
    // "Por publicar" = solo la semana en curso: aprobados y rechazados del
    // programa vigente, más cualquier corrección de video pendiente (esa no
    // caduca — necesita atención igual). Los aprobados de programas
    // anteriores viven en "Antiguas".
    let query = supabase.from('clips').select('*').eq('publicado', false)
    if (vigente) {
      query = query.or(
        `and(estado.in.(aprobado,rechazado),semana.eq.${vigente}),estado.eq.correccion_video`,
      )
    } else {
      query = query.in('estado', ['aprobado', 'correccion_video', 'rechazado'])
    }
    const { data, error: fetchError } = await query.order('revisado_en', { ascending: false })
    if (fetchError) {
      setError(fetchError.message)
    } else {
      setHistoryClips(data ?? [])
    }
    setLoading(false)
  }, [])

  const loadReserva = useCallback(async () => {
    setLoading(true)
    setError('')
    const vigente = await fetchProgramaVigente()
    if (!vigente) {
      setReservaClips([])
      setLoading(false)
      return
    }
    // Reserva: aprobados sin publicar de programas anteriores. La limpieza
    // automática los borra cuando su `semana` pasa los 30 días.
    const { data, error: fetchError } = await supabase
      .from('clips')
      .select('*')
      .eq('estado', 'aprobado')
      .eq('publicado', false)
      .lt('semana', vigente)
      .order('semana', { ascending: false })
    if (fetchError) {
      setError(fetchError.message)
    } else {
      setReservaClips(data ?? [])
    }
    setLoading(false)
  }, [])

  const loadPublished = useCallback(async () => {
    setLoading(true)
    setError('')
    const { data, error: fetchError } = await supabase
      .from('clips')
      .select('*')
      .eq('publicado', true)
      .order('publicado_en', { ascending: false })
    if (fetchError) {
      setError(fetchError.message)
    } else {
      setPublishedClips(data ?? [])
    }
    setLoading(false)
  }, [])

  useEffect(() => {
    if (!reviewer) return
    setCapituloFiltro(TODOS)
    if (tab === 'pendientes') loadPending()
    else if (tab === 'historial') loadHistory()
    else if (tab === 'reserva') loadReserva()
    else if (tab === 'encargos') {
      // La pestaña de encargos carga lo suyo (EncargosTab).
      setError('')
      setLoading(false)
    } else loadPublished()
  }, [reviewer, tab, loadPending, loadHistory, loadReserva, loadPublished])

  useEffect(() => {
    if (!reviewer || tab !== 'pendientes') return
    const id = setInterval(() => {
      if (document.visibilityState === 'visible') loadPending({ silencioso: true })
    }, REFRESCO_VIVO_MS)
    return () => clearInterval(id)
  }, [reviewer, tab, loadPending])

  function handleReviewerSubmit(name) {
    setReviewerName(name)
    setReviewer(name)
  }

  function handleChangeReviewer() {
    const next = window.prompt('¿Quién va a revisar?', reviewer)
    if (next && next.trim()) {
      setReviewerName(next.trim())
      setReviewer(next.trim())
    }
  }

  async function handleSave(id, fields) {
    const payload = {}
    for (const key of EDITABLE_FIELDS) payload[key] = fields[key]
    const { error: updateError } = await supabase.from('clips').update(payload).eq('id', id)
    if (updateError) throw updateError
    setPendingClips((prev) => prev.map((c) => (c.id === id ? { ...c, ...payload } : c)))
  }

  async function handleApprove(id, fields) {
    const payload = {}
    for (const key of EDITABLE_FIELDS) payload[key] = fields[key]
    payload.estado = 'aprobado'
    payload.revisado_por = reviewer
    payload.revisado_en = new Date().toISOString()
    const { error: updateError } = await supabase.from('clips').update(payload).eq('id', id)
    if (updateError) throw updateError
    setPendingClips((prev) => prev.filter((c) => c.id !== id))
  }

  async function handleCorrection(id, fields) {
    const payload = {}
    for (const key of EDITABLE_FIELDS) payload[key] = fields[key]
    payload.estado = 'correccion_video'
    payload.revisado_por = reviewer
    payload.revisado_en = new Date().toISOString()
    const { error: updateError } = await supabase.from('clips').update(payload).eq('id', id)
    if (updateError) throw updateError
    setPendingClips((prev) => prev.filter((c) => c.id !== id))
  }

  async function handleReject(id, fields, notasRevision) {
    const payload = {}
    for (const key of EDITABLE_FIELDS) payload[key] = fields[key]
    payload.estado = 'rechazado'
    payload.revisado_por = reviewer
    payload.revisado_en = new Date().toISOString()
    payload.notas_revision = notasRevision || null
    payload.video_url = null
    const { error: updateError } = await supabase.from('clips').update(payload).eq('id', id)
    if (updateError) throw updateError

    const clip = pendingClips.find((c) => c.id === id)
    if (clip?.video_url) {
      const marker = `/object/public/${PROGRAMA.bucketVideo}/`
      const idx = clip.video_url.indexOf(marker)
      if (idx !== -1) {
        const path = clip.video_url.slice(idx + marker.length)
        try {
          await supabase.storage.from(PROGRAMA.bucketVideo).remove([path])
        } catch {
          // Best-effort, igual que el borrado de portadas: si falla, queda
          // un archivo huérfano ocasional en vez de bloquear el rechazo.
        }
      }
    }

    setPendingClips((prev) => prev.filter((c) => c.id !== id))
  }

  async function handleCoverUpload(id, file) {
    const ext = (file.name.split('.').pop() || 'jpg').toLowerCase()
    const path = `custom/${id}-${Date.now()}.${ext}`
    const { error: uploadError } = await supabase.storage
      .from(PROGRAMA.bucketPortadas)
      .upload(path, file, { contentType: file.type || 'image/jpeg' })
    if (uploadError) throw uploadError

    const { data } = supabase.storage.from(PROGRAMA.bucketPortadas).getPublicUrl(path)
    const portadaUrl = data.publicUrl

    const { error: updateError } = await supabase
      .from('clips')
      .update({ portada_url: portadaUrl })
      .eq('id', id)
    if (updateError) throw updateError

    setPendingClips((prev) => prev.map((c) => (c.id === id ? { ...c, portada_url: portadaUrl } : c)))
    return portadaUrl
  }

  // Marca (o desmarca) que el equipo pidió la portada a la agencia. La agencia la hace por su lado
  // (El_Proyecto: docs/proceso-portadas-clip.md) y deja la imagen en portada_url.
  async function handleCoverRequest(id, solicitar) {
    const valor = solicitar ? new Date().toISOString() : null
    const { error: updateError } = await supabase
      .from('clips')
      .update({ portada_agencia_solicitada_en: valor })
      .eq('id', id)
    if (updateError) throw updateError
    setPendingClips((prev) => prev.map((c) => (c.id === id ? { ...c, portada_agencia_solicitada_en: valor } : c)))
  }

  async function handleCoverRemove(id) {
    const clip =
      pendingClips.find((c) => c.id === id) ||
      historyClips.find((c) => c.id === id) ||
      reservaClips.find((c) => c.id === id)
    const currentUrl = clip?.portada_url

    const { error: updateError } = await supabase
      .from('clips')
      .update({ portada_url: null })
      .eq('id', id)
    if (updateError) throw updateError

    if (currentUrl) {
      const marker = `/object/public/${PROGRAMA.bucketPortadas}/`
      const idx = currentUrl.indexOf(marker)
      if (idx !== -1) {
        const path = currentUrl.slice(idx + marker.length)
        // Best-effort: si falla el borrado del archivo en Storage no es grave
        // (mismo criterio que ya se usa con videos huérfanos de YouTube) — lo
        // que importa es que portada_url quede en null.
        try {
          await supabase.storage.from(PROGRAMA.bucketPortadas).remove([path])
        } catch {
          // no-op
        }
      }
    }

    setPendingClips((prev) => prev.map((c) => (c.id === id ? { ...c, portada_url: null } : c)))
    setHistoryClips((prev) => prev.map((c) => (c.id === id ? { ...c, portada_url: null } : c)))
    setReservaClips((prev) => prev.map((c) => (c.id === id ? { ...c, portada_url: null } : c)))
  }

  async function handleUndo(id) {
    const payload = {
      estado: 'pendiente',
      revisado_por: null,
      revisado_en: null,
      notas_revision: null,
    }
    const { error: updateError } = await supabase.from('clips').update(payload).eq('id', id)
    if (updateError) throw updateError
    setHistoryClips((prev) => prev.filter((c) => c.id !== id))
    setReservaClips((prev) => prev.filter((c) => c.id !== id))
    loadPending()
  }

  // Programas sin "Publicar en redes" (SPA): los revisores suben el clip a mano y lo marcan acá,
  // para que salga de "Por publicar"/"Antiguas" y quede en "Publicados".
  async function handleMarcarPublicado(id, publicado) {
    const payload = publicado
      ? { publicado: true, publicado_en: new Date().toISOString() }
      : { publicado: false, publicado_en: null }
    const { error: updateError } = await supabase.from('clips').update(payload).eq('id', id)
    if (updateError) throw updateError
    if (publicado) {
      setHistoryClips((prev) => prev.filter((c) => c.id !== id))
      setReservaClips((prev) => prev.filter((c) => c.id !== id))
    } else {
      setPublishedClips((prev) => prev.filter((c) => c.id !== id))
    }
  }

  async function handlePublicar(id, { pin, tiktok }) {
    const { data, error: invokeError } = await supabase.functions.invoke(PROGRAMA.funcionPublicar, {
      body: { clip_id: id, pin, tiktok: tiktok ?? null, programa: PROGRAMA.id },
    })
    if (invokeError) {
      let mensaje = invokeError.message
      if (invokeError.context) {
        try {
          const body = await invokeError.context.json()
          if (body?.error) mensaje = body.error
        } catch {
          // el body no era JSON parseable, se usa el mensaje genérico
        }
      }
      throw new Error(mensaje)
    }
    setHistoryClips((prev) =>
      prev.map((c) => (c.id === id ? { ...c, ...data.clip } : c))
    )
    setReservaClips((prev) => prev.filter((c) => c.id !== id))
    return data
  }

  // Cuña en vivo: aprobar y publicar como historia en un solo toque.
  // instagramManual: la historia de Instagram la sube la persona (sticker de enlace,
  // que la API no permite); la tarjeta se queda abierta para compartir y se cierra
  // con handleTerminarHistoria.
  async function handlePublicarHistoria(id, pin, cta, instagramManual = false) {
    const { error: updateError } = await supabase
      .from('clips')
      .update({ estado: 'aprobado', revisado_por: reviewer, revisado_en: new Date().toISOString() })
      .eq('id', id)
      .eq('publicado', false)
    if (updateError) throw updateError
    const { error: invokeError } = await supabase.functions.invoke(PROGRAMA.funcionPublicar, {
      body: { clip_id: id, pin, modo: 'historia', cta, programa: PROGRAMA.id, instagram_manual: instagramManual },
    })
    if (invokeError) {
      let mensaje = invokeError.message
      if (invokeError.context) {
        try {
          const body = await invokeError.context.json()
          if (body?.error) mensaje = body.error
        } catch {
          // el body no era JSON parseable, se usa el mensaje genérico
        }
      }
      throw new Error(mensaje)
    }
    if (instagramManual) {
      const clip = pendingClips.find((c) => c.id === id)
      if (clip) {
        setPorCompartir((prev) => [
          ...prev.filter((c) => c.id !== id),
          { id, video_url: clip.video_url, titulo: clip.titulo ?? '' },
        ])
      }
    }
    setPendingClips((prev) => prev.filter((c) => c.id !== id))
  }

  function handleTerminarHistoria(id) {
    setPorCompartir((prev) => prev.filter((c) => c.id !== id))
  }

  async function handleDescartarVivo(clip) {
    const fields = {}
    for (const key of EDITABLE_FIELDS) fields[key] = clip[key]
    await handleReject(clip.id, fields, 'Cuña en vivo descartada')
  }

  async function handleDelete(id) {
    const clip =
      historyClips.find((c) => c.id === id) ||
      reservaClips.find((c) => c.id === id) ||
      publishedClips.find((c) => c.id === id)

    if (clip?.video_url) {
      const marker = `/object/public/${PROGRAMA.bucketVideo}/`
      const idx = clip.video_url.indexOf(marker)
      if (idx !== -1) {
        const path = clip.video_url.slice(idx + marker.length)
        try {
          await supabase.storage.from(PROGRAMA.bucketVideo).remove([path])
        } catch {
          // Best-effort, igual que el borrado de video al rechazar/publicar:
          // un archivo huérfano ocasional no debe bloquear el borrado de la fila.
        }
      }
    }

    if (clip?.portada_url) {
      const marker = `/object/public/${PROGRAMA.bucketPortadas}/`
      const idx = clip.portada_url.indexOf(marker)
      if (idx !== -1) {
        const path = clip.portada_url.slice(idx + marker.length)
        try {
          await supabase.storage.from(PROGRAMA.bucketPortadas).remove([path])
        } catch {
          // no-op, mismo criterio que arriba
        }
      }
    }

    const { error: deleteError } = await supabase.from('clips').delete().eq('id', id)
    if (deleteError) throw deleteError

    setHistoryClips((prev) => prev.filter((c) => c.id !== id))
    setReservaClips((prev) => prev.filter((c) => c.id !== id))
    setPublishedClips((prev) => prev.filter((c) => c.id !== id))
  }

  if (!reviewer) {
    return <ReviewerGate onSubmit={handleReviewerSubmit} />
  }

  // Pendientes no lleva filtro: ya muestra solo el programa vigente.
  const clipsConFiltro = { historial: historyClips, reserva: reservaClips, publicados: publishedClips }[tab]

  return (
    <div className="min-h-dvh flex flex-col">
      <header className="pt-safe sticky top-0 z-20 bg-primary text-primary-foreground shadow-md">
        <div className="max-w-2xl mx-auto w-full px-4 pt-4 pb-3 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <img
              src={`${import.meta.env.BASE_URL}${PROGRAMA.logo}`}
              alt=""
              className="w-9 h-9 shrink-0 rounded-xl object-cover"
              style={PROGRAMA.fondoLogo ? { background: PROGRAMA.fondoLogo, objectFit: 'contain' } : undefined}
            />
            <div className="min-w-0">
              <h1 className="text-[15px] font-bold leading-tight truncate">{PROGRAMA.nombre}</h1>
              <p className="text-xs text-white/70 leading-tight">Cola de revisión</p>
            </div>
            {PROGRAMA.guia && (
            <a
              href={`${import.meta.env.BASE_URL}guia.html`}
              target="_blank"
              rel="noreferrer"
              title="Cómo usar esto"
              className="shrink-0 w-8 h-8 rounded-full bg-white/10 hover:bg-white/15 flex items-center justify-center"
            >
              <Question size={16} weight="bold" />
            </a>
            )}
          </div>
          <button
            type="button"
            onClick={handleChangeReviewer}
            className="shrink-0 text-xs font-semibold bg-white/10 hover:bg-white/15 rounded-full px-3 py-2 cursor-pointer max-w-[9rem] truncate"
            title="Cambiar revisor"
          >
            {reviewer}
          </button>
        </div>

        <nav className="max-w-2xl mx-auto w-full px-4 pb-3 grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={() => setTab('pendientes')}
            className={`h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-1 px-1 cursor-pointer transition-colors ${
              tab === 'pendientes' ? 'bg-white text-primary' : 'bg-white/10 text-white/85'
            }`}
          >
            <ListChecks size={16} weight="bold" className="shrink-0" />
            <span className="truncate">Pendientes</span>
            {pendingClips.length > 0 && (
              <span
                className={`ml-0.5 rounded-full text-[10px] font-bold px-1.5 min-w-[1.1rem] text-center shrink-0 ${
                  tab === 'pendientes' ? 'bg-primary text-white' : 'bg-white/20 text-white'
                }`}
              >
                {pendingClips.length}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setTab('historial')}
            className={`h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-1 px-1 cursor-pointer transition-colors ${
              tab === 'historial' ? 'bg-white text-primary' : 'bg-white/10 text-white/85'
            }`}
          >
            <ClockCounterClockwise size={16} weight="bold" className="shrink-0" />
            <span className="truncate">Por publicar</span>
            {historyClips.length > 0 && (
              <span
                className={`ml-0.5 rounded-full text-[10px] font-bold px-1.5 min-w-[1.1rem] text-center shrink-0 ${
                  tab === 'historial' ? 'bg-primary text-white' : 'bg-white/20 text-white'
                }`}
              >
                {historyClips.length}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setTab('reserva')}
            className={`h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-1 px-1 cursor-pointer transition-colors ${
              tab === 'reserva' ? 'bg-white text-primary' : 'bg-white/10 text-white/85'
            }`}
          >
            <Archive size={16} weight="bold" className="shrink-0" />
            <span className="truncate">Antiguas</span>
            {reservaClips.length > 0 && (
              <span
                className={`ml-0.5 rounded-full text-[10px] font-bold px-1.5 min-w-[1.1rem] text-center shrink-0 ${
                  tab === 'reserva' ? 'bg-primary text-white' : 'bg-white/20 text-white'
                }`}
              >
                {reservaClips.length}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setTab('publicados')}
            className={`h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-1 px-1 cursor-pointer transition-colors ${
              tab === 'publicados' ? 'bg-white text-primary' : 'bg-white/10 text-white/85'
            }`}
          >
            <CheckCircle size={16} weight="bold" className="shrink-0" />
            <span className="truncate">Publicados</span>
            {publishedClips.length > 0 && (
              <span
                className={`ml-0.5 rounded-full text-[10px] font-bold px-1.5 min-w-[1.1rem] text-center shrink-0 ${
                  tab === 'publicados' ? 'bg-primary text-white' : 'bg-white/20 text-white'
                }`}
              >
                {publishedClips.length}
              </span>
            )}
          </button>
          {PROGRAMA.encargos && (
            <button
              type="button"
              onClick={() => setTab('encargos')}
              className={`col-span-2 h-11 rounded-xl text-xs font-semibold flex items-center justify-center gap-1 px-1 cursor-pointer transition-colors ${
                tab === 'encargos' ? 'bg-white text-primary' : 'bg-white/10 text-white/85'
              }`}
            >
              <FilmSlate size={16} weight="bold" className="shrink-0" />
              <span className="truncate">Encargos</span>
              {encargosPendientes > 0 && (
                <span
                  className={`ml-0.5 rounded-full text-[10px] font-bold px-1.5 min-w-[1.1rem] text-center shrink-0 ${
                    tab === 'encargos' ? 'bg-primary text-white' : 'bg-white/20 text-white'
                  }`}
                >
                  {encargosPendientes}
                </span>
              )}
            </button>
          )}
        </nav>
      </header>

      <main className="flex-1 max-w-2xl mx-auto w-full px-4 py-5 flex flex-col gap-4 pb-safe">
        {tab === 'encargos' && <EncargosTab reviewer={reviewer} onPendientes={setEncargosPendientes} />}

        {loading && tab !== 'encargos' && (
          <div className="flex items-center justify-center gap-2 text-muted-foreground py-16">
            <SpinnerGap size={20} className="animate-spin" />
            Cargando...
          </div>
        )}

        {!loading && error && (
          <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-4 flex flex-col gap-3 items-start">
            <p className="text-sm text-destructive">{error}</p>
            <button
              type="button"
              onClick={
                tab === 'pendientes'
                  ? loadPending
                  : tab === 'historial'
                    ? loadHistory
                    : tab === 'reserva'
                      ? loadReserva
                      : loadPublished
              }
              className="text-sm font-semibold text-primary flex items-center gap-1.5 cursor-pointer"
            >
              <ArrowsClockwise size={16} weight="bold" />
              Reintentar
            </button>
          </div>
        )}

        {!loading && !error && clipsConFiltro && (
          <CapituloFiltro clips={clipsConFiltro} value={capituloFiltro} onChange={setCapituloFiltro} />
        )}

        {!loading && !error && tab === 'pendientes' && pendingClips.length === 0 && (
          <div className="text-center py-16">
            <p className="text-base font-semibold text-foreground">No hay clips pendientes</p>
            <p className="text-sm text-muted-foreground mt-1">Todo revisado por ahora.</p>
          </div>
        )}

        {tab === 'pendientes' &&
          porCompartir.map((clip) => (
            <CompartirHistoriaCard key={`compartir-${clip.id}`} clip={clip} onTerminar={handleTerminarHistoria} />
          ))}

        {!loading && !error && tab === 'pendientes' &&
          pendingClips.filter(esCunaVivo).map((clip) => (
            <CunaVivoCard
              key={clip.id}
              clip={clip}
              onPublicarHistoria={handlePublicarHistoria}
              onDescartar={handleDescartarVivo}
            />
          ))}

        {!loading && !error && tab === 'pendientes' &&
          pendingClips.filter((c) => !esCunaVivo(c)).map((clip) => (
            <ClipCard
              key={clip.id}
              clip={clip}
              onSave={handleSave}
              onApprove={handleApprove}
              onCorrection={handleCorrection}
              onReject={handleReject}
              onCoverUpload={handleCoverUpload}
              onCoverRemove={handleCoverRemove}
              onCoverRequest={handleCoverRequest}
            />
          ))}

        {!loading && !error && tab === 'historial' && historyClips.length === 0 && (
          <div className="text-center py-16">
            <p className="text-base font-semibold text-foreground">Nada pendiente de publicar</p>
            <p className="text-sm text-muted-foreground mt-1">
              Los clips aprobados, rechazados o en corrección van a aparecer acá.
            </p>
          </div>
        )}

        {!loading && !error && tab === 'historial' &&
          filtrarPorCapitulo(historyClips, capituloFiltro).map((clip) => (
            <HistoryCard
              key={clip.id}
              clip={clip}
              onUndo={handleUndo}
              onCoverRemove={handleCoverRemove}
              onPublicar={handlePublicar}
              onMarcarPublicado={handleMarcarPublicado}
              onDelete={handleDelete}
            />
          ))}

        {!loading && !error && tab === 'reserva' && reservaClips.length === 0 && (
          <div className="text-center py-16">
            <p className="text-base font-semibold text-foreground">No hay material de reserva</p>
            <p className="text-sm text-muted-foreground mt-1">
              Cuando entra un programa nuevo, los clips aprobados que quedaron
              sin publicar de la semana anterior caen acá — comodín para cuando
              falte contenido.{' '}
              {PROGRAMA.limpiezaAutomatica
                ? `Se guardan hasta ${RESERVA_DIAS} días.`
                : 'Se guardan hasta que alguien los marque como publicados.'}
            </p>
          </div>
        )}

        {!loading && !error && tab === 'reserva' &&
          filtrarPorCapitulo(reservaClips, capituloFiltro).map((clip) => (
            <HistoryCard
              key={clip.id}
              clip={clip}
              onUndo={handleUndo}
              onCoverRemove={handleCoverRemove}
              onPublicar={handlePublicar}
              onMarcarPublicado={handleMarcarPublicado}
              onDelete={handleDelete}
            />
          ))}

        {!loading && !error && tab === 'publicados' && publishedClips.length === 0 && (
          <div className="text-center py-16">
            <p className="text-base font-semibold text-foreground">Todavía no hay nada publicado</p>
            <p className="text-sm text-muted-foreground mt-1">
              Los clips publicados de verdad van a aparecer acá.
            </p>
          </div>
        )}

        {!loading && !error && tab === 'publicados' &&
          filtrarPorCapitulo(publishedClips, capituloFiltro).map((clip) => (
            <HistoryCard
              key={clip.id}
              clip={clip}
              onUndo={handleUndo}
              onCoverRemove={handleCoverRemove}
              onPublicar={handlePublicar}
              onMarcarPublicado={handleMarcarPublicado}
              onDelete={handleDelete}
            />
          ))}
      </main>
    </div>
  )
}

export default App
