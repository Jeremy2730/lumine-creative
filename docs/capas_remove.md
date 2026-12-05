# Sistema de capas para Remove — etapas 1 a 4 (sin integrar)

Estado: etapas 1-4 (componentes aislados), **etapa 5a** (integración en `RemoveController`, sin Tk) y
**etapa 5b** (panel dentro de la vista de Remove; desde la migración a workspace integrado, `RemoveWorkspace`). La persistencia al salir/volver a entrar (etapa 6) no está implementada.

## Etapa 5b — el panel en la vista de Remove

- `RemoveWorkspace._build` (antes `RemoveDialog._build`, ventana ya retirada): `LayersPanel(self, controller.layers)` en la columna 1 (`grid(row=0, column=1,
  padx=(0, 16), pady=(16, 8), sticky="ns")`, 240 px fijos); el visor sigue en la columna 0 (con peso, `padx=(16, 8)`);
  el contenedor inferior pasa a `columnspan=2`. Un solo `ImagePanel` (`_viewer`); no hay segundo visor.
- El panel se conecta solo al `LayersController` y recibe de él bloqueo/desbloqueo (`RemoveController._set`).
  La vista no duplica lógica de estado ni de capas. Remove ya no es una ventana: vive en la celda central de
  `MainWindow` y el tamaño mínimo lo marca Lumine (820x640).
- Sin cambios en `controller.py`, `core/layers.py`, el compositor, `LayersController`, RMBG, maximizar/minimizar ni la X.

## Etapa 5a — qué hace `RemoveController` con las capas

- `open()`: pila con «Original» (comparte la imagen del documento; si no es RGBA se convierte a una
  imagen nueva, sin más copias; el documento no se modifica). Si no se puede crear, Remove no abre.
- `layers`: `LayersController` de la sesión (`None` antes de abrir y tras cerrar). Su `composite_sink` es
  `RemoveView.show_image(..., keep_view=True)`: la composición va al visor que Remove ya tiene.
- Resultado de RMBG: capa «Sin fondo» sobre «Original» (que se oculta), activa. El panel se bloquea
  mientras RMBG trabaja. Con la pila llena `run()` se rechaza con un aviso (RMBG no se llama).
- `can_ok` (v24): COMPLETED + resultado de RMBG + **alguna capa visible** (opacidad > 0). OK confirma la
  composición que se ve, no exclusivamente el resultado de RMBG: solo Original visible → el original; solo
  «Sin fondo» → el resultado; ambas → su composición; todas ocultas → OK deshabilitado. Criterio estructural; NO
  se usa la identidad del objeto compuesto. Límite: una capa visible totalmente transparente cuenta como visible.
- OK confirma la composición con el `commit_preview` existente (mismo `base_revision` y operación).
- `has_layer_changes`: la pila difiere de la inicial (`LayerStack.signature()`: crear, duplicar, eliminar,
  renombrar, visibilidad, orden; NO la capa activa). Independiente de `has_pending_changes` y de
  `DocumentState.has_unsaved_changes`. La X pregunta si hay resultado sin confirmar o cambios de capas;
  «Cancelar» es un descarte explícito y no pregunta.
- Al cerrar se libera la pila (sin persistencia).

## Alcance de esta primera versión

- La pila de capas vive **en memoria mientras el documento está abierto**. **No hay persistencia
  entre reinicios de Lumine**: nada se escribe en disco.
- Las capas **no se guardan en PNG/JPEG**. Al guardar, Lumine escribe la imagen aplanada (la que
  se confirma con OK en Remove).
- Sin deshacer, máscaras, modos de mezcla, selección múltiple ni importación de imágenes.
- «Crear capa» = capa vacía y transparente. También se puede duplicar la capa activa.
- Resultado de «Quitar fondo» (regla ya implementada en `LayersController.add_result_layer`): capa
  «Sin fondo» encima de «Original»; «Original» se conserva y se oculta; la nueva queda activa.

## Piezas

| Etapa | Archivo | Responsabilidad |
|---|---|---|
| 1 | `core/layers.py` | `Layer`, `LayerStack`, eventos, validación. Sin Tk. |
| 2 | `core/layer_compositor.py` | `compose(stack)`: pila → una imagen RGBA. |
| 2 | `core/layer_thumbnails.py` | Miniaturas sobre tablero, caché por `(id, version)`. |
| 3 | `app/controllers/layers_controller.py` | Acciones, filas, estado de botones, composición hacia un `composite_sink`. Sin Tk. |
| 4 | `gui/panels/layers_panel.py` | Panel lateral (240 px): lista, ojo, miniatura, nombre, ＋ ⧉ 🗑 ▲ ▼. |

## Contrato de propiedad de los píxeles

- `Layer` es inmutable (`frozen=True`): cada cambio crea una instancia nueva con `dataclasses.replace`.
  Un `Layer` guardado es una foto; el estado vigente se pide por id (`stack.get(id)`).
- Las imágenes de las capas **no se modifican nunca en el sitio** (ni quien las entrega, ni el
  compositor, ni el visor, ni las herramientas). PIL no permite imágenes de solo lectura: es un contrato.
- `add_layer`, `replace_pixels` y `from_image` toman la imagen **sin copiarla** (`copy=False`).
  - Correcto con `copy=False`: imagen nueva (resultado de una operación; `ImageOperation.apply` no
    muta su entrada) o imagen que el programa ya trata como inmutable (`snapshot.image`,
    `PreviewResult.image`): la capa «Original» comparte la imagen del documento sin duplicarla.
  - Hace falta `copy=True` si quien la entrega **sigue teniéndola y puede modificarla** después
    (búfer de trabajo, dibujo sobre ella, reutilización entre llamadas). Cuesta una copia (~4·W·H bytes).
  - Una imagen no RGBA se convierte (objeto nuevo): `copy` no añade otra copia.
  - `replace_pixels` rechaza el mismo objeto con `copy=False` (equivaldría a «la modifiqué en el sitio»).
- `LayerStack.copy()` es superficial: comparte las capas (inmutables) y sus imágenes.
- `check_integrity()` (huella completa de cada imagen) solo existe con `debug_integrity=True` o
  `LUMINE_DEBUG_LAYERS=1`; por omisión no hay ningún hash, ni al componer.

## Reglas de diseño

- El orden de `LayerStack.layers` es de abajo hacia arriba; el panel muestra la superior primero.
- Las cachés (miniaturas) se fían de `(id, version)`: solo `replace_pixels` cambia píxeles y sube `version`.
- Opacidad y posición están reservadas (sin interfaz): se cambian con `set_opacity` / `set_offset`.
- El panel no dibuja la imagen del documento: la composición sale por `composite_sink` y la
  integración la entregará al `ImagePanel` que Remove ya tiene (no hay segundo visor).
- Una acción del usuario = un repintado del panel y, si el aspecto cambió, una sola entrega de la
  imagen compuesta.
- `set_enabled(False)` bloquea todas las acciones (para usarlo mientras RMBG procesa).

## Pruebas

- Sin Tk: `tests/test_layers_model.py`, `test_layer_compositor.py`, `test_layer_thumbnails.py`,
  `test_layers_controller.py`.
- Con Tk (solo Windows / pantalla): `tests/test_layers_panel.py`.
