# Edición por encargo: diseño de la pestaña y del flujo

Plan: https://claude.ai/artifact/2nBvfxUG8TGRaYgwtvbasJ (paso 1, prueba a mano con la final de Copa Chile, hecho el 27/12/2026: reel v4 aprobado por Seba).
SQL: `pipeline/migracion_encargos.sql` (sin aplicar).

## Flujo

1. **App:** pestaña «Encargos» → formulario → Edge Function `crear-encargo` (valida el PIN con el mismo límite de intentos que `publicar-clip`, sube el audio si lo hay e inserta la fila en `nuevo`).
2. **PC, en el ciclo de «Activar La Herramienta»** (después de las correcciones; los shorts siempre primero): toma un `nuevo`, lo pasa a `descargando`, baja la carpeta de Drive a `C:\Audiovisual\rayando-el-cda\encargos\<id>\` (ruta nueva), transcribe el audio de la instrucción si lo hay.
3. **`editando`:** llama a la Agencia como proceso aparte desde `C:\Proyectos\Agencia-del-Barrio` (ingesta → revisor-material con la instrucción → reel_material → medir → editor). El código de la Agencia no entra a este repo (público).
4. **`pendiente`:** sube el mp4 a YouTube no listado (canal de Recda) y a Storage para descargar; guarda `informe`.
5. **Revisión en la app:** Aprobar, Pedir cambios (texto; el PC hace la versión siguiente) o Descartar. En el prototipo la publicación es a mano (botón Descargar); después se puede conectar a `publicar-clip`.

## La pestaña

- Quinto botón en la barra: **Encargos** (con contador de los que están `pendiente`).
- Arriba, botón **Nuevo encargo**, que abre el formulario:
  - Enlace de la carpeta de Drive (se valida que sea `drive.google.com`). Ayuda: «La carpeta tiene que estar compartida con la cuenta de Rayando».
  - **¿Qué video quieres?** (texto) o **Grabar instrucción** (audio, hasta 2 minutos, con reproducir y regrabar). Basta una de las dos.
  - Formato: Vertical (por defecto) u Horizontal.
  - Duración: 30, 60 (por defecto) o 90 segundos.
  - PIN (el mismo de publicar) y **Enviar encargo**.
- Abajo, la lista de encargos, del más nuevo al más viejo. Cada tarjeta: quién lo pidió y cuándo, la instrucción, y una etiqueta de estado:
  - En cola · Bajando videos · Editando (con `detalle_estado`) · **Listo para revisar** · Aprobado · Cambios pedidos · Descartado · Error (con el motivo).
- En **Listo para revisar**: reproductor, duración, resumen del control de calidad (`informe`), botones **Aprobar**, **Pedir cambios** (abre un cuadro de texto) y **Descartar**, y **Descargar mp4**.
- La lista se refresca cada 30 s mientras haya encargos en curso.

## Seguridad

- Crear un encargo exige PIN (Edge Function con service_role). La app con la anon key solo lee la lista y solo cambia las columnas de revisión de un encargo `pendiente` (permiso por columna + RLS).
- El audio de la instrucción va a un bucket privado (`encargos`).
