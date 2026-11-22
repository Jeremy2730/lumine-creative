# CAMBIOS REALIZADOS — 16-nov-2026

Base: `luminecreative.zip` recibido hoy (conservado intacto como referencia). Entorno: sandbox sin Tk.

## Archivos modificados (3)

| Archivo | Problema | Solución | Motivo |
|---|---|---|---|
| `tools/remove/dialog.py` | Contenía el archivo de pruebas (MD5 idéntico a `tests/test_remove_dialog.py`); sin `RemoveDialog` → `ImportError` al arrancar | Restaurada la implementación vigente de `RemoveDialog` (de 368 líneas de pruebas a 356 de producción), con `_BAR_WIDTH, _BAR_HEIGHT = 189, 15` | Es la implementación que usan el controlador, la ventana principal y las pruebas; no se creó una clase vacía ni una copia nueva |
| `tools/remove/dialog.py` (mismo archivo, P1-1) | El `after` diferido de preparación no se cancelaba al destruir | Nuevo `_setup_job`, `_cancel_setup_job()` (idempotente) y llamada en `destroy()`; `_finish_window_setup` lo limpia | Evitar un callback sobre una ventana destruida. Sin cambio de interfaz |
| `tests/test_remove_dialog.py` | Sin prueba del cierre inmediato | Añadida `test_closing_right_after_opening_cancels_the_deferred_window_setup`; el resto sin cambios | Cubre P1-1 |

## Archivo nuevo (1)

| Archivo | Para qué |
|---|---|
| `tests/test_import_integrity.py` | 3 pruebas estáticas, sin Tk: importaciones del proyecto válidas; sin código de pruebas en producción; `RemoveDialog` existe donde se importa. Habría detectado este fallo |

## Documentos añadidos
`docs/auditoria_lumine/INFORME_AUDITORIA_LUMINE.md`, `PLAN_ARREGLOS_LUMINE.md`, `CAMBIOS_REALIZADOS.md` y `architecture/FASE2_INFORME_ARQUITECTONICO_LUMINECREATIVE.md`.

## Pruebas ejecutadas (sandbox, sin Tk)

| Ejecución | Resultado |
|---|---|
| Suite en el ZIP original | `640 passed, 4 skipped, 5 errors` (colección: falta `tkinter`/`customtkinter`) |
| Suite en el ZIP corregido | `643 passed, 4 skipped, 5 errors` → **sin regresiones** (+3 nuevas) |
| `test_import_integrity.py` en el original / corregido | 3 failed / 3 passed |
| Importación con Tk simulado, original | falla en `gui/main_window.py:61` (reproduce el error) |
| Importación con Tk simulado, corregido | OK (`tools.remove.dialog`, `gui.main_window`, `app.application`) |
| Conformidad `RemoveDialog` ↔ `RemoveView` (AST) | sin métodos faltantes |

## No verificado (PENDIENTE WINDOWS)
- `python main.py` y que se cree la ventana principal.
- Apertura de Remove, procesar, OK y Cancelar.
- Los 5 módulos con Tk (≈111 funciones), incluida la prueba nueva del `after`.
- La suite completa (la última referencia, 791 passed / 4 skipped / 0 failed, **no** se considera el estado actual).

## Cambios deliberadamente NO realizados
- **Semitono / Halftone:** ningún archivo, algoritmo, configuración ni prueba. El problema de DPI/ICC (`comic_effect.py:46`) sigue presente.
- `DesignController.remove_background()` (9 consumidores en pruebas): se conserva.
- `MainWindow._remove_dialog` sin limpiar (P2-1), `after` de Tamaño y resolución (P2-4), `STATUS_COLORS` (P2-3).
- Comportamiento de la X de Remove.
- Documentación del plan con visor único (se señala, no se edita).
- Sin ToolHost, sin documento multiobjeto, sin cambios de arquitectura, sin dependencias nuevas, sin tocar `gui/`, `tools/` ni `tests/` de la raíz (respaldos), sin commits ni etiquetas.

## Verificación recomendada en Windows (orden)
```
python main.py
python -m pytest -q
```
Después, a mano: abrir imagen → Herramientas ▸ Quitar fondo → procesar → OK; repetir con Cancelar; comprobar que el zoom manual se conserva tras OK.

