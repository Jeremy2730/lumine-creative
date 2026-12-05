# LumineCreative — Etapa 1: contratos y núcleo del documento

Base: LumineCreative **v24** (ZIP entregado por ti; commit de referencia `e7676b5`, no verificable desde aquí porque el ZIP no incluye repositorio). Informe de referencia: `arquitectura_unificada_v24.md`.

**Resultado:** paquete nuevo `core/document/` con los cuatro contratos pedidos, **sin conectar** a la aplicación y **sin modificar ningún archivo existente**. Etiquetas: **[IMPLEMENTADO]** existe y está probado · **[DOCUMENTADO]** decisión escrita, sin código · **[PENDIENTE]** etapa posterior.

---

## 1. Verificación previa y convenciones reales

- **Base.** El árbol que usé es el ZIP que subiste como v24 (146 archivos de código, docs y pruebas, sin `__pycache__` ni `logs`). Respecto a mi copia de trabajo v24 solo difiere en finales de línea CRLF de 4 archivos y en tu `.gitignore` (`/lumine creative/`). Trabajé sobre **tu** copia para no alterar un solo byte.
- **Suite base (entorno de desarrollo, sin Tk):** 1162 passed, 10 skipped, 5 errores de colección (los 5 módulos que importan `customtkinter`). Tu base en Windows: 1415 passed, 5 skipped.
- **Convenciones detectadas y seguidas:**
  - Cabecera de módulo «Responsabilidad / No conoce / Notas» y `from __future__ import annotations`.
  - Dataclasses `frozen=True` para valores; cambios por `dataclasses.replace` (como `Layer`).
  - Errores de dominio como subclase de `ValueError` sin dependencias (como `LayerError` en `core/layers.py`), no `DesignToolError`.
  - Eventos como `Enum(str)` + dataclass congelada; `subscribe()` devuelve la función de baja; un suscriptor que falla se registra y no rompe a los demás (como `LayerStack`).
  - Pruebas en `tests/test_*.py`, sin Tk cuando no hace falta; `test_import_integrity.py` revisa importaciones y el nuevo paquete la cumple.
- **Compatibilidad:** sintaxis válida para Python 3.10–3.13 (el proyecto declara ese rango); probado en 3.13.

## 2. Diseño implementado

```text
core/document/
  __init__.py   API pública + decisiones de futuro documentadas
  errors.py     DocumentError(ValueError)
  metadata.py   DocumentMetadata
  events.py     DocumentEventKind, DocumentEvent
  document.py   Document
  editor.py     DocumentEditor
```

Solo usa la biblioteca estándar. No importa `PIL`, `numpy`, `core.exceptions`, ni ningún otro módulo del proyecto.

### 2.1 `DocumentMetadata` [IMPLEMENTADO] — `metadata.py`
Dataclass inmutable con los datos del **documento** (no de la interfaz): `canvas_width`, `canvas_height`, `dpi` (`None` = desconocida), `icc_profile` (`bytes | None`) y `name`.
- Validación al construir (un `DocumentMetadata` existente siempre es válido): lienzo entero en `[1, 100 000]` (rechaza `bool`, float, texto); `dpi` finito en `(0, 100 000]` (se normaliza a `float`); `icc_profile` solo `bytes` no vacío ≤ 16 MiB (rechaza `bytearray`, que es mutable); `name` texto ≤ 255 caracteres imprimibles. Los límites son guardas de cordura, no límites de producto.
- Sin zoom, desplazamiento, selección, paneles ni herramienta activa (una prueba comprueba el conjunto exacto de campos): eso es del futuro `ViewState`.
- El lienzo es un metadato pero **no se edita** todavía (ver §6, decisión 1).
- `__repr__` no vuelca el perfil ICC.

### 2.2 `DocumentEvent` / `DocumentEventKind` [IMPLEMENTADO] — `events.py`
Contrato tipado de un cambio **ya aplicado**: `kind`, `document_id`, `revision` (la resultante), `previous_revision`, `label` y `changed` (campos que cambiaron). Hoy existe un solo tipo, `METADATA`; las etapas siguientes añaden tipos y, si hace falta, campos **opcionales** (p. ej. el id de capa) sin romper a los suscriptores. La entrega es `Document.subscribe` (mínima, la misma convención que `LayerStack.subscribe`): no hay bus ni infraestructura adicional.

