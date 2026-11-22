"""app/navigation.py

Responsabilidad:
    - Recordar QUÉ vista del espacio central se pidió (inicio o editor) y decidir cuál debe verse
      según haya o no un documento: ``visible(has_document)``.

No conoce:
    - Tkinter ni el documento. Quien lo usa le pasa ``has_document`` en cada consulta (hoy
      ``MainWindow``: ``_snapshot is not None``): así no existe un segundo estado que diga si hay
      documento abierto, y volver a Inicio no toca ni descarga el documento.

Reglas:
    - Sin documento siempre se ve Inicio.
    - Con documento se ve lo último que se pidió: ``show_start`` (casita) o ``show_editor`` (flecha
      de regreso, o abrir/procesar una imagen).
    - Al arrancar se pide Inicio.
"""
from __future__ import annotations

from enum import Enum


class CenterView(Enum):
    START = "start"
    EDITOR = "editor"


class ViewNavigation:
    """Vista del espacio central pedida por el usuario; independiente del estado del documento."""

    def __init__(self) -> None:
        self._wants_start = True

    def show_start(self) -> None:
        self._wants_start = True

    def show_editor(self) -> None:
        self._wants_start = False

    def visible(self, has_document: bool) -> CenterView:
        if not has_document or self._wants_start:
            return CenterView.START
        return CenterView.EDITOR

    def can_go_home(self, has_document: bool) -> bool:
        """«Volver al inicio» solo tiene sentido desde el editor."""
        return self.visible(has_document) is CenterView.EDITOR

    def can_go_back(self, has_document: bool) -> bool:
        """«Volver al documento» solo si hay documento y se está viendo Inicio."""
        return has_document and self.visible(has_document) is CenterView.START
