"""core/document/metadata.py

Responsabilidad:
    - ``DocumentMetadata``: los datos que describen al DOCUMENTO como tal y que viajarán con él
      al guardarlo: nombre, tamaño del lienzo, resolución (PPI) y perfil de color (ICC).
    - Validar esos datos al construirlos: un ``DocumentMetadata`` que existe es siempre válido.

No conoce:
    - Tkinter, el visor, el motor, las herramientas ni ``core/layers.py``.
    - Estado de interfaz: zoom, desplazamiento, selección, paneles y herramienta activa NO son
      metadatos del documento; pertenecerán al futuro ``ViewState`` y nunca se guardan aquí.

Notas:
    - Es INMUTABLE (``frozen=True``); un cambio produce otra instancia (``dataclasses.replace``,
      que vuelve a validar). Por eso se puede compartir sin copiar y guardarse en una historia.
    - ``dpi=None`` significa «resolución desconocida» (igual que ``ImageSnapshot.dpi``); la
      aplicación decide qué valor de reserva usa al calcular, no el documento.
    - Los límites (``MAX_CANVAS_SIDE``, ``MAX_DPI``, ``MAX_ICC_BYTES``, ``MAX_NAME_LENGTH``) son
      guardas de cordura contra datos absurdos o corruptos, no límites de producto.
    - El tamaño del lienzo es un metadato del documento, pero NO se cambia mediante
      ``DocumentEditor`` todavía: cambiar el lienzo afectará a las capas (etapa 2) y su política
      se decidirá entonces.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from core.document.errors import DocumentError

__all__ = [
    "DocumentMetadata",
    "MAX_CANVAS_SIDE",
    "MAX_DPI",
    "MAX_ICC_BYTES",
    "MAX_NAME_LENGTH",
]

MAX_CANVAS_SIDE = 100_000  # píxeles por lado
MAX_DPI = 100_000.0
MAX_ICC_BYTES = 16 * 1024 * 1024
MAX_NAME_LENGTH = 255


@dataclass(frozen=True)
class DocumentMetadata:
    canvas_width: int
    canvas_height: int
    dpi: float | None = None
    icc_profile: bytes | None = None
    name: str = ""

    def __post_init__(self) -> None:
        _check_canvas_side("canvas_width", self.canvas_width)
        _check_canvas_side("canvas_height", self.canvas_height)
        if self.dpi is not None:
            if isinstance(self.dpi, bool) or not isinstance(self.dpi, (int, float)):
                raise DocumentError(f"dpi debe ser un número o None, no {type(self.dpi).__name__}.")
            if not math.isfinite(self.dpi) or not 0 < self.dpi <= MAX_DPI:
                raise DocumentError(f"dpi fuera de rango (0, {MAX_DPI:g}]: {self.dpi!r}.")
            object.__setattr__(self, "dpi", float(self.dpi))  # un solo tipo: 72 y 72.0 son lo mismo
        if self.icc_profile is not None:
            if not isinstance(self.icc_profile, bytes):  # ``bytes`` y no ``bytearray``: inmutable
                raise DocumentError("icc_profile debe ser bytes o None.")
            if not 0 < len(self.icc_profile) <= MAX_ICC_BYTES:
                raise DocumentError(f"icc_profile vacío o mayor de {MAX_ICC_BYTES} bytes.")
        if not isinstance(self.name, str):
            raise DocumentError("El nombre del documento debe ser texto.")
        if len(self.name) > MAX_NAME_LENGTH or (self.name and not self.name.isprintable()):
            raise DocumentError(
                f"Nombre de documento no válido (máximo {MAX_NAME_LENGTH} caracteres imprimibles)."
            )

    @property
    def canvas_size(self) -> tuple[int, int]:
        """(ancho, alto) del lienzo en píxeles."""
        return (self.canvas_width, self.canvas_height)

    def __repr__(self) -> str:  # no vuelca el perfil ICC (puede ser de varios KB)
        icc = f"{len(self.icc_profile)} bytes" if self.icc_profile is not None else None
        return (
            f"DocumentMetadata(canvas={self.canvas_width}x{self.canvas_height}, "
            f"dpi={self.dpi!r}, icc_profile={icc}, name={self.name!r})"
        )


def _check_canvas_side(field: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DocumentError(f"{field} debe ser un entero, no {type(value).__name__}.")
    if not 1 <= value <= MAX_CANVAS_SIDE:
        raise DocumentError(f"{field} fuera de rango [1, {MAX_CANVAS_SIDE}]: {value}.")
