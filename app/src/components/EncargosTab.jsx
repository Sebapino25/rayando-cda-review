import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowsClockwise, DownloadSimple, Microphone, Plus, SpinnerGap, Stop, Trash, X } from '@phosphor-icons/react'
import { supabase } from '../lib/supabaseClient'
import { PROGRAMA } from '../lib/programa'
import { downloadUrl } from '../lib/downloadUrl'
import { AUDIO_MAX_SEG, DURACIONES, EN_CURSO, ESTADOS, MAX_SEG_VERTICAL, REFRESCO_ENCARGOS_MS, esCarpetaDrive, etiquetaDuracion, fechaCorta } from '../lib/encargos'

const TONOS = {
  neutro: 'bg-muted text-muted-foreground',
  curso: 'bg-amber-100 text-amber-800',
  accion: 'bg-primary text-primary-foreground',
  ok: 'bg-emerald-100 text-emerald-800',
  error: 'bg-destructive/10 text-destructive',
}

const campo =
  'w-full px-4 rounded-xl border border-border bg-background text-base text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-2 focus:ring-ring'

function GrabadorAudio({ audio, onCambio }) {
  const [grabando, setGrabando] = useState(false)
  const [segundos, setSegundos] = useState(0)
  const [error, setError] = useState('')
  const recorderRef = useRef(null)
  const timerRef = useRef(null)
  const url = audio ? URL.createObjectURL(audio) : null

  useEffect(() => () => url && URL.revokeObjectURL(url), [url])
  useEffect(() => () => clearInterval(timerRef.current), [])

  async function empezar() {
    setError('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const recorder = new MediaRecorder(stream)
      const partes = []
      recorder.ondataavailable = (e) => e.data.size && partes.push(e.data)
      recorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        clearInterval(timerRef.current)
        setGrabando(false)
        onCambio(new Blob(partes, { type: recorder.mimeType || 'audio/webm' }))
      }
      recorderRef.current = recorder
      recorder.start()
      setSegundos(0)
      setGrabando(true)
      timerRef.current = setInterval(() => {
        setSegundos((s) => {
          if (s + 1 >= AUDIO_MAX_SEG && recorder.state === 'recording') recorder.stop()
          return s + 1
        })
      }, 1000)
    } catch {
      setError('No se pudo usar el micrófono. Revisa el permiso del navegador.')
    }
  }

  function parar() {
    if (recorderRef.current?.state === 'recording') recorderRef.current.stop()
  }

  return (
    <div className="flex flex-col gap-2">
      {!grabando && !audio && (
        <button
          type="button"
          onClick={empezar}
          className="h-12 rounded-xl border border-border bg-background text-sm font-semibold flex items-center justify-center gap-2 cursor-pointer"
        >
          <Microphone size={18} weight="bold" /> Grabar instrucción (hasta 2 min)
        </button>
      )}
      {grabando && (
        <button
          type="button"
          onClick={parar}
          className="h-12 rounded-xl bg-destructive text-white text-sm font-semibold flex items-center justify-center gap-2 cursor-pointer"
        >
          <Stop size={18} weight="fill" /> Detener ({Math.floor(segundos / 60)}:{String(segundos % 60).padStart(2, '0')})
        </button>
      )}
      {audio && !grabando && (
        <div className="flex items-center gap-2">
          <audio src={url} controls className="flex-1 h-10" />
          <button
            type="button"
            onClick={() => onCambio(null)}
            title="Borrar y volver a grabar"
            className="w-10 h-10 rounded-full bg-muted flex items-center justify-center cursor-pointer"
          >
            <Trash size={16} weight="bold" />
          </button>
        </div>
      )}
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  )
}