---

# Ajuste posterior (16-nov-2026, tarde): X con advertencia y controles de ventana de Remove

**Estudio previo (reutilizado, no se creó otra detección).** Un «cambio pendiente» de Remove es el resultado de la sesión sin confirmar: `RemoveController._result` en estado `COMPLETED`, el mismo criterio que habilita OK (`can_ok`, `controller.py`). OK cierra la sesión y el resultado pasa al documento; volver a abrir Remove es otra sesión sin resultado, así que lo ya confirmado nunca cuenta como pendiente. Procesando, error o resultado descartado tampoco cuentan.

| Archivo | Cambio |
|---|---|
| `tools/remove/controller.py` | `has_pending_changes` (= `can_ok`) y `request_close(confirm_discard)`: sin pendientes cierra como Cancelar sin preguntar; con pendientes pregunta; «Seguir editando» no toca nada; «Descartar» ejecuta `cancel()`. `refuse_close` queda solo para el intento de cerrar Lumine. `cancel()` no se tocó |
| `tools/remove/dialog.py` | La X llama a `_on_close_request`; nuevo diálogo `_DiscardChangesDialog` y `ask_discard_changes(parent)` con los textos pedidos; la ventana **ya no es `transient`** y se eliminó el ocultado del botón X por la API de Windows (`_hide_close_button` y sus constantes), para que el sistema muestre minimizar y maximizar/restaurar |
| `gui/main_window.py` | Al intentar cerrar Lumine con Remove abierto, además de `lift()` se hace `deiconify()` para recuperar la ventana si estaba minimizada |
| `tests/test_remove_controller.py` | +9 pruebas (sin Tk) |
| `tests/test_remove_dialog.py` | Sustituida la prueba «la X se rechaza» (ya no es el comportamiento pedido) por 6 pruebas con Tk |

**Pruebas ejecutadas aquí (sin Tk):** `test_remove_controller.py` 35 passed; suite completa `652 passed, 4 skipped, 5 errors` (los mismos 5 módulos que necesitan Tk; antes 643). Dos mutaciones del código (pendiente = cualquier estado; no preguntar nunca) hacen fallar 6 y 2 de las pruebas nuevas, es decir, las detectan.
**No ejecutado (PENDIENTE WINDOWS):** las 6 pruebas con Tk del diálogo, y todo lo visual.

**Decisiones que tomé y conviene que confirmes:**
1. Con RMBG trabajando, la X se comporta como Cancelar y **no pregunta** (aún no hay resultado que perder); la ventana sigue hasta que la IA termina.
2. «Seguir editando» devuelve el control modal a Remove (el diálogo de confirmación se lleva el grab al destruirse; `_take_modal` lo retoma).
3. Quitar `transient` es la **hipótesis** de que Windows no muestra minimizar/maximizar en ventanas `transient`; no la pude verificar. Efecto colateral: Remove tendrá su propio botón en la barra de tareas.

No se tocó Semitono ni ningún otro comportamiento de Remove.


---

# Ajuste (16-nov-2026, noche): Remove como ventana hija de Lumine + Cancelar/X durante RMBG

**Estudio previo.** `RemoveDialog` es un `CTkToplevel` con `master` = Lumine. En el ajuste anterior se le quitó `transient` (hipótesis: Windows no muestra minimizar/maximizar en ventanas `transient`) y eso la convertía en una ventana con **botón propio en la barra de tareas**, es decir, un «segundo programa». Esa decisión **se revierte**: choca con la jerarquía pedida.

**Configuración adoptada (a validar en Windows):**
1. `self.transient(master)` otra vez: ventana propia de Lumine → sin icono propio en la barra de tareas; el sistema la oculta y restaura con Lumine.
2. Botones − y □ pedidos a Windows con `WS_MINIMIZEBOX | WS_MAXIMIZEBOX` (`enable_minimize_maximize`, `ctypes`, solo Windows, fallo silencioso).
3. Minimizar desde Remove (`<Unmap>`): se minimiza también Lumine y un sondeo cada 150 ms devuelve Remove (y el control modal) cuando Lumine se recupera. Remove no queda minimizada sola.
4. Maximizar/restaurar son del sistema y solo afectan a Remove; no se toca ninguna geometría de Lumine.
5. Cancelar y X **con RMBG trabajando**: solo `RemoveView.alert()` → `winsound.MessageBeep(MB_ICONEXCLAMATION)` (respaldo `bell`). Sin diálogo, sin texto, sin cambio de estado, sin repintado; la tarea sigue y la sesión termina como siempre (COMPLETED/ERROR).

