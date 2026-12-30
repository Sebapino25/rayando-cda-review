-- Encargos de hasta 10 minutos (pedido de Seba, 30/12/2026: «Hasta 10 minutos me parece el límite razonable»).
-- Solo afloja el tope de duración de las tablas encargos (Rayando y SPA). No toca clips.
-- Idempotente: se puede correr de nuevo.
alter table rayando_cda.encargos drop constraint if exists encargos_duracion_objetivo_seg_check;
alter table rayando_cda.encargos add constraint encargos_duracion_objetivo_seg_check
    check (duracion_objetivo_seg between 15 and 600);
alter table siempre_pasa_algo.encargos drop constraint if exists encargos_duracion_objetivo_seg_check;
alter table siempre_pasa_algo.encargos add constraint encargos_duracion_objetivo_seg_check
    check (duracion_objetivo_seg between 15 and 600);
