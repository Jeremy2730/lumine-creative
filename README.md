# LumineCreative

**LumineCreative (Lumine)** es una aplicación de escritorio (Python + CustomTkinter) para preparar imágenes para impresión DTF. Abre JPG, JPEG, JPE, JFIF, PNG, WebP, BMP, TIF, TIFF y GIF, guarda en PNG o JPG, y ofrece herramientas de edición que se aplican sobre la imagen actual, en el orden en que se usan: **quitar fondo**, **semitono** (efecto cómic), **tamaño y resolución** (cm/mm/pulgadas/píxeles y PPI, con o sin remuestreo) y **dar nitidez**.

> El nombre de la aplicación («Lumine Creative») sale de `Settings.app_title` y se usa tal cual en el título de la ventana y en el encabezado, con el autor debajo (`Settings.author`).

## Qué es Lumine y cómo se organiza

**Lumine es la aplicación anfitriona.** Es dueña de lo compartido y las herramientas lo *usan*, no lo duplican:

| Responsabilidad del núcleo de Lumine | Dónde vive |
|---|---|
| Ventana principal, menú, atajos, título, cierre | `gui/main_window.py`, `gui/components/` |
| Visor de imagen (zoom, paneo, ajuste) | `gui/panels/image_panel.py`, `gui/viewport*.py` |
| Documento y archivos (abrir, guardar, cambios pendientes) | `app/controllers/file_controller.py`, `app/services/` |
| Motor de procesamiento (vista previa / confirmar, versión de imagen) | `core/design_engine.py`, `core/image_pipeline.py` |
| Política de conservación de tamaño, resolución y metadatos | `core/image_pipeline.py`, `core/image_metadata.py` |
| Una sola compuerta de tareas y política de interacción | `app/controllers/design_controller.py`, `app/interaction.py` |
| Mensajes de estado | `DesignController.show_status` → `gui/panels/status_panel.py` |

**Las herramientas** son `ImageOperation` registradas en `app/application.py` (`build_tool_registry`) y usan esa infraestructura:

- **Dar nitidez**, **Semitono** y **Tamaño y resolución** se aplican directamente sobre el motor; Tamaño y resolución abre un diálogo modal propio.
- **Quitar fondo (Remove)** es una herramienta integrada, **no una aplicación independiente**: abre un espacio de trabajo (`tools/remove/`) que ocupa temporalmente la ventana de Lumine, como ventana hija modal con su propio visor para comparar. No duplica el motor ni el documento: procesa con el mismo `DesignEngine` (vista previa y confirmar) y, al aceptar, el resultado pasa a la imagen de trabajo de Lumine. La ventana de Remove solo tiene maximizar/restaurar/cerrar (sin minimizar, por decisión de diseño).

## Requisitos

- Python 3.10 – 3.13 (con Tkinter; en Linux: `sudo apt install python3-tk`)
- Dependencias en `requirements.txt` (versiones fijadas). La primera vez que se quita un fondo, `rembg` descarga su modelo (~170 MB).

## Instalación

```bash
python -m venv .venv
# Windows:      .venv\Scripts\activate
# Linux / macOS: source .venv/bin/activate
pip install -r requirements.txt
```

## Ejecución

```bash
python main.py
```

## Archivos: abrir y guardar

Todo está en el menú **Archivos** (y en sus atajos). Ya no hay botones grandes de abrir/guardar.

| Acción | Atajo | Qué hace |
|---|---|---|
| Abrir… | `Ctrl+O` | Abre una imagen (JPG, JPEG, JPE, JFIF, PNG, WebP, BMP, TIF, TIFF o GIF). |
| Guardar | `Ctrl+S` | Escribe en el destino del documento; si aún no tiene, equivale a Guardar como. |
| Guardar como… | `Ctrl+Mayús+S` | Siempre pregunta ruta, nombre y formato (PNG o JPG). |
| Salir | — | Cierra la aplicación (igual que la X de la ventana). |

