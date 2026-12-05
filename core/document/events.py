"""core/document/events.py

Responsabilidad:
    - ``DocumentEvent`` y ``DocumentEventKind``: el contrato tipado con el que el documento avisa
      de que cambió, sin que quien escucha conozca detalles internos.

No conoce:
    - Quién escucha (interfaz, historial, renderizador) ni cómo se entregan los eventos
      (``Document.subscribe``).

Notas:
    - Un evento describe un cambio YA APLICADO: ``revision`` es la revisión resultante.
    - Hoy solo existe ``METADATA``. Cada etapa añade sus tipos (capas, efectos...) sin romper a
      los suscriptores existentes: el contrato es «un tipo + qué cambió», y los campos nuevos que
      hagan falta (p. ej. el id de una capa) se añadirán como campos OPCIONALES. Las revisiones por
      capa (etapa 2) no se implementan aquí.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

__all__ = ["DocumentEvent", "DocumentEventKind"]


class DocumentEventKind(str, Enum):
    METADATA = "metadata"  # cambió algún metadato editable (nombre, resolución, perfil de color)


@dataclass(frozen=True)
class DocumentEvent:
    kind: DocumentEventKind
    document_id: str
    revision: int  # revisión del documento DESPUÉS del cambio
    previous_revision: int
    label: str  # descripción corta de la edición (la usará el futuro historial)
    changed: tuple[str, ...] = ()  # nombres de los campos de metadatos que cambiaron
