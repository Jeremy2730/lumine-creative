"""core/document/errors.py

Responsabilidad:
    - ``DocumentError``: el error de dominio del paquete ``core/document`` (datos inválidos,
      edición no permitida).

No conoce:
    - ``core/exceptions.py`` ni el motor. Sigue la convención de ``core/layers.py`` (``LayerError``
      hereda de ``ValueError``) para que el paquete no dependa de nada del proyecto. Quien integre
      el documento con la aplicación decidirá cómo convertirlo en un mensaje para el usuario.
"""
from __future__ import annotations

__all__ = ["DocumentError"]


class DocumentError(ValueError):
    """Dato o edición no válidos para un documento."""