| Archivo | Cambio |
|---|---|
| `tools/remove/controller.py` | `RemoveView.alert()`; `cancel()` y `request_close()` en PROCESSING solo llaman a `alert()`. Eliminado el mecanismo «cancelar pendiente» (`_cancel_requested`, `cancel_requested`, `_discard`, estado `CANCELLED`, mensajes asociados), que ya era inalcanzable. `can_cancel` sigue activo procesando |
| `tools/remove/dialog.py` | `transient`, `alert()`, `_on_unmap`/`_follow_main_window` (+ cancelación en `destroy`), llamada a `enable_minimize_maximize`; docstrings reescritos |
| `tools/remove/window_policy.py` (nuevo) | Lógica sin Tk: `follows_main_minimize`, `main_is_restored`, `play_warning_sound`, `enable_minimize_maximize` |
| `tests/test_remove_controller.py` | Pruebas de cancelación reescritas al nuevo comportamiento (37 pasan) |
| `tests/test_remove_window_policy.py` (nuevo) | 9 pruebas sin Tk |
| `tests/test_remove_dialog.py` | Pruebas con Tk: sonido (Cancelar y X), procesamiento continúa, hija de Lumine, minimizar/restaurar/maximizar (estas 3, solo Windows) |

**Ejecutado aquí (sin Tk ni Windows):** suite `663 passed, 4 skipped, 5 errors` (los mismos 5 módulos que necesitan `customtkinter`); `test_remove_controller.py` 37 passed; importación con Tk simulado OK. Mutación (quitar el `alert`) hace fallar 4 pruebas.
**PENDIENTE WINDOWS:** todas las pruebas con Tk de `test_remove_dialog.py` y todo lo visual (ver lista manual en la entrega). Los puntos 1–4 son hipótesis sobre Tk/Windows.

Sin cambios en OK, Semitono, documento, zoom de Lumine ni visor.

---

# Histórico superado: intentos v4, v5 y v6 (minimizar Remove)

Los intentos v4 (botón − propio con *subclassing* nativo), v5 (cierre fatal de Python por llamar a Tk desde un callback nativo) y v6 (ocultar/restaurar Remove con Lumine) **ya no existen en el código**: la decisión v7 retiró todo ese mecanismo. Se conserva solo la lección técnica: *un callback nativo (ctypes/WNDPROC) nunca debe llamar a Tk/Tcl*. El detalle de esos intentos se retiró de este documento en la limpieza previa a Git para que no contradiga el estado actual.


# Decisión (17-nov-2026): Remove sin botón minimizar — v7 (sustituye a v5 y v6)

**Decisión tuya:** Remove ya no minimiza Lumine ni se minimiza; su barra de título solo tiene maximizar/restaurar y cerrar. Lumine no se toca.

**Eliminado de v5/v6 (todo era exclusivo de minimizar Remove):**
- `window_policy.py`: `is_minimize_command`, `install_minimize_hook`, `MinimizeHook`, `_KEEP_ALIVE` (la subclasificación `WNDPROC` y el `PostMessageW`), `window_report`/`log_window_report` (diagnóstico de la investigación), el estilo `WS_MINIMIZEBOX` y el parámetro `minimize` (`enable_minimize_maximize` → `enable_maximize`).
- `dialog.py`: el gancho nativo, `_on_main_unmap`, `_on_main_map`, `_retake_modal`, `_cancel_modal_job`, `_watch_main_window` y sus registros débiles, `_hidden_with_main`, `_modal_job`, `_MODAL_RETAKE_MS`, `import weakref` y todo su texto en el docstring.
- `gui/main_window.py`: el `deiconify()` añadido en v2 (solo servía para recuperar una Remove minimizada). El archivo vuelve a ser **idéntico al original recibido**.
- Pruebas de minimizar (v3–v6).

