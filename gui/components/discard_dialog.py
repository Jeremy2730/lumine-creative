"""gui/components/discard_dialog.py

Responsabilidad:
    - Confirmación modal «¿Cerrar Remove?» cuando se pide cerrar un espacio de trabajo con cambios sin
      confirmar: «Seguir editando» / «Descartar cambios y cerrar» (``ask_discard_changes``).

No conoce:
    - Cuándo preguntar ni qué hacer con la respuesta: lo decide ``RemoveController.request_close``; la
      ventana principal solo le pasa esta función como ``confirm_discard``.

Notas:
    - Es el ÚNICO ``Toplevel`` que queda en el flujo de Remove, y es legítimo: un diálogo modal pequeño.
      Es hijo de la ventana que lo pide (``transient``) y se centra sobre ella. ``grab_set`` se toma con
      ``_MODAL_DELAY_MS`` de retraso para que la ventana ya exista en pantalla (tras el icono que
      CustomTkinter pone a los 200 ms en Windows). Su X equivale a «Seguir editando», igual que Esc/Entrar.
    - ``ask_discard_changes`` espera con ``parent.wait_window``: devuelve ``True`` solo para «Descartar».
"""
from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from gui.components.buttons import PrimaryButton, SecondaryButton

_MODAL_DELAY_MS = 250
_DISCARD_TITLE = "¿Cerrar Remove?"
_DISCARD_MESSAGE = (
    "Hay cambios sin confirmar. Si cierras ahora, perderás los cambios realizados en esta sesión."
)
_KEEP_EDITING_TEXT = "Seguir editando"
_DISCARD_TEXT = "Descartar cambios y cerrar"


class DiscardChangesDialog(ctk.CTkToplevel):
    """Confirmación modal. ``discard`` = respuesta (``True`` = «Descartar cambios y cerrar»)."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.discard = False
        self._job: str | None = None
        self.title(_DISCARD_TITLE)
        self.resizable(False, False)
        self.transient(parent)
        self.columnconfigure(0, weight=1)
        ctk.CTkLabel(
            self, text=_DISCARD_TITLE, anchor="w", font=ctk.CTkFont(size=16, weight="bold")
        ).grid(row=0, column=0, padx=24, pady=(20, 4), sticky="w")
        ctk.CTkLabel(
            self, text=_DISCARD_MESSAGE, anchor="w", justify="left", wraplength=380
        ).grid(row=1, column=0, padx=24, pady=(0, 16), sticky="w")
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=2, column=0, padx=24, pady=(0, 20), sticky="e")
        self._keep_button = PrimaryButton(buttons, _KEEP_EDITING_TEXT, self._keep)
        self._keep_button.grid(row=0, column=0, padx=(0, 8))
        SecondaryButton(buttons, _DISCARD_TEXT, self._drop).grid(row=0, column=1)
        self.protocol("WM_DELETE_WINDOW", self._keep)  # la X de ESTE diálogo = «Seguir editando»
        self.bind("<Escape>", lambda _e: self._keep())
        self.bind("<Return>", lambda _e: self._keep())
        self._center_over(parent)
        self._job = self.after(_MODAL_DELAY_MS, self._take_modal)

    def _center_over(self, parent) -> None:
        try:
            self.update_idletasks()
            x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 2
            self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        except tk.TclError:
            pass  # solo estética

    def _take_modal(self) -> None:
        self._job = None
        try:
            self.grab_set()
            self._keep_button.focus_set()
        except tk.TclError:
            pass

    def _keep(self) -> None:
        self._finish(False)

    def _drop(self) -> None:
        self._finish(True)

    def _finish(self, discard: bool) -> None:
        self.discard = discard
        job, self._job = self._job, None
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()


def ask_discard_changes(parent) -> bool:
    """Muestra la confirmación y espera. ``True`` = «Descartar cambios y cerrar»; ``False`` = «Seguir editando»."""
    dialog = DiscardChangesDialog(parent)
    parent.wait_window(dialog)
    return dialog.discard
