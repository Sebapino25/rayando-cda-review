-- Estadio (final Copa Chile, 13 dic 2026): los momentos del estadio entran a la app
-- sin pasar por YouTube (cuota de ~6 subidas al día por canal). En SPA la columna ya
-- acepta null; en Recda no. La app ya reproduce desde video_url cuando no hay YouTube,
-- y limpiar_clips.py ya ignora los null. Idempotente: repetirla no cambia nada.
alter table rayando_cda.clips alter column youtube_video_id drop not null;