**Conservado:** `transient(master)` (Remove delante de Lumine y sin icono propio), `grab_set` modal diferido, `enable_maximize` (`WS_MAXIMIZEBOX`), sonido de advertencia, X con advertencia, Cancelar/X sin efecto durante RMBG, OK, visor, Semitono. El minimizar de Lumine no se toca: no existe ya ningún enlace sobre su ventana.

**Pruebas nuevas/ajustadas:** `enable_maximize` solo añade `WS_MAXIMIZEBOX` y nunca el de minimizar; el módulo ya no expone nada de minimización; ningún archivo de producción conserva código de minimización (análisis de código, sin docstrings); Windows: la barra de título de Remove tiene maximizar y no minimizar, y Lumine sin Remove se minimiza igual.

**Ejecutado aquí:** suite sin Tk `663 passed, 4 skipped, 5 errors` (los mismos 5 módulos con `customtkinter`); importación con Tk simulado OK. **PENDIENTE WINDOWS:** que Remove no muestre −, que maximizar/restaurar y la X sigan igual, y qué hace Remove cuando minimizas Lumine desde la barra de tareas (no es parte de esta decisión; solo observar).

---

# Ajuste (17-nov-2026): mensajes de estado de Lumine más limpios — v8

**Investigación.**
1. *Dónde se generan.* `DesignController` (`run_task`, `run_tool`, `commit_preview`, `warn`, `_require_image`) y `FileController` (abrir, guardar, extensión no válida) llaman a `view.show_status(mensaje, nivel)`.
2. *Sistema centralizado.* Sí, y único: `show_status` → `MainWindow.show_status` → `StatusPanel.set_message`, que pintaba «Estado: …» con color por nivel (`StatusLevel`: INFO, SUCCESS, WARNING, ERROR). La barra de progreso (`set_busy`/`show_progress`) es un canal aparte.
3. *Clasificación.* INFO = rutina («📂 Abriendo imagen…», «💾 Guardando…», inicio de herramienta, y el «Estado: Listo» inicial); SUCCESS = «✅ Imagen cargada», «💾 Imagen guardada en…», «herramienta aplicada (N × M px)». WARNING = «⏳ Espera a que termine el proceso actual», «Primero abre una imagen», «Extensión no válida», validaciones de Tamaño y resolución. ERROR = «No se pudo abrir/guardar/procesar…».
4. *Referencia Remove (sin modificarlo).* Su vista deja pasar solo `WARNING` y `ERROR`; los demás niveles se muestran vacíos.

**Cambio (mismo criterio, mismo canal, sin mecanismo nuevo):**
- `design_controller.py`: `NOTEWORTHY_LEVELS` y `user_visible_status(mensaje, nivel)` junto a `StatusLevel` (sin Tk, probable). Los controladores **siguen emitiendo todos los niveles** (nada cambia para sus pruebas ni otras vistas).
- `status_panel.py`: `set_message` muestra solo avisos y errores; lo rutinario deja el texto vacío (y borra un aviso anterior ya obsoleto). Texto inicial vacío en vez de «Estado: Listo». La barra de progreso y su detalle («etapa · % — mensaje») no se tocan.
- No se elimina ningún log técnico (`logger.error` con detalle en `run_task` sigue igual; hay una prueba que lo comprueba).

**Efecto visual a tener en cuenta:** el panel inferior de estado queda siempre colocado (alto fijo), así que en reposo es un recuadro sin texto. No lo oculté para no cambiar el tamaño del visor (zoom/encuadre); si prefieres que desaparezca cuando no hay nada que decir, es un ajuste aparte.

| Archivo | Cambio |
|---|---|
| `app/controllers/design_controller.py` | + política `user_visible_status` |
| `gui/panels/status_panel.py` | usa la política; sin «Estado: Listo» |
| `tests/test_status_messages.py` (nuevo) | 9 pruebas sin Tk |