El menú **Herramientas** es el único acceso a las herramientas (Quitar fondo, Semitono, Tamaño y resolución…, Dar nitidez): la ventana ya no tiene botones por herramienta y el espacio lo ocupa la imagen. Se mantiene el encabezado con el nombre de la aplicación y el autor, y el estado de la aplicación debajo de la imagen. El panel "Pipeline / procesos aplicados" está **oculto por ahora**: el historial de operaciones sigue registrándose (`ProcessingState`, detección de cambios pendientes) y el panel se sigue alimentando, solo no se muestra. El título de la ventana muestra el documento actual y un `*` si tiene cambios sin guardar.

**Abrir**
- Se corrige la orientación EXIF antes de convertir a RGBA (una foto de celular se abre ya girada correctamente).
- Si el archivo no se puede abrir, se muestra un error y se conserva el documento actual.
- **Abrir:** JPG, JPEG, JPE, JFIF, PNG, WebP, BMP, TIF, TIFF y GIF (`Settings.allowed_extensions`). **Guardar** sigue limitado a PNG y JPG.
- **Particularidades de la apertura** (`tools/image_loader.py`; cuando algo no se conserva, la barra de estado muestra una advertencia):
  - *16 bits* (PNG o TIFF de grises, TIFF entero o flotante): se normalizan a 8 bits sin saturar y sin cambiar la apariencia; el archivo original no se modifica.
  - *TIFF sin resolución declarada*: la resolución queda **desconocida** (no se toma el `(1, 1)` por omisión de Pillow). Lo mismo si la unidad es «ninguna».
  - *GIF/WebP animados* y *TIFF de varias páginas*: se abre solo el primer fotograma/página, con aviso; la animación completa no se edita ni se guarda.
  - *Transparencia*: PNG, WebP y GIF conservan su alfa (el GIF solo admite alfa de 1 bit).
  - *Perfiles ICC*: se conservan los RGB. Los de grises o CMYK se descartan porque ya no describen los píxeles. **Limitación:** una imagen CMYK se convierte a RGB sin gestión de color (se avisa) y sus colores pueden diferir del original.
  - *Limitación conocida de Pillow:* un TIFF sin comprimir de grises o de 16 bits con orientación EXIF 5–8 se abre sin girar.

**Guardar y Guardar como**
- **El archivo original nunca se sobrescribe en silencio**: un archivo recién abierto no tiene destino, así que el primer Guardar abre Guardar como (nombre sugerido `<original>_editada.<ext>` en la carpeta del original, sin pisar archivos existentes).
- El formato lo decide la extensión elegida (`.png` → PNG; `.jpg`/`.jpeg` → JPEG). Una extensión no admitida se rechaza sin escribir nada.
- Si cancelas un diálogo, o si guardar falla, el documento no se marca como guardado y su destino no cambia.
- La escritura es atómica: se escribe un archivo temporal en la misma carpeta y solo al terminar bien sustituye al destino. Un fallo no deja un archivo final a medias ni daña uno existente.

**Transparencia**
- PNG conserva el canal alfa. La imagen de trabajo siempre conserva su transparencia.
- JPG no admite transparencia. Si la imagen tiene píxeles transparentes (se comprueba el canal alfa, no solo el modo de color), la aplicación pregunta si quieres aplanarla sobre fondo blanco. Si aceptas, se guarda una **copia** compuesta sobre blanco; si cancelas, no se escribe nada.
- El formato sugerido en Guardar como es PNG si hay transparencia real; si no, el del último guardado o el del archivo de origen.

**Calidad y metadatos**
- Calidad JPG explícita de 95 (`Settings.jpg_quality`; el valor por defecto de Pillow es 75).
- Se conservan el DPI y el perfil ICC cuando es posible. Solo se conservan perfiles **RGB**: tras convertir a RGBA, un perfil CMYK o de grises ya no describiría los colores, y se descarta.
- **No se conservan** el resto de metadatos del original (EXIF, XMP, comentarios, miniaturas).
- En PNG el DPI se guarda como píxeles/metro y puede releerse con una deriva mínima (300 → 299.9994); en JPG es exacto.

