-- Rayando el CDA: «Edición por encargo» (plan del 27/12/2026).
-- El equipo pega una carpeta de Drive y una instrucción (texto o audio); el PC
-- descarga, la Agencia edita y el video queda pendiente de aprobación.
-- Solo aditiva e idempotente: tabla nueva, nada se toca en clips.
-- Aplicada contra el proyecto real el 28/12/2026 (OK de Seba).

create table if not exists rayando_cda.encargos (
    id uuid primary key default gen_random_uuid(),
    creado_en timestamptz not null default now(),
    pedido_por text not null,                      -- nombre guardado en la app (como en clips)

    -- Lo que pide el equipo
    drive_url text not null
        check (drive_url ~ '^https://drive\.google\.com/'),
    instruccion text,                              -- escrita
    instruccion_audio_path text,                   -- audio en el bucket privado «encargos»
    instruccion_audio_texto text,                  -- lo transcribe el PC (Whisper)
    formato text not null default 'vertical'
        check (formato in ('vertical', 'horizontal')),
    duracion_objetivo_seg int not null default 60
        check (duracion_objetivo_seg between 15 and 180),
    constraint encargos_con_instruccion
        check (coalesce(trim(instruccion), '') <> '' or instruccion_audio_path is not null),

    -- Avance (lo escribe solo el PC, con service_role)
    estado text not null default 'nuevo'
        check (estado in ('nuevo', 'descargando', 'editando', 'pendiente',
                          'aprobado', 'cambios', 'rechazado', 'error')),
    detalle_estado text,                           -- texto legible: «Bajando 12 de 20 videos», error, etc.
    tomado_en timestamptz,
    terminado_en timestamptz,
    version int not null default 0,                -- sube con cada «pedir cambios»

    -- Resultado
    video_url text,                                -- mp4 en Storage (de paso, para descargar)
    youtube_video_id text,                         -- archivo permanente, no listado
    portada_url text,
    duracion_seg numeric,
    informe jsonb,                                 -- mediciones y observaciones del editor de la Agencia

    -- Revisión en la app
    revisado_por text,
    revisado_en timestamptz,
    comentario_revision text                       -- qué cambiar (estado «cambios») o por qué se descarta
);

create index if not exists encargos_estado_idx on rayando_cda.encargos (estado, creado_en);

grant all on table rayando_cda.encargos to service_role;
alter table rayando_cda.encargos enable row level security;

-- La app (anon) solo LEE la lista.
grant select on table rayando_cda.encargos to anon;
drop policy if exists encargos_lectura_app on rayando_cda.encargos;
create policy encargos_lectura_app on rayando_cda.encargos
    for select to anon using (true);

-- La app (anon) solo puede REVISAR un encargo pendiente, y solo esas columnas.
-- Crear un encargo pasa por la Edge Function «crear-encargo», que pide el PIN.
grant update (estado, revisado_por, revisado_en, comentario_revision)
    on table rayando_cda.encargos to anon;
drop policy if exists encargos_revision_app on rayando_cda.encargos;
create policy encargos_revision_app on rayando_cda.encargos
    for update to anon
    using (estado = 'pendiente')
    with check (estado in ('aprobado', 'cambios', 'rechazado'));

-- Audio de las instrucciones: bucket privado; solo la Edge Function y el PC.
insert into storage.buckets (id, name, public)
values ('encargos', 'encargos', false)
on conflict (id) do nothing;