**Ejecutado aquí:** suite `672 passed, 4 skipped, 5 errors` (los 5 módulos con `customtkinter`, sin cambios); importación con Tk simulado OK; mutación (mostrar SUCCESS) hace fallar 6 de las 9 pruebas nuevas. **PENDIENTE WINDOWS:** ver el panel en pantalla (sin texto al abrir/aplicar/guardar; con aviso o error cuando corresponda) y la prueba Tk existente `test_file_menu_gui.py:334` («Primero abre una imagen» sigue visible).

No se tocaron Remove, Semitono, carga, visor, zoom, herramientas, barra de progreso ni arquitectura.

---

# Política global de conservación de tamaño y resolución — v9
Informe completo: `docs/auditoria_lumine/AUDITORIA_CONSERVACION_TAMANO_RESOLUCION.md`.

| Archivo | Cambio |
|---|---|
| `core/image_metadata.py` (nuevo) | qué se protege (`dpi`, `icc_profile`) y `restore_metadata` |
| `core/operation.py` | contrato `changes_geometry` / `changes_resolution` |
| `core/image_pipeline.py` | hace cumplir el contrato tras cada operación (+ log de diagnóstico) |
| `tools/size_resolution/core.py` | declara su excepción |
| `tests/test_metadata_preservation.py` (nuevo) | 30 pruebas |

Remove y `comic_effect.py` no se modificaron. Efecto: Semitono ahora conserva PPI e ICC por la política global. Ejecutado: `702 passed, 4 skipped, 5 errors` (Tk). Pendiente Windows: repetir el caso con rembg real.

---

# Limpieza documental previa a Git — v10 (17-nov-2026)

Sin cambios de código ni de pruebas. Eliminados: `docs/auditoria_lumine/finalizar_etapa_0/diff_final.patch` (diff antiguo de un estado ya superado), `docs/auditoria_lumine/architecture/FASE_2_DISENO_ARQUITECTONICO.md` (archivo vacío) y la copia duplicada `docs/auditoria_lumine/FASE2_INFORME_ARQUITECTONICO_LUMINECREATIVE.md` (idéntica a la de `architecture/`, salvo saltos de línea). Actualizados: `README.md` (reescrito para el estado real), `tools/size_resolution/README.md` (se retiró la "limitación conocida" que la política de conservación ya resolvió), `.gitignore` (ampliado) y este registro (se condensó el relato superado de v4–v6).


---

# v11 (18-nov-2026): identidad, zoom sin imagen y formatos de apertura

**Etapa 1 — nombre.** `Settings.app_title = "Lumine Creative"`; el encabezado ya no lo pasa a mayúsculas. El autor no cambia. Prueba nueva: `tests/test_app_identity.py`.

**Etapa 2 — zoom sin imagen.** `ImagePanel` oculta la barra de zoom (`grid_remove`) mientras no hay imagen y la muestra en `show()` antes de medir el área. Remove no se modificó (muestra su imagen al construirse, por lo que su barra aparece desde el principio). Pruebas de ventana nuevas en `test_image_panel_interaction.py`, `test_image_panel_viewport.py` y `test_remove_dialog.py` (solo ejecutables con Tk).

**Etapa 3 — formatos.** Se pueden abrir JPG, JPEG, JPE, JFIF, PNG, WebP, BMP, TIF, TIFF y GIF; guardar sigue siendo PNG o JPG. `ImageLoader.load` normaliza 16 bits a 8, descarta el DPI `(1, 1)` por omisión de los TIFF sin resolución y deja avisos (`open_notes`) para animaciones, TIFF de varias páginas, más de 8 bits y CMYK; `FileService.open` los devuelve en `OpenResult.notes` y `FileController` los muestra como advertencia. Pruebas: `tests/test_open_formats.py` (72) y `tests/test_open_dialog_filter.py` (necesita tkinter).

Limitaciones que permanecen: CMYK sin gestión de color; TIFF sin comprimir de grises/16 bits con orientación EXIF 5–8 se abre sin girar (Pillow).

---

# v12 (19-nov-2026): Etapa 4, servicio de archivos recientes

Base: v11 (validada en Windows por el autor). Sin pantalla de inicio, miniaturas ni caché.