**Cambios pendientes**
- Se compara la lista de operaciones aplicadas con la que había al abrir o guardar por última vez. Al abrir una imagen el documento queda limpio; al aplicar una herramienta, modificado; al guardar bien, limpio.
- Si abres otro archivo o cierras con cambios pendientes, se ofrece **Guardar**, **Descartar** o **Cancelar**. Si Guardar se cancela o falla, no se continúa con la apertura ni el cierre.
- No se cierra la aplicación mientras hay un proceso en curso (se avisa y hay que esperar).

## Visor de imagen

La imagen se dibuja en un canvas cuya geometría la dicta un modelo (`gui/viewport.py`), con interacción en `gui/viewport_interaction.py` y píxeles producidos por un renderizador aparte (`gui/viewport_renderer.py`); `ImagePanel` solo conecta todo con Tk. Remove usa el mismo visor (con piso de zoom y tablero de transparencia) en su propio espacio de trabajo.

- **Al abrir una imagen** se ajusta entera al área disponible y se centra; las imágenes pequeñas se amplían para aprovechar el espacio, hasta un máximo del 3200 %. La proporción original se conserva siempre.
- **Zoom y paneo:** rueda del ratón anclada al cursor, botones **−**, **+**, **Ajustar** y **100 %** con indicador de porcentaje, (los botones solo se muestran cuando hay una imagen abierta; sin ella la pantalla queda limpia) y paneo con el botón central o con espacio + botón izquierdo.
- **Al aplicar una herramienta** sobre el mismo documento se conservan el zoom y el encuadre; si cambian las dimensiones (Tamaño y resolución) el encuadre se conserva en proporción. Abrir otra imagen vuelve a ajustar.
- **Al cambiar el tamaño de la ventana** se reajusta (o se conserva el centro, en zoom manual), agrupando las ráfagas de eventos en un único renderizado.
- **Solo es visualización.** El visor guarda una referencia a la imagen del motor (no una copia) y nunca la modifica.
- **Imágenes grandes:** con zoom menor al 100 % se dibuja desde niveles reducidos construidos una vez por imagen y reutilizados.

## Quitar fondo y Semitono

Son dos herramientas independientes:

- **Quitar fondo:** solo `rembg`.
- **Semitono (cómic):** vuelve transparente el negro puro y mezcla una trama en relieve. No depende de `rembg` y se puede aplicar antes o después.

Los parámetros del semitono (`comic_black_threshold`, `comic_pattern_contrast`, `comic_blend_alpha`) están en `config/settings.py`.

## Tamaño y resolución

Herramienta propia con su documentación en [`tools/size_resolution/README.md`](tools/size_resolution/README.md). Con ella ya no existe una herramienta "Redimensionar" aparte.

## Pantalla de inicio

Mientras no hay ninguna imagen abierta, el espacio central muestra la pantalla de inicio (`gui/panels/start_view.py`): bienvenida, «Abrir imagen…» (el mismo comando del menú Archivo) y una cuadrícula con los archivos recientes (miniatura, nombre y carpeta). Un archivo que ya no existe se muestra atenuado como «No disponible» y no se quita del historial (puede ser una unidad desconectada). Sin recientes aparece un estado vacío. Al abrir una imagen pasa a verse el visor.