### 2.3 `Document` [IMPLEMENTADO] — `document.py`
Entidad central: `id` estable (`uuid4().hex`, o uno explícito validado — útil para la futura carga), `metadata`, `revision` (0 al crearlo, +1 por cambio real) y `subscribe`. Todo es de solo lectura: propiedades sin *setter*, `__slots__` (no admite atributos nuevos) y **ningún método público que modifique**. Los únicos métodos de escritura son internos del paquete (`_attach_editor`, `_commit`) y los usa solo `DocumentEditor`.
- **Un editor por documento:** un segundo `DocumentEditor` lanza error; `_commit` rechaza a un editor que no sea el asociado.
- **Avisos después de aplicar** el cambio; un suscriptor que falla se registra y no interrumpe a otros ni deshace el cambio; un suscriptor **no puede editar** el documento mientras se le avisa (así los eventos llegan en orden), y el bloqueo se libera aunque el suscriptor falle.
- No es thread-safe (igual que `DesignEngine`).
- Revisiones por capa: **[PENDIENTE]** (etapa 2); el contrato no las impide.

### 2.4 `DocumentEditor` [IMPLEMENTADO] — `editor.py`
Única puerta de mutación. API actual: `update_metadata(*, label=..., **changes)` sobre `name`, `dpi`, `icc_profile` (`None` borra dpi/ICC).
1. Valida la etiqueta y que los campos sean editables.
2. Construye el estado nuevo con `dataclasses.replace` (revalida todo).
3. **Solo si todo es válido** llama a `Document._commit`, que aplica el estado, sube la revisión en 1 y emite el evento.
- Edición inválida → `DocumentError` y el documento queda **idéntico** (mismo objeto de metadatos, misma revisión, sin evento). Una parte válida no salva a una inválida.
- Edición sin cambios reales → devuelve `None`, no sube la revisión, no emite.
- `label` queda registrada en el evento para el futuro historial; **agrupar** ediciones relacionadas **no está implementado**.

## 3. Diagrama de dependencias (actualizado)

```mermaid
flowchart LR
  subgraph NEW["NUEVO · Etapa 1 (no conectado)"]
    INIT["core/document/__init__"]
    DOC["document.py: Document"]
    ED["editor.py: DocumentEditor"]
    META["metadata.py: DocumentMetadata"]
    EV["events.py: DocumentEvent"]
    ERR["errors.py: DocumentError"]
    INIT --> DOC
    INIT --> ED
    INIT --> META
    INIT --> EV
    INIT --> ERR
    ED --> DOC
    ED --> META
    ED --> EV
    ED --> ERR
    DOC --> META
    DOC --> EV
    DOC --> ERR
    META --> ERR
  end
  STD["biblioteca estándar"]
  NEW --> STD
  subgraph EXIST["EXISTE (v24, sin cambios)"]
    ENG["DesignEngine / ProcessingState"]
    APP["app/ y gui/"]
    TOOLS["tools/ (Semitono, Nitidez)"]
    RM["tools/remove"]
    RL["core/layers, layer_compositor, layer_thumbnails"]
  end
  NEW -. PROHIBIDO .-x ENG
  NEW -. PROHIBIDO .-x APP
  NEW -. PROHIBIDO .-x TOOLS
  NEW -. PROHIBIDO .-x RM
  NEW -. PROHIBIDO .-x RL
  APP -. NO conectado .-x NEW
  RM -. PROHIBIDO .-x NEW
```

Sin ciclos: `errors` ← `metadata` ← `events`/`document` ← `editor` ← `__init__` (comprobado por prueba).

## 4. Decisiones de futuro documentadas, no implementadas [DOCUMENTADO]

Escritas en el docstring de `core/document/__init__.py`:

- **Historial:** instantáneas superficiales del modelo, con presupuesto de memoria en bytes y agrupación de ediciones; se apoya en que toda mutación pasa por `DocumentEditor`. Sin undo/redo.
- **`.lumine`:** ZIP con `manifest.json` versionado y recursos incrustados por defecto; los metadatos actuales ya son serializables (números, texto, bytes). Sin guardado, carga ni migraciones.
- **Renderizado:** independiente del modelo, con caché, vistas previas y regiones. Sin `DocumentRenderer`, `RenderCache` ni proxies.
- **Capas:** sistema propio de Lumine, dentro de este paquete, llamado `DocumentLayer`, sin reutilizar el modelo de Remove. No existe aún.
- **Estado de vista:** futuro `ViewState`, fuera del documento y del historial.