| Archivo | Cambio |
|---|---|
| `app/services/recent_files.py` (nuevo) | `RecentFiles`: registrar, consultar, retirar, limpiar, depurar ausentes; JSON atómico; ruta normalizada; JSON corrupto apartado como `.corrupt`; sin Tkinter |
| `config/settings.py` | `default_user_data_dir()` (`%APPDATA%\LumineCreative`, macOS, XDG; `LUMINE_DATA_DIR`), `Settings.data_dir`, `Settings.recent_files_limit = 20` |
| `app/controllers/file_controller.py` | parámetro opcional `recent_files`; registra en `done()` de `_start_open`, solo tras abrir y mostrar bien; un fallo del historial no interrumpe la apertura |
| `app/application.py` | `build_controllers` crea el servicio y lo inyecta |
| `tests/conftest.py` | aísla los datos de usuario (`LUMINE_DATA_DIR` a una carpeta temporal) en todas las pruebas |
| `tests/test_recent_files.py`, `tests/test_recent_files_integration.py` (nuevos) | 59 pruebas |
| `README.md` | sección del servicio y de la ubicación del JSON |

Limitaciones: las rutas se comparan de forma léxica (sin resolver enlaces ni nombres 8.3); comprobar existencia puede tardar con unidades de red caídas (la futura interfaz debería consultarlo fuera del hilo principal); la vía heredada `DesignController.open_image` no registra (la interfaz no la usa); aún no hay forma de consultar el servicio desde la ventana.

---

# v13 (21-nov-2026): Etapa 5, servicio de miniaturas y caché

Base: v12 (validada en Windows: 1007 passed, 4 skipped). Sin pantalla de inicio, tarjetas ni listas; ninguna miniatura se muestra todavía.

| Archivo | Cambio |
|---|---|
| `app/services/thumbnails.py` (nuevo) | `ThumbnailService` (`get`, `remove`, `retain`, `clear`, `prune`, `cache_size`, `cache_key`) y `Thumbnail`; sin Tkinter ni dependencia de `RecentFiles` |
| `config/settings.py` | `THUMBNAILS_FOLDER`, `thumbnail_max_size` (256×256), `thumbnail_jpeg_quality` (85), `thumbnail_cache_max_bytes` (50 MiB), `Settings.thumbnails_dir` |
| `app/application.py` | fábrica `build_thumbnail_service(settings)`; no está conectada a `build_controllers` |
| `tests/test_thumbnails.py`, `tests/test_thumbnails_integration.py` (nuevos) | pruebas del servicio y de su convivencia con `RecentFiles` |
| `README.md` | sección de miniaturas, estructura y estado |

Invalidación: cambia el tamaño o la fecha (ns) del original, la caja o la calidad → nombre distinto → se regenera y se borran las versiones anteriores del mismo original. Caché ilegible o fuera de la caja → se descarta y se regenera. Original ausente → `None` sin tocar la caché. Limpieza: límite de bytes (menos usadas primero, la recién escrita protegida) y `remove`/`retain`/`clear` bajo demanda. `RecentFiles` y su JSON no cambian.

Limitaciones: no se conserva el perfil ICC en la miniatura; generar es trabajo de disco/CPU y la interfaz debe pedirlo fuera del hilo principal; las rutas se comparan de forma léxica (igual que `RecentFiles`); en TIFF de grises/16 bits con EXIF 5–8 Pillow no gira (como al abrir); un original reemplazado conservando tamaño y fecha exactos no se detecta.

---

# v14 (21-nov-2026): Etapa 6, pantalla de inicio integrada

Base: v13 corregida (validada en Windows con la aserción de `test_thumbnails.py` ya corregida: 1109 passed esperados). `RecentFiles`, `ThumbnailService`, el JSON de recientes, `image_panel.py`, `ViewportModel`, `ViewportRenderer`, `tools/` y el PDF del árbol no cambian.

