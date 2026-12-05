"""core/document/__init__.py

Responsabilidad:
    - Núcleo del futuro documento de LumineCreative: ``Document`` (entidad con identidad y revisión),
      ``DocumentMetadata`` (datos del documento), ``DocumentEditor`` (única puerta de mutación) y
      ``DocumentEvent`` (aviso tipado de cambios).

No conoce (y no debe conocer nunca):
    - La interfaz gráfica, el motor actual (``DesignEngine``, ``ProcessingState``), las
      herramientas, Remove (``tools/remove``) ni su sistema de capas (``core/layers.py``,
      ``core/layer_compositor.py``, ``core/layer_thumbnails.py``). Solo usa la biblioteca estándar.
      Lo comprueba ``tests/test_document_architecture.py``.

Estado (Etapa 1): el paquete NO está conectado a la aplicación. Nadie fuera de este paquete lo
importa; el comportamiento de Lumine no cambia.

Decisiones de futuro (DOCUMENTADAS, NO IMPLEMENTADAS):
    - Capas: el sistema de capas de Lumine será propio, dentro de este paquete, con el nombre
      ``DocumentLayer``. No reutiliza ni hereda el modelo de Remove. Cada capa tendrá su propia
      ``version`` (revisión por capa) además de la revisión global del documento.
    - Historial: instantáneas SUPERFICIALES del modelo (las imágenes inmutables se comparten por
      referencia, no se copian), con presupuesto de memoria en bytes y la posibilidad de agrupar
      ediciones relacionadas en un solo paso. Se apoyará en que toda mutación pasa por
      ``DocumentEditor``. Sin deshacer ni rehacer todavía.
    - Formato nativo ``.lumine``: contenedor ZIP con ``manifest.json`` versionado y recursos
      incrustados por defecto. Los metadatos de ``DocumentMetadata`` son serializables tal cual
      (números, texto y bytes). Sin guardado, carga ni migraciones todavía.
    - Renderizado: un renderizador independiente de este modelo leerá el documento (caché,
      previsualizaciones, regiones). Este paquete no contiene ningún código de renderizado.
    - Estado de vista (zoom, desplazamiento, selección, herramienta activa): vivirá en un futuro
      ``ViewState`` fuera del documento y de su historial.
"""
from core.document.document import Document
from core.document.editor import DocumentEditor
from core.document.errors import DocumentError
from core.document.events import DocumentEvent, DocumentEventKind
from core.document.metadata import DocumentMetadata

__all__ = [
    "Document",
    "DocumentEditor",
    "DocumentError",
    "DocumentEvent",
    "DocumentEventKind",
    "DocumentMetadata",
]