- **Misma ventana, un solo visor:** `ImagePanel` y `StartView` ocupan la misma celda de `MainWindow` y viven siempre; `MainWindow._sync_center_view` pone uno delante con `tkraise()` según `_snapshot is None` (no hay bandera aparte). No se destruye ni se recrea nada al alternar, y el visor conserva su zoom y encuadre.
- **Datos y segundo plano:** `app/controllers/start_controller.py` (`StartController`, sin Tkinter) coordina `RecentFiles` y `ThumbnailService`: lee el historial, comprueba qué archivos existen y genera/lee las miniaturas en un hilo del `BackgroundTaskRunner` y entrega los resultados a la vista solo desde el sondeo de 50 ms de `MainWindow` (hilo de la GUI). La lista aparece primero y las miniaturas llegan una a una; cada refresco descarta los resultados de los anteriores.
- **Abrir un reciente:** `StartController.open_item` llama a `FileController.open_path` (único punto de apertura); no hay una segunda lógica. Tras abrir bien un archivo, `FileController` avisa (`set_opened_listener`) y la lista se actualiza.
- **Servicios sin cambios de contrato:** `RecentFiles` y `ThumbnailService` no conocen la pantalla; `application.build_start_controller` reutiliza el historial del `FileController` y `build_thumbnail_service`. La caché se depura con `retain` usando las rutas del historial (las ausentes se conservan).
- **Distribución:** con la pantalla de inicio delante, `MainWindow._sync_layout` retira el encabezado interior (el nombre ya está en la barra de título) y la barra de estado mientras esté vacía, de modo que el panel ocupa todo el espacio central; si hay un aviso, un error o trabajo en curso, la barra de estado vuelve a aparecer. Con el visor delante todo queda como antes. Solo cambia la visibilidad (`grid_remove`/`grid`) y los márgenes, con el `grid` existente.
- **Volver al inicio sin cerrar el documento:** con una imagen abierta, el botón 🏠 (debajo del menú, a la izquierda; tooltip «Volver al inicio») muestra la pantalla de inicio y, estando en ella, aparece el botón ← («Volver al documento») que devuelve al editor. Solo se alterna la vista (`app/navigation.py`, `ViewNavigation`, independiente del documento): el documento (`_snapshot`/`DocumentState`), el visor, su zoom y los cambios sin guardar quedan intactos; no se recarga, no se guarda y no se pregunta nada. Sin documento ninguno de los dos botones se muestra, y no se ofrecen mientras algo está en curso. Elegir una herramienta desde Inicio vuelve antes al editor.
- **Abrir otra imagen estando en Inicio:** todas las vías (menú Archivos, Ctrl+O, «Abrir imagen…», recientes) pasan por `FileController.open_path`, que protege el documento una sola vez por intento: sin cambios pendientes abre directamente; con cambios pregunta «¿Deseas guardar los cambios antes de continuar?» (Sí = guardar, No = descartar, Cancelar = conservar el documento y seguir en Inicio); si se cancela el guardado o falla, no se abre la nueva. Si eliges el archivo que ya está abierto (su origen o su último destino) no se reabre ni se pregunta: se vuelve al editor. Los cambios pendientes los detecta `DocumentState.has_unsaved_changes` (operaciones aplicadas frente a las del último guardado).
- **Cerrar documento:** Lumine aún no tiene esa operación; no hace falta para volver al inicio.

## Miniaturas y caché (servicio)

`app/services/thumbnails.py` (`ThumbnailService`) genera miniaturas proporcionales (caja máxima 256×256, sin ampliar ni deformar, con la orientación EXIF aplicada y solo el primer fotograma/página de GIF, WebP animado y TIFF multipágina) y las guarda en `<carpeta de datos>/thumbnails` (`%APPDATA%\LumineCreative\thumbnails` en Windows; respeta `LUMINE_DATA_DIR`). Recibe una ruta y devuelve un `Thumbnail` (ruta del archivo de caché, tamaño, si tiene alfa, si salió de la caché) o `None`; nunca lanza ni toca el original. Es independiente de `RecentFiles` y de Tkinter; la pantalla de inicio (`StartController`) coordina ambos pasándoles rutas.

- **Nombre en caché:** `{hash de la ruta}_{tamaño}_{mtime_ns}_{caja}_q{calidad}_v{versión}.{png|jpg}`. Si el original cambia de tamaño o de fecha, la miniatura vieja deja de servir y se regenera (y se borra la anterior).
- **Formato:** PNG si hay transparencia real; JPEG (calidad 85) si no. Nunca se aplana una imagen transparente.
- **Escritura:** archivo temporal + `os.replace`; una miniatura ilegible se descarta y se regenera.
- **Límite:** 50 MiB por defecto; al superarlo se borran las menos usadas primero (leer una miniatura la «toca»). Solo se borran miniaturas con el patrón propio; `remove`, `retain` y `clear` completan la limpieza.
- **Ajustes** (`config/settings.py`): `thumbnail_max_size`, `thumbnail_jpeg_quality`, `thumbnail_cache_max_bytes`, `Settings.thumbnails_dir`. Fábrica: `app.application.build_thumbnail_service`.