| Archivo | Cambio |
|---|---|
| `app/controllers/start_controller.py` (nuevo) | `StartController`, `StartItem`, `StartScreenView` y utilidades puras (`fit_inside`, `shorten_middle`, `shorten_path`); sin Tkinter |
| `gui/panels/start_view.py` (nuevo) | `StartView`: bienvenida, «Abrir imagen…», tarjetas de recientes, estado vacío, «No disponible» |
| `gui/main_window.py` | parámetro opcional `start_controller`; `StartView` en la celda del visor; `_sync_center_view` (`tkraise` según `_snapshot is None`); el sondeo entrega los resultados; el cierre cierra el controlador |
| `gui/panels/__init__.py` | exporta `StartView` |
| `app/controllers/file_controller.py` | propiedad `recent_files` y `set_opened_listener` (aviso tras abrir y registrar bien; un fallo del oyente no interrumpe la apertura) |
| `app/application.py` | `build_start_controller` y su uso en `DesignApplication.run` |
| `tests/test_start_controller.py` (nuevo) | lógica, hilos, generaciones, ausentes, integración con la pila real (sin Tk) |
| `tests/test_start_view.py` (nuevo) | widgets reales y `MainWindow` (necesitan tkinter y display; se saltan sin ellos) |
| `README.md` | sección «Pantalla de inicio», estructura y estado |

Reutilizado: `RecentFiles` (instancia del `FileController`), `build_thumbnail_service`, `BackgroundTaskRunner` y el sondeo de 50 ms de `MainWindow`, `FileController.open_path`/`open_dialog`, `PrimaryButton`, `ImagePanel` intacto.

Limitaciones: no existe «Cerrar documento», así que tras abrir una imagen no se vuelve al inicio; la lista no se puede ordenar, buscar ni editar; hasta 20 recientes (`recent_files_limit`) en una cuadrícula con desplazamiento; las miniaturas no conservan el perfil ICC; las pruebas de `StartView`/`MainWindow` requieren Windows (o `xvfb`) y no se pueden ejecutar en el entorno de desarrollo (sin tkinter): en la primera validación en Windows fallaron 4 (3 aserciones sobre `winfo_manager` del marco desplazable, que devuelve `canvas`, y una carrera de la prueba de reapertura); se corrigieron ocultando un contenedor propio en vez del marco desplazable.

---

# v15 (21-nov-2026): ajuste visual de la pantalla de inicio

Base: v14 (referencia en Windows: 1173 passed, 4 skipped). Solo distribución; el diseño interno de la bienvenida (colores, tipografías, tarjetas, miniaturas, estado vacío, «No disponible») no cambia.

Qué era cada elemento (`gui/main_window.py`): el encabezado interior «Lumine Creative / by …» es `MainWindow._build_header` (fila 0); el rectángulo oscuro inferior es `StatusPanel` (fila 3, barra de estado vacía); el panel de bienvenida es `StartView` (fila 1).

| Archivo | Cambio |
|---|---|
| `gui/main_window.py` | `_sync_layout`: con la pantalla de inicio delante se oculta el encabezado y la barra de estado vacía (`grid_remove`) y `StartView` toma el espacio (`pady` 16/16); la barra de estado reaparece si hay aviso, error o trabajo en curso (conserva su función al fallar o tardar una apertura); con el visor todo igual que antes. Se guardan `_header`, `_status_message_shown` y `_status_busy` |
| `tests/test_start_view.py` | 8 pruebas nuevas de distribución (necesitan tkinter y display) |
| `README.md` | nota de distribución |

Sin cambios: barra de título y nombre de la aplicación, menú «Archivos»/«Herramientas», `Settings.author` y `app_title`, `StartView`, `StartController`, `RecentFiles`, `ThumbnailService`, `FileController`, visor, `tools/`, PDF del árbol. El encabezado y la barra de estado siguen existiendo; solo se ocultan mientras se ve el inicio. Una vez abierta una imagen reaparecen y no se vuelve al inicio (aún no hay «Cerrar documento»).

Pendiente de validar en Windows: las pruebas de distribución y el aspecto real maximizada, en ventana normal y al redimensionar.

---

# v16 (21-nov-2026): botón Inicio (🏠), flecha de regreso (←) y reemplazo seguro del documento

Base: v15 (referencia en Windows: 1180 passed, 5 skipped; no es validación de v16).

