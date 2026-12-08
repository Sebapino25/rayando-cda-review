import { useState } from 'react'
import { Broadcast, CheckCircle, SpinnerGap, X } from '@phosphor-icons/react'
import ReproductorClip from './ReproductorClip'
import { MARCA_PREVIA, MARCA_VIVO, esPrevia, guardarInstagramManual, leerInstagramManual } from '../lib/cunaVivo'

// Cuñas cortadas durante el programa (pipeline/en_vivo.py). Se publican como
// historia: YouTube Short público + historia de Instagram, sin copy largo.

const PIN_KEY = 'pin-cunas-vivo'

function leerPin() {
  try {
    return sessionStorage.getItem(PIN_KEY) ?? ''
  } catch {
    return ''
  }
}

function guardarPin(pin) {
  try {
    sessionStorage.setItem(PIN_KEY, pin)
  } catch {
    // modo privado sin storage: se vuelve a escribir cada vez
  }
}

export default function CunaVivoCard({ clip, onPublicarHistoria, onDescartar }) {
  const [pin, setPin] = useState(leerPin)
  const [confirmando, setConfirmando] = useState(false)
  const [publicando, setPublicando] = useState(false)
  const [descartando, setDescartando] = useState(false)
  const [error, setError] = useState('')
  const [igManual, setIgManual] = useState(leerInstagramManual)
  const previa = esPrevia(clip)
  const razon = (clip.razon ?? '').slice(MARCA_VIVO.length).trim().replace(MARCA_PREVIA, '').trim()

  async function publicar() {
    setPublicando(true)
    setError('')
    try {
      guardarPin(pin)
      await onPublicarHistoria(clip.id, pin, previa ? 'canal' : 'vivo', igManual)
    } catch (err) {
      setError(err.message || 'No se pudo publicar. Prueba de nuevo.')
      setConfirmando(false)
    } finally {
      setPublicando(false)
    }
  }

  async function descartar() {
    setDescartando(true)
    setError('')
    try {
      await onDescartar(clip)
    } catch (err) {
      setError(err.message || 'No se pudo descartar.')
      setDescartando(false)
    }
  }

  return (
    <div className="rounded-2xl border-2 border-red-600 bg-card overflow-hidden shadow-sm">
      <div className="flex items-center gap-2 px-4 py-2 bg-red-600 text-white text-sm font-bold uppercase tracking-wide">
        <Broadcast size={18} weight="bold" />
        {previa ? 'Previa · historia' : 'En vivo · historia'}
      </div>

      {clip.video_url ? (
        <div className="bg-black flex justify-center">
          <video
            className="h-[60vh] max-h-[560px] aspect-[9/16] bg-black"
            src={clip.video_url}
            controls
            playsInline
            preload="metadata"
          />
        </div>
      ) : (
        <ReproductorClip clip={clip} />
      )}

      <div className="p-4 flex flex-col gap-3">
        {clip.titulo && <p className="text-lg font-bold leading-snug text-foreground">{clip.titulo}</p>}
        {razon && <p className="text-sm text-muted-foreground leading-snug">{razon}</p>}

        <div className="rounded-xl bg-muted px-3.5 py-3 text-sm leading-snug text-foreground">
          <span className="block text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-1">
            Se publica en
          </span>
          YouTube Shorts (pasa a público) e historia de Instagram.
          <span className="block mt-1 text-muted-foreground">
            Link en el Short: {previa ? 'suscribirse al canal' : 'transmisión en vivo'} (YouTube no lo deja
            clickeable; mientras transmiten, el logo del canal en el Short lleva al vivo).
          </span>
          <label className="flex items-start gap-2 mt-2 cursor-pointer">
            <input
              type="checkbox"
              className="mt-0.5 h-4 w-4"
              checked={igManual}
              onChange={(e) => {
                setIgManual(e.target.checked)
                guardarInstagramManual(e.target.checked)
              }}
            />
            <span>
              Instagram con enlace clickeable: la historia la subes tú desde el celular (te guío, son 4 toques).
              Sin marcar, Instagram la publica sola pero sin enlace.
            </span>
          </label>
          {clip.youtube_titulo && (
            <span className="block mt-1 text-muted-foreground">Título en YouTube: {clip.youtube_titulo}</span>
          )}
        </div>

        {error && (
          <p className="text-sm text-destructive font-medium" role="alert">
            {error}
          </p>
        )}

        {!confirmando ? (
          <div className="grid grid-cols-2 gap-3">
            <button
              type="button"
              onClick={descartar}
              disabled={descartando || publicando}
              className="h-12 rounded-xl border-2 border-border text-foreground font-semibold text-sm flex items-center justify-center gap-2 disabled:opacity-40 cursor-pointer"
            >
              {descartando ? <SpinnerGap size={16} className="animate-spin" /> : <X size={16} weight="bold" />}
              Descartar
            </button>
            <button
              type="button"
              onClick={() => setConfirmando(true)}
              disabled={descartando}
              className="h-12 rounded-xl bg-red-600 text-white font-semibold text-sm flex items-center justify-center gap-2 disabled:opacity-40 cursor-pointer"
            >
              <CheckCircle size={16} weight="bold" />
              Publicar historia
            </button>
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <label className="block">
              <span className="block text-sm font-semibold text-foreground mb-1.5">PIN para publicar</span>
              <input
                type="password"
                inputMode="numeric"
                autoComplete="off"
                value={pin}
                onChange={(e) => setPin(e.target.value)}
                className="w-full h-12 px-3.5 rounded-xl border border-border bg-background text-[15px] text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <button
                type="button"
                onClick={() => setConfirmando(false)}
                disabled={publicando}
                className="h-12 rounded-xl border-2 border-border text-foreground font-semibold text-sm disabled:opacity-40 cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={publicar}
                disabled={publicando || !pin}
                className="h-12 rounded-xl bg-red-600 text-white font-semibold text-sm flex items-center justify-center gap-2 disabled:opacity-40 cursor-pointer"
              >
                {publicando ? <SpinnerGap size={16} className="animate-spin" /> : <CheckCircle size={16} weight="bold" />}
                {publicando ? 'Publicando…' : 'Confirmar'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