## Archivos recientes (servicio)

`app/services/recent_files.py` guarda, entre sesiones, las rutas de los archivos que Lumine abrió **correctamente** (más reciente primero, sin duplicados, máximo 20; solo ruta absoluta y fecha, nunca copias de las imágenes). `FileController` lo registra al terminar una apertura con éxito y no al fallar, cancelar, guardar ni aplicar herramientas. Los archivos que ya no existen no se presentan como disponibles. Aún no hay pantalla que muestre la lista.

El JSON (`recent_files.json`) vive en la carpeta de datos del usuario, fuera del proyecto y de las imágenes: `%APPDATA%\LumineCreative` en Windows, `~/Library/Application Support/LumineCreative` en macOS y `$XDG_DATA_HOME/LumineCreative` (o `~/.local/share/LumineCreative`) en Linux. La variable de entorno `LUMINE_DATA_DIR` fuerza otra carpeta. Si el archivo se corrompe se aparta como `recent_files.json.corrupt` y el historial empieza de cero; la escritura es atómica. Las pruebas redirigen esa carpeta a una temporal (`tests/conftest.py`).

## Mensajes de estado

Un único canal (`show_status` → panel de estado de Lumine). El panel principal muestra solo **advertencias y errores**; los mensajes informativos y de éxito se omiten (Remove aplica el mismo criterio en su ventana). Los controladores siguen emitiendo todos los niveles y los detalles técnicos van al log (`logs/herramienta_diseno.log`).

## Conservación de tamaño, resolución y metadatos

Contrato global, aplicado por `ImagePipeline` a **todas** las herramientas:

- La fuente de verdad es `image.info` (`dpi`, `icc_profile`); el tamaño físico se deriva (píxeles / PPI × 2,54).
- Una operación que cambie los píxeles o la resolución debe declararlo (`ImageOperation.changes_geometry` / `changes_resolution`; hoy solo *Tamaño y resolución*). Un cambio de tamaño no declarado se rechaza con un error.
- Si una operación pierde DPI o perfil ICC sin declararlo, el pipeline los restaura (nunca inventa valores) y lo anota en el log.
- Guardar y reabrir conserva el DPI (en PNG con una deriva mínima por almacenarse en píxeles/metro: 300 → 299,9994).

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Ejecútalos **desde la raíz del proyecto** (la carpeta que contiene `main.py`, `app/` y `tests/`). Si en ella hay carpetas de respaldo con su propio `tests/`, pytest puede confundir módulos (`ImportPathMismatchError`); mantenlas fuera de la raíz o ignóralas con `--ignore=<carpeta>`.

- Las pruebas de lógica (cargador, servicios, controladores, herramientas, visor geométrico, política de mensajes, conservación de metadatos, integridad de importaciones) no necesitan pantalla ni `rembg`.
- Las pruebas de ventana (menú, atajos, título, cierre, visor, diálogos, Remove) necesitan CustomTkinter y un display: **sin display se omiten**. En un servidor sin pantalla: `xvfb-run -a python -m pytest`. Algunas pruebas de ventana solo corren en Windows (comportamiento de la barra de título de Remove).
- `tests/test_rmbg_real_model.py` usa el modelo real de rembg y se omite si no está disponible.
- No se fija aquí un número de pruebas de referencia: cambia con cada versión; el resultado vigente es el de tu ejecución.
- La prueba que captura la pantalla real exige una pantalla virtual de al menos 1050×750 y 24 bits (el valor por defecto de `xvfb-run` ya lo cumple).
- Las pruebas de ventana que lanzan herramientas usan el fixture `tk_gc_on_main_thread` (`tests/conftest.py`): las pruebas mueven la ventana con `update()` y no con `mainloop()`, y una llamada a Tk desde un hilo de trabajo espera 1 s y falla en ese modo. En la aplicación real (`mainloop()`) la misma llamada es inmediata.
- Los diálogos nativos de archivo y de confirmación se sustituyen por funciones falsas; esa parte exige la prueba manual descrita más abajo.