## 5. Pruebas

Nuevas (90, solo comportamiento, ninguna altera pruebas existentes):

**`tests/test_document_core.py` (83):** metadatos válidos y valores por omisión; rechazo de lienzo (0, negativo, > máximo, float, texto, `None`, `bool`), dpi (0, negativo, ±inf, NaN, texto, `bool`, lista), ICC (vacío, texto, `bytearray`, tamaño excesivo) y nombre (tipo, longitud, saltos de línea, tabulaciones); límites inclusivos; inmutabilidad y revalidación con `replace`; `repr` sin volcar el ICC; ausencia de campos de interfaz; identidad estable e identidades distintas; id explícito válido/inválido; revisión inicial 0; documento de solo lectura (propiedades, `__slots__`, nada público que mute); +1 de revisión por edición real; campos no editados se conservan; borrar dpi/ICC; edición sin cambios (no sube ni emite); **ediciones inválidas no corrompen el estado** (mismo objeto de metadatos, revisión 0, sin eventos, el editor sigue funcionando); campos no editables (lienzo, `id`, `revision`, `zoom`); etiqueta inválida; un solo editor por documento; editor ajeno rechazado; independencia entre documentos; contenido exacto del evento (`kind`, `document_id`, `revision`, `previous_revision`, `label`, `changed`); `changed` solo con cambios reales; evento inmutable; orden y revisiones consecutivas; el suscriptor ve el estado nuevo; baja idempotente; suscriptor que falla (se registra, no rompe a otros ni al cambio); reentrada rechazada y bloqueo liberado, incluso si el suscriptor falla.

**`tests/test_document_architecture.py` (7):** análisis estático con `ast` y un intérprete limpio:
- no importa módulos prohibidos (`app`, `gui`, `tools`, `config`, `tkinter`, `customtkinter`, `PIL`, `numpy`, `core.layers`, `core.layer_compositor`, `core.layer_thumbnails`, `core.design_engine`, `core.image_pipeline`, `core.operation`, `core.models`, `core.exceptions`, ...);
- solo usa biblioteca estándar y el propio paquete;
- sin dependencias circulares;
- ningún archivo de producción fuera del paquete lo importa (no está conectado);
- importarlo **no carga** `tkinter`, `customtkinter`, `gui`, `app`, `tools`, `core.layers`, `core.layer_compositor` ni `core.layer_thumbnails`;
- no define conceptos de etapas posteriores (`DocumentLayer`, `DocumentRenderer`, `RenderCache`, `History`, `EffectSpec`, `EffectInstance`, `ViewState`).

**Las pruebas no son decorativas:** comprobé que fallan si se introduce a propósito (copia temporal, descartada) (a) `import core.layers` en `document.py` (3 fallos), (b) un ciclo `document` ↔ `editor` (2 fallos), (c) que el editor suba la revisión antes de validar (14 fallos) y (d) un `import core.document` en `app/services/tool_registry.py` (1 fallo).

### Resultados (entorno de desarrollo: Python 3.13, Linux, **sin Tk/customtkinter**)

| Ejecución | Resultado |
|---|---|
| Pruebas nuevas (`tests/test_document_core.py tests/test_document_architecture.py`) | **90 passed** |
| Suite completa v24 **antes** (`python -m pytest tests -q --import-mode=importlib --continue-on-collection-errors`) | 1162 passed, 10 skipped, 5 errors |
| Suite completa **con la Etapa 1** (mismo comando) | **1252 passed, 10 skipped, 5 errors** |

Diferencia: **+90 passed** (exactamente las nuevas), mismos 10 skipped y **los mismos 5 errores** de colección (los módulos que importan `customtkinter`, ausente en este entorno: `test_file_menu_gui`, `test_image_panel_interaction`, `test_image_panel_viewport`, `test_remove_dialog`, `test_remove_panel_zoom`). Son **ambientales y preexistentes**; ninguno pertenece a esta etapa.