function NuevoEncargo({ reviewer, onCreado, onCerrar }) {
  const [driveUrl, setDriveUrl] = useState('')
  const [instruccion, setInstruccion] = useState('')
  const [audio, setAudio] = useState(null)
  const [formato, setFormato] = useState('vertical')
  const [duracion, setDuracion] = useState(60)
  const [pin, setPin] = useState('')
  const [enviando, setEnviando] = useState(false)
  const [error, setError] = useState('')

  const linkMalo = driveUrl.trim() !== '' && !esCarpetaDrive(driveUrl)
  const listo = esCarpetaDrive(driveUrl) && (instruccion.trim() || audio) && pin.trim()

  async function enviar(e) {
    e.preventDefault()
    if (!listo || enviando) return
    setEnviando(true)
    setError('')
    const form = new FormData()
    form.append('programa', PROGRAMA.id)
    form.append('pin', pin.trim())
    form.append('pedido_por', reviewer)
    form.append('drive_url', driveUrl.trim())
    form.append('instruccion', instruccion.trim())
    form.append('formato', formato)
    form.append('duracion_objetivo_seg', String(duracion))
    if (audio) form.append('audio', audio, 'instruccion')
    const { data, error: fnError } = await supabase.functions.invoke('crear-encargo', { body: form })
    setEnviando(false)
    if (fnError || !data?.ok) {
      let mensaje = data?.error
      if (!mensaje && fnError?.context?.json) {
        try {
          mensaje = (await fnError.context.json()).error
        } catch {
          /* respuesta sin JSON */
        }
      }
      setError(mensaje || 'No se pudo enviar el encargo. Intenta de nuevo.')
      return
    }
    onCreado()
  }

  return (
    <form onSubmit={enviar} className="rounded-2xl border border-border bg-surface p-4 flex flex-col gap-4 shadow-sm">
      <div className="flex items-center justify-between">
        <h2 className="text-base font-bold text-foreground">Nuevo encargo</h2>
        <button type="button" onClick={onCerrar} className="w-8 h-8 rounded-full bg-muted flex items-center justify-center cursor-pointer" title="Cerrar">
          <X size={16} weight="bold" />
        </button>
      </div>

      <label className="flex flex-col gap-1.5">
        <span className="text-sm font-semibold text-foreground">Carpeta de Drive con los videos</span>
        <input
          type="url"
          inputMode="url"
          value={driveUrl}
          onChange={(e) => setDriveUrl(e.target.value)}
          placeholder="https://drive.google.com/drive/folders/..."
          className={`${campo} h-12`}
        />
        <span className={`text-xs ${linkMalo ? 'text-destructive' : 'text-muted-foreground'}`}>
          {linkMalo
            ? 'Tiene que ser el link de una carpeta de Google Drive.'
            : 'Compártela como «Cualquier persona con el enlace».'}
        </span>
      </label>

      <label className="flex flex-col gap-1.5">
        <span className="text-sm font-semibold text-foreground">¿Qué video quieres?</span>
        <textarea
          value={instruccion}
          onChange={(e) => setInstruccion(e.target.value)}
          rows={4}
          maxLength={12000}
          placeholder="Ej.: previa de la U en el estadio, que se sienta el ambiente y termine con el gol cantado"
          className={`${campo} py-3 resize-y`}
        />
      </label>
      <div className="flex flex-col gap-1.5">
        <span className="text-xs text-muted-foreground">O dila en audio (basta una de las dos):</span>
        <GrabadorAudio audio={audio} onCambio={setAudio} />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-semibold text-foreground">Formato</span>
          <select value={formato} onChange={(e) => setFormato(e.target.value)} className={`${campo} h-12`}>
            <option value="vertical">Vertical</option>
            <option value="horizontal">Horizontal</option>
          </select>
        </label>
        <label className="flex flex-col gap-1.5">
          <span className="text-sm font-semibold text-foreground">Duración</span>
          <select value={duracion} onChange={(e) => setDuracion(Number(e.target.value))} className={`${campo} h-12`}>
            {DURACIONES.map((d) => (
              <option key={d} value={d}>
                {etiquetaDuracion(d)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {(formato === 'horizontal' || duracion > MAX_SEG_VERTICAL) && (
        <p className="text-xs text-muted-foreground -mt-2">
          Horizontal o más de 3 minutos: sale como corte limpio con el audio original y el logo, sin música ni
          textos animados.
        </p>
      )}

      <label className="flex flex-col gap-1.5">
        <span className="text-sm font-semibold text-foreground">PIN</span>
        <input
          type="password"
          inputMode="numeric"
          autoComplete="off"
          value={pin}
          onChange={(e) => setPin(e.target.value)}
          placeholder="El mismo de publicar"
          className={`${campo} h-12`}
        />
      </label>

      {error && <p className="text-sm text-destructive">{error}</p>}

      <button
        type="submit"
        disabled={!listo || enviando}
        className="h-14 rounded-xl bg-primary text-primary-foreground font-semibold text-base disabled:opacity-40 flex items-center justify-center gap-2 cursor-pointer"
      >
        {enviando && <SpinnerGap size={18} className="animate-spin" />}
        Enviar encargo
      </button>
    </form>
  )
}

function EncargoCard({ encargo, reviewer, onRevisado }) {
  const [pidiendoCambios, setPidiendoCambios] = useState(false)
  const [comentario, setComentario] = useState('')
  const [guardando, setGuardando] = useState(false)
  const [error, setError] = useState('')
  const estado = ESTADOS[encargo.estado] ?? { texto: encargo.estado, tono: 'neutro' }

  async function revisar(nuevoEstado, texto = null) {
    setGuardando(true)
    setError('')
    const { data, error: upError } = await supabase
      .from('encargos')
      .update({
        estado: nuevoEstado,
        revisado_por: reviewer,
        revisado_en: new Date().toISOString(),
        comentario_revision: texto,
      })
      .eq('id', encargo.id)
      .eq('estado', 'pendiente')
      .select('id')
    setGuardando(false)
    if (upError || !data?.length) {
      setError(upError?.message || 'Alguien ya lo revisó. Actualiza la lista.')
      return
    }
    setPidiendoCambios(false)
    onRevisado()
  }

  return (
    <article className="rounded-2xl border border-border bg-surface p-4 flex flex-col gap-3 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs text-muted-foreground">
            {encargo.pedido_por} · {fechaCorta(encargo.creado_en)}
            {encargo.version > 1 && ` · versión ${encargo.version}`}
          </p>
          <details className="group mt-1">
            <summary className="cursor-pointer list-none select-none inline-flex items-center gap-1 text-sm font-semibold text-foreground [&::-webkit-details-marker]:hidden">
              <span className="inline-block transition-transform group-open:rotate-90" aria-hidden="true">▸</span>
              Prompt
            </summary>
            <p className="text-sm text-foreground mt-1 whitespace-pre-line break-words">
              {encargo.instruccion || encargo.instruccion_audio_texto || 'Instrucción en audio'}
            </p>
          </details>
        </div>
        <span className={`shrink-0 rounded-full text-[11px] font-bold px-2.5 py-1 ${TONOS[estado.tono]}`}>{estado.texto}</span>
      </div>

      {encargo.detalle_estado && encargo.estado !== 'pendiente' && (
        <p className={`text-xs ${encargo.estado === 'error' ? 'text-destructive' : 'text-muted-foreground'}`}>
          {encargo.detalle_estado}
        </p>
      )}

      {encargo.video_url && (
        <video
          src={encargo.video_url}
          poster={encargo.portada_url ?? undefined}
          controls
          playsInline
          preload="metadata"
          className={`w-full rounded-xl bg-black ${encargo.formato === 'vertical' ? 'max-h-[70vh] aspect-[9/16] object-contain' : 'aspect-video'}`}
        />
      )}

      {encargo.informe?.resumen && <p className="text-xs text-muted-foreground">Control de calidad: {encargo.informe.resumen}</p>}
      {encargo.comentario_revision && encargo.estado !== 'pendiente' && (
        <p className="text-xs text-muted-foreground">
          {encargo.revisado_por}: «{encargo.comentario_revision}»
        </p>
      )}

      {encargo.video_url && (
        <a
          href={downloadUrl(encargo.video_url, `encargo-${encargo.id.slice(0, 8)}.mp4`)}
          className="h-11 rounded-xl border border-border text-sm font-semibold flex items-center justify-center gap-2"
        >
          <DownloadSimple size={16} weight="bold" /> Descargar mp4
        </a>
      )}

      {encargo.estado === 'pendiente' && !pidiendoCambios && (
        <div className="grid grid-cols-3 gap-2">
          <button type="button" disabled={guardando} onClick={() => revisar('aprobado')} className="h-12 rounded-xl bg-primary text-primary-foreground text-sm font-semibold disabled:opacity-40 cursor-pointer">
            Aprobar
          </button>
          <button type="button" disabled={guardando} onClick={() => setPidiendoCambios(true)} className="h-12 rounded-xl bg-amber-100 text-amber-900 text-sm font-semibold disabled:opacity-40 cursor-pointer">
            Pedir cambios
          </button>
          <button type="button" disabled={guardando} onClick={() => revisar('rechazado')} className="h-12 rounded-xl bg-muted text-foreground text-sm font-semibold disabled:opacity-40 cursor-pointer">
            Descartar
          </button>
        </div>
      )}

      {pidiendoCambios && (
        <div className="flex flex-col gap-2">
          <textarea
            value={comentario}
            onChange={(e) => setComentario(e.target.value)}
            rows={3}
            autoFocus
            placeholder="Qué cambiar: ej. sacar la toma del bus, que el final sea el gol"
            className={`${campo} py-3`}
          />
          <div className="grid grid-cols-2 gap-2">
            <button type="button" onClick={() => setPidiendoCambios(false)} className="h-11 rounded-xl bg-muted text-sm font-semibold cursor-pointer">
              Cancelar
            </button>
            <button
              type="button"
              disabled={!comentario.trim() || guardando}
              onClick={() => revisar('cambios', comentario.trim())}
              className="h-11 rounded-xl bg-primary text-primary-foreground text-sm font-semibold disabled:opacity-40 cursor-pointer"
            >
              Enviar cambios
            </button>
          </div>
        </div>
      )}

      {error && <p className="text-xs text-destructive">{error}</p>}
    </article>
  )
}

export default function EncargosTab({ reviewer, onPendientes }) {
  const [encargos, setEncargos] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [formAbierto, setFormAbierto] = useState(false)
  const [aviso, setAviso] = useState('')

  const cargar = useCallback(
    async ({ silencioso = false } = {}) => {
      if (!silencioso) setLoading(true)
      const { data, error: fetchError } = await supabase
        .from('encargos')
        .select('*')
        .order('creado_en', { ascending: false })
        .limit(30)
      if (fetchError) setError(fetchError.message)
      else {
        setError('')
        setEncargos(data ?? [])
        onPendientes?.((data ?? []).filter((e) => e.estado === 'pendiente').length)
      }
      setLoading(false)
    },
    [onPendientes],
  )

  useEffect(() => {
    cargar()
  }, [cargar])

  const hayEnCurso = encargos.some((e) => EN_CURSO.includes(e.estado))
  useEffect(() => {
    if (!hayEnCurso) return
    const id = setInterval(() => {
      if (document.visibilityState === 'visible') cargar({ silencioso: true })
    }, REFRESCO_ENCARGOS_MS)
    return () => clearInterval(id)
  }, [hayEnCurso, cargar])

  return (
    <div className="flex flex-col gap-4">
      {!formAbierto && (
        <button
          type="button"
          onClick={() => {
            setAviso('')
            setFormAbierto(true)
          }}
          className="h-14 rounded-2xl bg-primary text-primary-foreground font-semibold flex items-center justify-center gap-2 cursor-pointer"
        >
          <Plus size={18} weight="bold" /> Nuevo encargo
        </button>
      )}
      {formAbierto && (
        <NuevoEncargo
          reviewer={reviewer}
          onCerrar={() => setFormAbierto(false)}
          onCreado={() => {
            setFormAbierto(false)
            setAviso('Encargo enviado. El computador lo toma en los próximos minutos si «Activar La Herramienta» está abierto.')
            cargar()
          }}
        />
      )}
      {aviso && <p className="text-sm text-foreground rounded-xl bg-emerald-50 border border-emerald-200 p-3">{aviso}</p>}

      {loading && (
        <div className="flex items-center justify-center gap-2 text-muted-foreground py-16">
          <SpinnerGap size={20} className="animate-spin" /> Cargando...
        </div>
      )}
      {!loading && error && (
        <div className="rounded-xl border border-destructive/30 bg-destructive/5 p-4 flex flex-col gap-3 items-start">
          <p className="text-sm text-destructive">{error}</p>
          <button type="button" onClick={() => cargar()} className="text-sm font-semibold text-primary flex items-center gap-1.5 cursor-pointer">
            <ArrowsClockwise size={16} weight="bold" /> Reintentar
          </button>
        </div>
      )}
      {!loading && !error && encargos.length === 0 && (
        <div className="text-center py-12">
          <p className="text-base font-semibold text-foreground">Todavía no hay encargos</p>
          <p className="text-sm text-muted-foreground mt-1">
            Sube los videos a una carpeta de Drive, pega el link y cuenta qué video quieres.
          </p>
        </div>
      )}
      {!loading &&
        !error &&
        encargos.map((encargo) => (
          <EncargoCard key={encargo.id} encargo={encargo} reviewer={reviewer} onRevisado={() => cargar({ silencioso: true })} />
        ))}
    </div>
  )
}