## Usar el motor sin GUI

```python
from pathlib import Path
from app.application import build_processing_service

service = build_processing_service()
service.open_image(Path("foto.jpg"))
service.run_pipeline([
    ("remove_background", {}),
    ("comic_effect", {}),
    ("size_resolution", {"width_cm": 10, "height_cm": 15, "dpi": 300,
                         "resample": True, "method": "LANCZOS"}),
    ("sharpen", {}),
])
print(service.save_result())  # escribe un PNG "_editada" en Descargas (ruta heredada, sin documento)
```

Para guardar con las reglas de la aplicación (formato por extensión, aplanado de JPG, escritura atómica) usa `ImageLoader.save(image, ruta)` o `FileService.write`.

## Estructura

```
LumineCreative/
├── main.py                     # arranca la app (nada más)
├── requirements.txt / requirements-dev.txt
├── app/
│   ├── application.py          # raíz de composición: crea y conecta piezas, registra herramientas
│   ├── interaction.py          # estado de la app y política de qué se permite (Scope MAIN / TOOL)
│   ├── controllers/
│   │   ├── design_controller.py   # herramientas, compuerta de tareas (run_task), mensajes de estado
│   │   ├── file_controller.py     # Abrir / Guardar / Guardar como / Salir, cambios pendientes
│   │   └── start_controller.py    # pantalla de inicio: recientes + miniaturas en segundo plano (sin Tk)
│   └── services/
│       ├── processing_service.py  # casos de uso: abrir, aplicar, pipeline
│       ├── file_service.py        # abrir y escribir archivos, sugerir destino y formato
│       ├── document_state.py      # ficha del documento: origen, destino, cambios pendientes
│       ├── recent_files.py        # historial de archivos abiertos (JSON en la carpeta de datos del usuario)
│       ├── thumbnails.py          # miniaturas y caché en disco (carpeta de datos del usuario)
│       ├── tool_registry.py       # nombre -> fábrica de herramienta
│       └── task_runner.py         # ÚNICO lugar con threads
├── core/                       # motor genérico (sin GUI ni archivos)
│   ├── design_engine.py        # imagen de trabajo, vista previa / confirmar con versión
│   ├── image_pipeline.py       # ejecuta operaciones y hace cumplir la conservación de metadatos
│   ├── image_metadata.py       # DPI / ICC / tamaño físico
│   └── operation.py, progress.py, units.py, exceptions.py, models/
├── tools/
│   ├── image_loader.py         # cargar (EXIF), guardar por formato real, aplanado, escritura atómica
│   ├── background_remover.py   # algoritmo de quitar fondo (rembg, modelo u2net)
│   ├── comic_effect.py         # Semitono
│   ├── image_sharpener.py      # Nitidez
│   ├── remove/                 # espacio de trabajo de Remove: controller (sin Tk), workspace (vista integrada), progress_curves
│   └── size_resolution/        # core, controller y dialog propios (ver su README)
├── gui/
│   ├── main_window.py          # ventana: paneles, menú, atajos, título, cierre, apertura de Remove
│   ├── viewport.py, viewport_interaction.py, viewport_renderer.py   # visor (modelo, interacción, píxeles)
│   ├── panels/                 # image_panel (visor), start_view (inicio), status_panel, tools_panel (historial; oculto)
│   └── components/             # buttons, dialogs (archivo y confirmación), menu_bar, nav_bar (🏠/←), tooltip
├── config/                     # settings.py, logging_config.py
├── scripts/                    # benchmarks manuales (benchmark_rmbg.py, benchmark_viewport_render.py)
├── tests/
└── docs/                       # auditoría y arquitectura, investigación, planes, mediciones
```

