"""gui/components/tooltip.py

Responsabilidad:
    - Globo de ayuda sencillo para un widget: aparece tras una breve espera con el puntero encima
      y desaparece al salir, pulsar o destruir el widget.

No conoce:
    - Qué hace el widget. Es solo presentación y nunca interrumpe la acción del widget: cualquier
      fallo al mostrar el globo se ignora.
"""
from __future__ import annotations

import tkinter as tk

_DELAY_MS = 500


class Tooltip:
    def __init__(self, widget: tk.Misc, text: str, delay_ms: int = _DELAY_MS) -> None:
        self._widget = widget
        self._text = text
        self._delay = delay_ms
        self._after_id: str | None = None
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")
        widget.bind("<Destroy>", self._hide, add="+")

    @property
    def text(self) -> str:
        return self._text

    @property
    def visible(self) -> bool:
        return self._tip is not None

    def _schedule(self, _event: object = None) -> None:
        self._cancel()
        try:
            self._after_id = self._widget.after(self._delay, self.show)
        except tk.TclError:
            self._after_id = None

    def _cancel(self) -> None:
        if self._after_id is not None:
            try:
                self._widget.after_cancel(self._after_id)
            except tk.TclError:
                pass
            self._after_id = None

    def show(self) -> None:
        self._after_id = None
        if self._tip is not None:
            return
        try:
            x = self._widget.winfo_pointerx() + 12
            y = self._widget.winfo_pointery() + 18
            tip = tk.Toplevel(self._widget)
            tip.wm_overrideredirect(True)
            tip.wm_geometry(f"+{x}+{y}")
            tk.Label(
                tip,
                text=self._text,
                bg="#2b2b2b",
                fg="#dce4ee",
                bd=1,
                relief="solid",
                padx=6,
                pady=3,
            ).pack()
            self._tip = tip
        except tk.TclError:
            self._tip = None

    def _hide(self, _event: object = None) -> None:
        self._cancel()
        tip, self._tip = self._tip, None
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass
