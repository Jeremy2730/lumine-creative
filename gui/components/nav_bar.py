"""gui/components/nav_bar.py

Responsabilidad:
    - Botones de navegación entre las dos vistas del espacio central: «🏠» (volver al inicio, en el
      editor) y «←» (volver al documento, en el inicio cuando hay uno abierto), con su globo de ayuda.
    - Mostrar uno u otro (o ninguno) y habilitarlos o no, según se lo indique la ventana.

No conoce:
    - Documentos ni vistas: recibe callbacks ya armados y ``set_mode``. No son parte del historial
      de archivos ni de los menús.
"""
from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from gui.components.buttons import SecondaryButton
from gui.components.tooltip import Tooltip

HOME_TEXT = "Volver al inicio"
BACK_TEXT = "Volver al documento"


class NavBar(ctk.CTkFrame):
    def __init__(self, master, on_home: Callable[[], None], on_back: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        font = ctk.CTkFont(size=18)
        self.home_button = SecondaryButton(self, "🏠", on_home, width=44, font=font)
        self.back_button = SecondaryButton(self, "←", on_back, width=44, font=font)
        self.home_button.grid(row=0, column=0)
        self.back_button.grid(row=0, column=0)
        self.home_button.grid_remove()
        self.back_button.grid_remove()
        self._tooltips = (Tooltip(self.home_button, HOME_TEXT), Tooltip(self.back_button, BACK_TEXT))

    def set_mode(self, *, home: bool, back: bool) -> None:
        """Qué botón se ve (los dos nunca a la vez)."""
        if home:
            self.home_button.grid()
        else:
            self.home_button.grid_remove()
        if back:
            self.back_button.grid()
        else:
            self.back_button.grid_remove()

    def set_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        self.home_button.configure(state=state)
        self.back_button.configure(state=state)
