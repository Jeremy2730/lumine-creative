"""core/document/editor.py

Responsabilidad:
    - ``DocumentEditor``: la ÚNICA puerta autorizada para modificar un ``Document``. Valida antes
      de tocar nada, y solo si todo es válido aplica el cambio, sube la revisión y genera el evento.

No conoce:
    - Tkinter, el motor, las herramientas, Remove ni ``core/layers.py``. No edita imágenes, capas,
      efectos ni historial: esas operaciones se añadirán aquí en etapas posteriores, cada una con
      el mismo patrón (validar → construir el estado nuevo → aplicarlo con una sola llamada).

Notas:
    - Garantías: (1) una edición inválida lanza ``DocumentError`` y deja el documento EXACTAMENTE
      como estaba (misma revisión, mismos metadatos, ningún evento); (2) una edición que no cambia
      nada no sube la revisión ni avisa (devuelve ``None``); (3) una edición real sube la revisión
      en 1 y devuelve su ``DocumentEvent``.
    - Hoy se pueden editar ``name``, ``dpi`` e ``icc_profile``. El tamaño del lienzo NO (ver
      ``metadata.py``).
    - ``label`` describe la edición (la usará el futuro historial para mostrar y agrupar pasos).
      La agrupación de ediciones relacionadas (p. ej. un deslizador) se decidirá con el historial y
      NO está implementada.
    - Hay un único editor por documento: crear otro para el mismo ``Document`` lanza error.
"""
from __future__ import annotations

from dataclasses import replace

from core.document.document import Document
from core.document.errors import DocumentError
from core.document.events import DocumentEvent, DocumentEventKind
from core.document.metadata import DocumentMetadata

__all__ = ["DocumentEditor", "EDITABLE_METADATA_FIELDS"]

#: Campos de ``DocumentMetadata`` que ``DocumentEditor.update_metadata`` permite cambiar.
EDITABLE_METADATA_FIELDS = frozenset({"name", "dpi", "icc_profile"})

DEFAULT_METADATA_LABEL = "Cambiar metadatos"


class DocumentEditor:
    def __init__(self, document: Document) -> None:
        if not isinstance(document, Document):
            raise DocumentError("DocumentEditor necesita un Document.")
        document._attach_editor(self)  # lanza si ya tenía editor
        self._document = document

    @property
    def document(self) -> Document:
        return self._document

    def update_metadata(
        self, *, label: str = DEFAULT_METADATA_LABEL, **changes: object
    ) -> DocumentEvent | None:
        """Cambia metadatos editables (``name``, ``dpi``, ``icc_profile``).

        ``dpi=None`` o ``icc_profile=None`` borran el dato. Devuelve el evento, o ``None`` si no
        cambió nada. Lanza ``DocumentError`` (sin tocar el documento) si un campo no es editable o
        el valor no es válido.
        """
        _check_label(label)
        unknown = set(changes) - EDITABLE_METADATA_FIELDS
        if unknown:
            raise DocumentError(
                f"Campos de metadatos no editables: {', '.join(sorted(unknown))}."
            )
        document = self._document
        document._check_editable(self)  # falla antes de validar nada si no procede
        current = document.metadata
        candidate = replace(current, **changes)  # vuelve a validar todo; si falla, nada cambió
        changed = tuple(
            sorted(name for name in changes if getattr(candidate, name) != getattr(current, name))
        )
        if not changed:
            return None
        return document._commit(
            self, candidate, kind=DocumentEventKind.METADATA, label=label, changed=changed
        )


def _check_label(label: object) -> None:
    if not isinstance(label, str) or not label.strip():
        raise DocumentError("La etiqueta de la edición debe ser un texto no vacío.")