`docs/` incluye `auditoria_lumine/` (informes, plan y registro de cambios; `architecture/` guarda la visión y el diseño arquitectónico), `investigacion_remove/` e `investigacion_visor_zoom/` (material de investigación), `plan_remove/` (planes; la parte del "visor único" está **superada** por la dirección actual: Lumine y Remove tienen cada uno su visor) y mediciones de rendimiento.

## Arquitectura

```
GUI ─► DesignController ─► ProcessingService ─► DesignEngine ─► ImagePipeline ─► Tools
GUI ─► FileController ───► FileService ───────► ProcessingService / ImageLoader
GUI ─► RemoveController (Remove) ─► DesignController.run_task ─► el mismo motor
            └──── una sola compuerta de tareas: DesignController.run_task ────┘
```

- **Una sola compuerta de tareas.** `DesignController.run_task` es la única exclusión de "ocupado" y el único runner: herramientas, abrir, guardar y Remove pasan por ahí y nunca se solapan. `FileController` no tiene hilo ni bandera propios.
- **Vista previa y confirmar.** El motor produce vistas previas con un número de versión; una vista previa desfasada se rechaza (`StalePreviewError`) y confirmar es atómico.
- **Documento vs imagen.** `DocumentState` solo guarda metadatos del archivo; la imagen de trabajo vive solo en el motor.
- **Diálogos.** `FileController` decide cuándo preguntar; la ventana solo muestra el diálogo (`FileView`). El hilo de trabajo nunca toca la GUI.
- **Remove sin Tk en su lógica.** `RemoveController` (estados READY / PROCESSING / COMPLETED / ERROR / CLOSED) no conoce Tk; `RemoveWorkspace` es su vista y vive DENTRO de la ventana principal (`MainWindow → RemoveWorkspace → RemoveController`), no es una ventana aparte.
- **Callbacks nativos.** Ningún callback nativo (ctypes/WNDPROC) debe llamar a Tk/Tcl; por eso Remove ya no toca ninguna ventana del sistema: minimizar, maximizar y restaurar los hace la ventana principal.
- **Sondeo resistente.** La ventana procesa los resultados de los hilos cada 50 ms y sigue haciéndolo aunque un callback lance una excepción.
- **Errores.** Las herramientas lanzan excepciones de `core/exceptions.py`; el controlador muestra un mensaje amigable y registra el detalle en `logs/herramienta_diseno.log`.

### Decisión: menú nativo

Se usa `tkinter.Menu` nativo. CustomTkinter 5.2.2 no trae widget de menú; la alternativa de terceros `CTkMenuBar` añadiría una dependencia, y una barra propia de botones perdería la navegación con teclado y el comportamiento estándar. Los colores del tema se aplican al menú; en Windows la barra superior es nativa y su aspecto lo decide el sistema (no verificado allí). Los atajos se enlazan con `bind` en la ventana principal (no `bind_all`), así que no se disparan desde un diálogo abierto.

## Cómo agregar una nueva herramienta

Ejemplo: **contraste**.

1. Crear `tools/image_contrast.py` con una `ImageOperation`:
   ```python
   from PIL import Image, ImageEnhance
   from core.operation import ImageOperation

   class ImageContrast(ImageOperation):
       name = "contrast"

       def __init__(self, factor: float = 1.2) -> None:
           self.factor = factor

       @property
       def label(self) -> str:
           return f"Contraste x{self.factor:g}"

       def apply(self, image: Image.Image) -> Image.Image:
           return ImageEnhance.Contrast(image).enhance(self.factor)
   ```
2. Registrarla en `build_tool_registry` (`app/application.py`): `registry.register("contrast", lambda factor=1.2: ImageContrast(factor))`.
3. Añadir su mensaje en `_TOOL_MESSAGES` y un método (`def contrast(self): self.run_tool("contrast")`) en `DesignController`.
4. Añadir su entrada en `MainWindow._build_menu` (el menú Herramientas es el único acceso; ya no hay un botón por herramienta).
5. Añadir un test en `tests/`.

El motor, el pipeline y las demás herramientas no cambian.

