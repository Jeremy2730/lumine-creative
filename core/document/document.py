"""core/document/document.py

Responsabilidad:
    - ``Document``: la entidad central del futuro documento de Lumine. Tiene identidad estable
      (``id``), metadatos (``DocumentMetadata``) y una revisión global (``revision``) que sube con
      cada cambio. Su estado es siempre válido y se lee solo a través de propiedades.
    - Avisar de los cambios (``subscribe``) con ``DocumentEvent``.

No conoce:
    - Tkinter, el visor, el motor (``DesignEngine``/``ProcessingState``), las herramientas, Remove
      ni ``core/layers.py``. No contiene imágenes, capas, efectos ni renderizado.

Notas:
    - PUERTA ÚNICA DE MUTACIÓN: el documento no tiene ningún método ni propiedad pública que lo
      modifique. Solo ``DocumentEditor`` (``editor.py``) lo cambia, mediante los métodos
      ``_attach_editor`` y ``_commit``, que son internos del paquete. Hay como máximo UN editor por
      documento. Python no impide acceder a un atributo privado; la regla se hace cumplir por
      convención, por ``__slots__`` (no se pueden añadir atributos), por propiedades de solo
      lectura y por las pruebas de ``tests/test_document_core.py``.
    - Revisión: empieza en 0 («tal como se creó») y sube en 1 por cada cambio real. Es la revisión
      GLOBAL del documento. Las revisiones por capa (``version`` de cada capa) se añadirán en la
      etapa 2 y no sustituyen a esta.
    - No es thread-safe, igual que ``DesignEngine``: solo el hilo principal lo modifica.
    - Los suscriptores se avisan DESPUÉS de aplicar el cambio. Si uno falla se registra y no
      interrumpe a los demás ni deshace el cambio (misma política que ``LayerStack``). Un suscriptor
      no puede editar el documento mientras se le avisa (se rechaza): así los eventos llegan siempre
      en orden.

Contenido futuro (no implementado):
    - Capas (``DocumentLayer``) y otros tipos de contenido se añadirán como una colección DENTRO del
      documento y formarán parte del mismo estado coherente y de la misma revisión global.
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Callable

from core.document.errors import DocumentError
from core.document.events import DocumentEvent, DocumentEventKind
from core.document.metadata import DocumentMetadata

logger = logging.getLogger(__name__)

__all__ = ["Document"]

INITIAL_REVISION = 0


class Document:
    __slots__ = ("_id", "_metadata", "_revision", "_editor", "_listeners", "_notifying")

    def __init__(self, metadata: DocumentMetadata, *, document_id: str | None = None) -> None:
        if not isinstance(metadata, DocumentMetadata):
            raise DocumentError("metadata debe ser un DocumentMetadata.")
        if document_id is None:
            document_id = uuid.uuid4().hex
        elif not isinstance(document_id, str) or not document_id or document_id != document_id.strip():
            raise DocumentError("document_id debe ser un texto no vacío y sin espacios en los extremos.")
        self._id = document_id
        self._metadata = metadata
        self._revision = INITIAL_REVISION
        self._editor: object | None = None  # el DocumentEditor; sin importarlo (evita un ciclo)
        self._listeners: list[Callable[[DocumentEvent], None]] = []
        self._notifying = False

    # ---------------------------------------------------------------- lectura
    @property
    def id(self) -> str:
        """Identidad estable: no cambia en toda la vida del documento ni al editarlo."""
        return self._id

    @property
    def metadata(self) -> DocumentMetadata:
        """Metadatos vigentes (inmutables: es una foto, para el estado vigente se vuelve a pedir)."""
        return self._metadata

    @property
    def revision(self) -> int:
        """Revisión global: 0 al crearlo, +1 por cada cambio real."""
        return self._revision

    def subscribe(self, listener: Callable[[DocumentEvent], None]) -> Callable[[], None]:
        """Avisa de cada cambio. Devuelve la función que da de baja al suscriptor."""
        self._listeners.append(listener)

        def unsubscribe() -> None:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

        return unsubscribe

    def __repr__(self) -> str:
        width, height = self._metadata.canvas_size
        return f"Document(id={self._id!r}, revision={self._revision}, canvas={width}x{height})"

    # ---------------------------------------------------------------- internos (solo DocumentEditor)
    def _attach_editor(self, editor: object) -> None:
        if self._editor is not None:
            raise DocumentError("Este documento ya tiene un editor: solo puede haber uno.")
        self._editor = editor

    def _check_editable(self, editor: object) -> None:
        if editor is not self._editor:
            raise DocumentError("Solo el editor asociado puede modificar el documento.")
        if self._notifying:
            raise DocumentError("No se puede editar el documento desde un suscriptor de sus eventos.")

    def _commit(
        self,
        editor: object,
        metadata: DocumentMetadata,
        *,
        kind: DocumentEventKind,
        label: str,
        changed: tuple[str, ...],
    ) -> DocumentEvent:
        """Aplica un estado YA VALIDADO: sube la revisión y avisa. Nada puede fallar a medias."""
        self._check_editable(editor)
        previous = self._revision
        self._metadata = metadata
        self._revision = previous + 1
        event = DocumentEvent(kind, self._id, self._revision, previous, label, changed)
        self._notifying = True
        try:
            for listener in tuple(self._listeners):
                try:
                    listener(event)
                except Exception:  # noqa: BLE001 - un suscriptor no debe romper el documento
                    logger.exception("Un suscriptor del documento falló en %s.", kind.value)
        finally:
            self._notifying = False
        return event