**No ejecuté** el comando oficial completo con Tk (no existe en este entorno). **Resultado esperado en Windows: 1505 passed, 5 skipped** (1415 + 90); es una **expectativa, no un resultado verificado**. Las pruebas nuevas no usan Tk.

## 6. Archivos

**Nuevos (9):**
```text
core/document/__init__.py
core/document/errors.py
core/document/metadata.py
core/document/events.py
core/document/document.py
core/document/editor.py
tests/test_document_core.py
tests/test_document_architecture.py
docs/documento/etapa_1_contratos_documento.md   (este informe)
```

**Modificados: ninguno.** Verificado comparando el SHA-256 de cada archivo del árbol v24 antes y después: todos los archivos existentes son idénticos byte a byte; la única diferencia es la lista de archivos nuevos de arriba. No se tocó `tools/remove/`, `core/layers.py`, `core/layer_compositor.py`, `core/layer_thumbnails.py`, `gui/`, `DocumentState`, `ProcessingState`, `DesignEngine`, `DesignController`, `FileController`, `ToolRegistry`, Semitono ni Nitidez. El ZIP excluye `__pycache__`, `logs`, entornos virtuales y carpetas de respaldo.

## 7. Riesgos, decisiones pendientes y recomendaciones para la Etapa 2

### Riesgos y limitaciones
1. **Importar `core.document` ejecuta `core/__init__.py`**, que importa `DesignEngine` y, con él, Pillow. El paquete **no depende** de ellos en su código (comprobado), pero Python carga el `__init__` del paquete padre. No se corrige sin modificar `core/__init__.py` (protegido). Medido: tras importar `core.document` no se cargan `tkinter`, `gui`, `app`, `tools`, `core.layers` ni el compositor/miniaturas de Remove.
2. **«Puerta única» por convención.** Python no puede impedir `object.__setattr__` ni leer `_commit`. Se refuerza con `__slots__`, propiedades, el editor único y pruebas, pero no es una barrera absoluta. Es el mismo nivel de garantía que el contrato de propiedad de imágenes de `core/layers.py`.
3. **Contrato de revisión.** La revisión del documento empieza en 0; `ProcessingState.revision` empieza en 0 y sube a 1 al cargar. Son contadores **independientes** hoy; al integrarse (etapa 3b) habrá que decidir si se alinean.
4. **`update_metadata` es una API de estado**, no de operaciones: la forma de las futuras ediciones (capas, efectos) se ampliará con el mismo patrón, pero la agrupación/`coalesce` para historial **no está diseñada**.

### Decisiones pendientes (para ti)
1. **Edición del lienzo:** hoy no se permite cambiarlo con `DocumentEditor`. Decidir en la etapa 2 cuándo y cómo (qué pasa con las capas al cambiar el lienzo).
2. **`DocumentError(ValueError)` frente a `DesignToolError`:** elegí `ValueError` para no depender de `core/exceptions.py` (convención de `LayerError`). Al integrar, la aplicación deberá traducirlo a un mensaje de usuario.
3. **Revisión inicial 0** (¿o 1 como `ProcessingState` tras abrir?).
4. **Límites de cordura** (lienzo 100 000 px, dpi 100 000, ICC 16 MiB, nombre 255): ¿se ajustan?
5. **Alcance del evento:** hoy solo `METADATA`; los tipos de la etapa 2 (capa añadida, movida, etc.) se definirán con el modelo de capas.

### Recomendaciones para la Etapa 2 (modelo de capas de Lumine)
- Añadir `DocumentLayer` (raster, nombre, visible, opacidad, `version`) y una colección ordenada **dentro** de `Document`; las mutaciones nuevas entran por `DocumentEditor` con el mismo patrón (validar → construir estado → `_commit`).
- Mantener capas **inmutables** con imágenes compartidas por referencia, y **no importar** nada de `core/layers.py`; ampliar `tests/test_document_architecture.py` (ya vigila `DocumentLayer`: habrá que retirar ese nombre de la lista de «conceptos futuros» al aprobar la etapa).
- Definir antes la política de **lienzo vs tamaño de capa** y el **id de capa** (no reutilizable, como en `LayerStack`).
- Sigue sin conectarse al motor: eso es la etapa 3b.

**No avancé a la Etapa 2, no implementé capas, no conecté el documento al motor y no comencé la barra ni el panel contextual.**
