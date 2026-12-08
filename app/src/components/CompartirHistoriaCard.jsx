import { useEffect, useState } from 'react'
import { CheckCircle, Copy, DownloadSimple, InstagramLogo, SpinnerGap } from '@phosphor-icons/react'
import { PROGRAMA } from '../lib/programa'

// Cuña en vivo ya publicada en YouTube: falta la historia de Instagram CON enlace.
// La API de Instagram no deja poner el sticker de enlace, así que se comparte el
// video desde el celular (Compartir -> Instagram -> Historia) con el link del vivo
// ya copiado, y en Instagram se agrega el sticker «Enlace» y se pega.

export default function CompartirHistoriaCard({ clip, onTerminar }) {
  const enlace = PROGRAMA.enVivoUrl ?? ''
  const [archivo, setArchivo] = useState(null)
  const [cargando, setCargando] = useState(true)
  const [aviso, setAviso] = useState('')

  // El video se baja antes de tocar el botón: navigator.share tiene que llamarse
  // en el mismo toque, sin esperar la descarga (si no, el navegador lo bloquea).
  useEffect(() => {
    let vivo = true
    async function bajar() {
      try {
        const r = await fetch(clip.video_url)
        if (!r.ok) throw new Error(String(r.status))
        const blob = await r.blob()
        if (vivo) setArchivo(new File([blob], 'cuna-en-vivo.mp4', { type: 'video/mp4' }))
      } catch {
        // sin archivo: queda el botón de descarga
      } finally {
        if (vivo) setCargando(false)
      }
    }
    bajar()
    return () => {
      vivo = false
    }
  }, [clip.video_url])

  const puedeCompartir = Boolean(archivo && navigator.canShare?.({ files: [archivo] }))

  function copiar() {
    navigator.clipboard?.writeText(enlace).then(
      () => setAviso('Link copiado.'),
      () => setAviso(`Copia el link a mano: ${enlace}`),
    )
  }

  function compartir() {
    copiar() // sin await: el toque tiene que llegar entero a navigator.share
    navigator.share({ files: [archivo] }).catch((e) => {
      if (e?.name !== 'AbortError') setAviso('No se pudo abrir Compartir. Descarga el video y súbelo desde Instagram.')
    })
  }

  return (
    <div className="rounded-2xl border-2 border-pink-600 bg-card overflow-hidden shadow-sm">
      <div className="flex items-center gap-2 px-4 py-2 bg-pink-600 text-white text-sm font-bold uppercase tracking-wide">
        <InstagramLogo size={18} weight="bold" />
        Falta la historia con enlace
      </div>
      <div className="p-4 flex flex-col gap-3">
        <p className="text-sm text-foreground leading-snug">
          {clip.titulo ? <span className="font-semibold">{clip.titulo}. </span> : null}
          Ya está en YouTube. Ahora súbela a Instagram con el enlace al vivo:
        </p>
        <ol className="text-sm text-muted-foreground leading-snug list-decimal pl-5 flex flex-col gap-1">
          <li>Toca «Compartir en Instagram» y elige Instagram → Historia.</li>
          <li>En Instagram toca el ícono de stickers → «Enlace» y pega (el link ya está copiado).</li>
          <li>Publica la historia y vuelve aquí a tocar «Listo».</li>
        </ol>
        <p className="text-xs text-muted-foreground break-all">Enlace: {enlace}</p>
        {aviso && <p className="text-sm text-foreground font-medium">{aviso}</p>}
        <div className="grid grid-cols-2 gap-3">
          {puedeCompartir ? (
            <button
              type="button"
              onClick={compartir}
              className="h-12 rounded-xl bg-pink-600 text-white font-semibold text-sm flex items-center justify-center gap-2 cursor-pointer"
            >
              <InstagramLogo size={16} weight="bold" />
              Compartir en Instagram
            </button>
          ) : (
            <a
              href={clip.video_url}
              download="cuna-en-vivo.mp4"
              onClick={copiar}
              className="h-12 rounded-xl bg-pink-600 text-white font-semibold text-sm flex items-center justify-center gap-2"
            >
              {cargando ? <SpinnerGap size={16} className="animate-spin" /> : <DownloadSimple size={16} weight="bold" />}
              {cargando ? 'Preparando…' : 'Descargar video'}
            </a>
          )}
          <button
            type="button"
            onClick={copiar}
            className="h-12 rounded-xl border-2 border-border text-foreground font-semibold text-sm flex items-center justify-center gap-2 cursor-pointer"
          >
            <Copy size={16} weight="bold" />
            Copiar enlace
          </button>
        </div>
        <button
          type="button"
          onClick={() => onTerminar(clip.id)}
          className="h-11 rounded-xl border-2 border-border text-foreground font-semibold text-sm flex items-center justify-center gap-2 cursor-pointer"
        >
          <CheckCircle size={16} weight="bold" />
          Listo, ya la subí
        </button>
      </div>
    </div>
  )
}