**Auditoría previa.** Cambios pendientes: ya existía un mecanismo fiable, `DocumentState.has_unsaved_changes(operaciones)` (compara la tupla de operaciones aplicadas con las del último guardado/apertura); no se creó ninguna bandera nueva. Punto común de apertura: `FileController.open_path` (menú Abrir…, Ctrl+O, «Abrir imagen…» y recientes convergen ahí) con `_confirm_discard` (Guardar/Descartar/Cancelar, una vez por intento; cancelar o fallar el guardado corta la apertura; un error al abrir deja el documento anterior). Lo que faltaba: distinguir documento y vista visible, los botones, no reabrir el archivo ya abierto y el texto del diálogo.

| Archivo | Cambio |
|---|---|
| `app/navigation.py` (nuevo) | `ViewNavigation`/`CenterView`: vista pedida (inicio/editor) independiente del documento; ``visible(has_document)`` recibe el dato, no lo guarda |
| `gui/components/nav_bar.py` (nuevo) | `NavBar`: botones 🏠 y ← (nunca a la vez) con tooltips «Volver al inicio» / «Volver al documento» |
| `gui/components/tooltip.py` (nuevo) | `Tooltip` mínimo (sin dependencias; un fallo no afecta al botón) |
| `gui/main_window.py` | `ViewNavigation`; `show_start`/`show_editor`/`show_document`; `_start_front` en lugar de `_snapshot is None` para elegir la vista; `NavBar` en la fila del encabezado (visible solo con documento; deshabilitada con tareas en curso); las herramientas del menú vuelven al editor antes de ejecutarse; `show_snapshot` pide el editor |
| `app/controllers/file_controller.py` | `open_path`: si el archivo pedido es el del documento (origen o último destino, ruta normalizada) no reabre ni pregunta y pide a la vista mostrar el editor (`show_document`, opcional) |
| `gui/components/dialogs.py` | el diálogo de cambios pendientes añade «¿Deseas guardar los cambios antes de continuar?» (los botones son los nativos Sí/No/Cancelar de Windows) |
| `tests/test_navigation.py`, `tests/test_document_replacement.py` (nuevos) | lógica y flujos sin Tk, ejecutables sin display |
| `tests/test_start_view.py` | pruebas de ventana de botones y navegación (necesitan tkinter y display) |
| `README.md` | navegación y reemplazo seguro |

Decisiones: (1) la barra de menús de Windows es nativa y no admite botones con tooltip, por lo que 🏠/← van en una barra de iconos justo debajo del menú, a la izquierda (no dentro de la barra nativa); (2) con documento abierto la vista de inicio conserva el diseño de v15 (sin encabezado ni barra de estado vacía); (3) elegir el archivo ya abierto con cambios pendientes solo vuelve al editor (no recarga: no sirve para «revertir»; para ello se abre otro archivo y se descartan los cambios).

Sin cambios: `tools/`, `StartController`, `StartView`, `RecentFiles`, `ThumbnailService`, `ImagePanel`, `ViewportModel`, `ViewportRenderer`, el botón minimizar, el formato de recientes y el PDF del árbol.

Validación en Windows de v16 (primera ejecución): 1221 passed, 2 failed, 4 skipped. Los dos fallos eran pruebas anteriores que describían comportamientos que v16 cambia a propósito: (1) `test_no_tool_buttons_remain_in_the_main_window_but_the_pipeline_history_does` no esperaba los botones de navegación 🏠/← (ahora se excluyen esos dos widgets concretos y se comprueba su texto; cualquier otro botón sigue fallando); (2) `test_reopening_the_same_file_fits_again` suponía que pedir el archivo ya abierto lo recarga y lo ajusta; la petición de v16 evita esa reapertura (el visor conserva su zoom). La prueba pasó a `test_reopening_the_same_file_does_not_reload_nor_change_the_view` y comprueba además que otro archivo sí se ajusta.

Limitaciones: la detección de cambios sigue dependiendo de la etiqueta de las operaciones (dos operaciones con igual nombre y etiqueta serían indistinguibles); no hay «Cerrar documento»; las pruebas de `MainWindow`/botones/tooltip solo se pueden ejecutar en Windows (o con `xvfb`), no en el entorno de desarrollo.