## Cómo agregar un proceso al pipeline

Un "proceso" es cualquier `ImageOperation`:

```python
from core.image_pipeline import ImagePipeline

pipeline = ImagePipeline([BackgroundRemover(), ImageSharpener()])
pipeline.add(ComicEffect())                 # agregar después
engine.run_pipeline(pipeline)               # o service.run_pipeline([...nombres...])
```

## Prueba manual (PNG/JPG)

Los diálogos nativos no se automatizan; esta secuencia cubre lo que las pruebas no pueden:

1. `python main.py`. Debe verse la barra **Archivos / Herramientas**, el encabezado con el nombre y el autor, la imagen (con todo el espacio posible) y la barra de estado; no debe verse el panel "Pipeline / procesos aplicados".
2. **Archivos ▸ Abrir… (`Ctrl+O`)** y elige un PNG o JPG (o cualquiera de los demás formatos). El título muestra `nombre — Lumine Creative`, sin `*`.
3. Aplica **Herramientas ▸ Dar nitidez**. El título pasa a `nombre * — …` y la imagen conserva su encuadre.
4. **Archivos ▸ Guardar (`Ctrl+S`)**: como es la primera vez se abre **Guardar como**, con el nombre sugerido `<original>_editada.<ext>`. Elige una ruta distinta del original y confirma. El título pierde el `*` y el original no cambia.
5. Aplica otra herramienta desde el menú **Herramientas** y pulsa `Ctrl+S`: guarda en el mismo archivo **sin preguntar**.
6. **Guardar como… (`Ctrl+Mayús+S`)**: elige otro nombre. Verifica que el título adopta el nuevo nombre. Repite cancelando el diálogo: no debe cambiar nada.
7. **Transparencia:** abre un PNG con zonas transparentes (o aplica *Quitar fondo*), elige **Guardar como** con extensión `.jpg`. Debe preguntar si aplanar sobre blanco. *Cancelar*: no escribe nada. *Aceptar*: el JPG tiene fondo blanco y la imagen en pantalla sigue transparente (guárdala como PNG para comprobarlo).
8. **Cambios pendientes:** con la imagen modificada y sin guardar, abre otro archivo y comprueba **Guardar / Descartar / Cancelar**; repite cerrando la ventana con la X.
9. Si falla el guardado (p. ej. carpeta de solo lectura), debe mostrarse un error y el documento seguir marcado con `*`.

## Implementado y en desarrollo

**Implementado:** abrir JPG/JPEG/JPE/JFIF/PNG/WebP/BMP/TIF/TIFF/GIF y guardar PNG o JPG (guardado atómico, aplanado de JPG, cambios pendientes); visor con zoom, paneo y ajuste; pantalla de inicio con archivos recientes y miniaturas (servicios de recientes y de miniaturas con caché); Quitar fondo (Remove) como espacio de trabajo integrado; Semitono; Tamaño y resolución; Dar nitidez; política de mensajes de estado; contrato de conservación de tamaño/resolución/metadatos.

**En desarrollo / pendiente:**

- **Pantalla de inicio:** falta una operación de «Cerrar documento» (descartar el documento y dejar solo Inicio) y ordenar, buscar o quitar recientes desde la interfaz.
- **PDF** (abrir y generar), arrastrar y soltar, exportaciones especializadas y formatos de guardado adicionales: no implementados.
- **Deshacer/Rehacer:** no existe; los cambios pendientes se detectan comparando operaciones, no con un historial.
- Panel "Pipeline / procesos aplicados": oculto; sigue alimentándose.
- `DesignController.open_image` y `save` son código heredado que la interfaz ya no usa (hay pruebas que dependen de ellos); pendiente retirarlos al migrarlas.
- Un documento con varios objetos y una arquitectura de herramientas alojadas (ToolHost) son direcciones de futuro descritas en `docs/auditoria_lumine/architecture/`; **no** están implementadas.
- Validación en Windows de los cambios recientes (mensajes de estado y conservación de metadatos con el modelo real de rembg), a cargo del autor.
