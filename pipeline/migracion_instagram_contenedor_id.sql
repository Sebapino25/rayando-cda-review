-- Guarda el contenedor de Instagram que no alcanzó a quedar FINISHED,
-- para retomarlo en el siguiente intento sin volver a subir el video.
alter table rayando_cda.clips add column if not exists instagram_contenedor_id text;
alter table siempre_pasa_algo.clips add column if not exists instagram_contenedor_id text;
