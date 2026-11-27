"""gui/panels/layers_panel.py

Responsabilidad:
    - Panel lateral de capas: título, lista (capa superior primero) y una fila de acciones.
      Cada fila muestra el ojo de visibilidad, la miniatura y el nombre; la capa activa se
      distingue con fondo y borde de acento y nombre en negrita.
    - Pintar lo que le entrega ``LayersController`` (``show_layers``) y avisarle de las acciones
      del usuario (seleccionar, ojo, renombrar con doble clic, ＋ ⧉ 🗑 ▲ ▼).

No conoce:
    - La pila de capas, la composición ni el visor: solo recibe filas ya preparadas y estados de
      acciones. No dibuja la imagen del documento (eso es del ``ImagePanel`` que ya tiene Remove).
    - Remove: es un componente independiente, todavía sin integrar en ninguna ventana.

Notas:
    - Ancho fijo (``PANEL_WIDTH``): se coloca en una columna propia a la derecha del visor.
    - Las filas se ACTUALIZAN en el sitio (no se destruyen y recrean en cada cambio): un clic en el
      ojo o en una fila no destruye el widget que está atendiendo el clic, y una edición de nombre
      en curso no se pierde por un repintado. Solo se destruyen las filas de capas eliminadas.
    - El ``CTkScrollableFrame`` va dentro de un contenedor propio y lo que se muestra u oculta es el
      contenedor (``grid_remove`` sobre el marco desplazable no es fiable; ver ``StartView``).
    - Renombrar: doble clic en el nombre (con el panel bloqueado no abre la edición, y una edición
      en curso se descarta si el panel se bloquea); Enter o perder el foco confirma, Esc cancela. Si el
      controlador rechaza el nombre (vacío, demasiado largo) la fila vuelve a mostrar el anterior.
    - Bloqueo: con ``LayerActions.enabled`` en False (p. ej. mientras RMBG procesa) se deshabilitan los
      botones inferiores, el ojo de cada fila Y el renombrado; al volver a True todo se habilita. Las filas
      nuevas nacen ya con el estado vigente.
    - Sin capas: mensaje «Sin capas». Con una sola: eliminar, subir y bajar quedan deshabilitados
      (lo decide el controlador en ``LayerActions``); el ojo sigue funcionando.
    - Es una vista pasiva: ningún método lanza trabajo pesado; las miniaturas llegan ya hechas (PIL)
      y aquí solo se envuelven en ``CTkImage``.
    - NO verificado con Tk real en el entorno de desarrollo; ver tests/test_layers_panel.py.
"""
from __future__ import annotations

from collections.abc import Sequence

import customtkinter as ctk
from PIL import Image

from app.controllers.layers_controller import LayerActions, LayerRow, LayersController
from app.controllers.start_controller import shorten_middle
from gui.components.buttons import SecondaryButton
from gui.components.tooltip import Tooltip

PANEL_WIDTH = 240
ROW_HEIGHT = 52
THUMB_BOX = 44
_NAME_CHARS = 20
_EYE_TEXT = {True: "👁", False: "—"}

_ROW_NORMAL = ("gray90", "gray17")
_ROW_HOVER = ("gray85", "gray21")
_ROW_ACTIVE = ("#cfe3f7", "#23415c")
_ACCENT = ("#3B8ED0", "#1F6AA5")
_THUMB_BG = ("gray80", "gray26")
_MUTED = ("gray40", "gray60")
_TEXT = ("gray10", "gray90")

_TIPS = {
    "new": "Nueva capa vacía",
    "duplicate": "Duplicar capa",
    "delete": "Eliminar capa",
    "up": "Subir capa",
    "down": "Bajar capa",
    "eye": "Mostrar u ocultar la capa",
}


class _LayerRowWidget(ctk.CTkFrame):
    """Una fila: ojo | miniatura | nombre."""

    def __init__(self, master, layer_id: int, controller: LayersController) -> None:
        super().__init__(
            master, height=ROW_HEIGHT, corner_radius=8, fg_color=_ROW_NORMAL, border_width=0, border_color=_ACCENT
        )
        self.layer_id = layer_id
        self._controller = controller
        self._row: LayerRow | None = None
        self._enabled = True
        self._image: ctk.CTkImage | None = None  # referencia: Tk no la retiene
        self._shown_thumb: Image.Image | None = None
        self._entry: ctk.CTkEntry | None = None
        self.grid_propagate(False)
        self.columnconfigure(2, weight=1)
        self.rowconfigure(0, weight=1)

        self.eye_button = ctk.CTkButton(
            self,
            text=_EYE_TEXT[True],
            width=30,
            height=30,
            corner_radius=6,
            fg_color="transparent",
            hover_color=("gray80", "gray28"),
            text_color=_TEXT,
            command=lambda: controller.toggle_visible(layer_id),
        )
        self.eye_button.grid(row=0, column=0, padx=(6, 2))
        self.thumb_label = ctk.CTkLabel(
            self, text="", width=THUMB_BOX, height=THUMB_BOX, corner_radius=4, fg_color=_THUMB_BG
        )
        self.thumb_label.grid(row=0, column=1, padx=4)
        self.name_label = ctk.CTkLabel(self, text="", anchor="w")
        self.name_label.grid(row=0, column=2, padx=(4, 8), sticky="ew")

        for widget in (self, self.thumb_label, self.name_label):
            widget.bind("<Button-1>", lambda _e: self.activate())
            widget.bind("<Enter>", lambda _e: self._hover(True))
            widget.bind("<Leave>", lambda _e: self._on_leave())
        self.name_label.bind("<Double-Button-1>", lambda _e: self.start_rename())

    # ------------------------------------------------------------ API
    @property
    def editing(self) -> bool:
        return self._entry is not None

    @property
    def rename_entry(self) -> ctk.CTkEntry | None:
        return self._entry

    def activate(self) -> None:
        """Clic en la fila: la hace activa."""
        self._controller.select(self.layer_id)

    def update_row(self, row: LayerRow, enabled: bool = True) -> None:
        self._row = row
        self._enabled = enabled
        if not enabled and self._entry is not None:
            self._finish_rename(False)  # se bloqueó en mitad de una edición: se descarta
        self.eye_button.configure(
            text=_EYE_TEXT[row.visible],
            text_color=_TEXT if row.visible else _MUTED,
            state="normal" if enabled else "disabled",  # bloqueado igual que los botones inferiores
        )
        self.name_label.configure(
            text=shorten_middle(row.name, _NAME_CHARS),
            font=ctk.CTkFont(weight="bold" if row.active else "normal"),
            text_color=_TEXT if row.visible else _MUTED,
        )
        self.configure(
            fg_color=_ROW_ACTIVE if row.active else _ROW_NORMAL,
            border_width=2 if row.active else 0,
        )
        if row.thumbnail is not self._shown_thumb:
            self._shown_thumb = row.thumbnail
            self._image = ctk.CTkImage(light_image=row.thumbnail, dark_image=row.thumbnail, size=row.thumbnail.size)
            self.thumb_label.configure(image=self._image)

    # ------------------------------------------------------------ renombrar
    def start_rename(self) -> None:
        if self._entry is not None or self._row is None or not self._enabled:
            return  # bloqueado (p. ej. RMBG procesando): el doble clic no abre la edición
        entry = ctk.CTkEntry(self, height=28)
        entry.insert(0, self._row.name)
        entry.grid(row=0, column=2, padx=(4, 8), sticky="ew")
        self.name_label.grid_remove()
        self._entry = entry
        entry.bind("<Return>", lambda _e: self._finish_rename(True))
        entry.bind("<KP_Enter>", lambda _e: self._finish_rename(True))
        entry.bind("<Escape>", lambda _e: self._finish_rename(False))
        entry.bind("<FocusOut>", lambda _e: self._finish_rename(True))
        entry.focus_set()
        entry.select_range(0, "end")

    def commit_rename(self) -> None:
        """Confirma el nombre escrito (Enter o perder el foco)."""
        self._finish_rename(True)

    def cancel_rename(self) -> None:
        """Descarta lo escrito (Esc)."""
        self._finish_rename(False)

    def _finish_rename(self, commit: bool) -> None:
        entry = self._entry
        if entry is None:
            return
        self._entry = None  # antes de destruir: el FocusOut que provoca la destrucción no repite
        text = entry.get()
        entry.destroy()
        self.name_label.grid()
        if commit and self._row is not None and text != self._row.name:
            self._controller.rename(self.layer_id, text)

    # ------------------------------------------------------------ aspecto
    def _hover(self, on: bool) -> None:
        if self._row is not None and not self._row.active:
            self.configure(fg_color=_ROW_HOVER if on else _ROW_NORMAL)

    def _on_leave(self) -> None:
        # Pasar de la fila a uno de sus hijos también dispara «Leave»: solo cuenta salir de verdad.
        x, y = self.winfo_pointerxy()
        inside = (
            self.winfo_rootx() <= x < self.winfo_rootx() + self.winfo_width()
            and self.winfo_rooty() <= y < self.winfo_rooty() + self.winfo_height()
        )
        if not inside:
            self._hover(False)


class LayersPanel(ctk.CTkFrame):
    """Panel de capas. Implementa ``LayersView``; se conecta solo al controlador."""

    def __init__(self, master, controller: LayersController) -> None:
        super().__init__(master, width=PANEL_WIDTH, corner_radius=12)
        self.grid_propagate(False)  # ancho fijo; la altura la da quien lo coloque
        self._controller = controller
        self._rows: dict[int, _LayerRowWidget] = {}
        self._order: list[int] = []
        self._actions = LayerActions()
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        ctk.CTkLabel(self, text="Capas", font=ctk.CTkFont(weight="bold"), anchor="w").grid(
            row=0, column=0, padx=14, pady=(12, 4), sticky="ew"
        )
        self._list_holder = ctk.CTkFrame(self, fg_color="transparent")
        self._list_holder.grid(row=1, column=0, padx=6, sticky="nsew")
        self._list_holder.columnconfigure(0, weight=1)
        self._list_holder.rowconfigure(0, weight=1)
        self._scroll = ctk.CTkScrollableFrame(self._list_holder, fg_color="transparent")
        self._scroll.grid(row=0, column=0, sticky="nsew")
        self._scroll.columnconfigure(0, weight=1)
        self._empty = ctk.CTkLabel(self, text="Sin capas", text_color=_MUTED)
        self._empty.grid(row=1, column=0)
        self._empty.grid_remove()

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=2, column=0, padx=8, pady=(6, 10), sticky="ew")
        self.new_button = self._action_button(footer, 0, "＋", "new", controller.new_layer)
        self.duplicate_button = self._action_button(footer, 1, "⧉", "duplicate", controller.duplicate)
        self.delete_button = self._action_button(footer, 2, "🗑", "delete", controller.delete)
        self.up_button = self._action_button(footer, 3, "▲", "up", controller.move_up)
        self.down_button = self._action_button(footer, 4, "▼", "down", controller.move_down)
        self._tooltips = [
            Tooltip(button, _TIPS[key])
            for key, button in (
                ("new", self.new_button),
                ("duplicate", self.duplicate_button),
                ("delete", self.delete_button),
                ("up", self.up_button),
                ("down", self.down_button),
            )
        ]
        controller.attach_view(self)

    @staticmethod
    def _action_button(master, column: int, text: str, key: str, command) -> SecondaryButton:
        button = SecondaryButton(master, text, command, width=38)
        button.configure(height=30)
        button.grid(row=0, column=column, padx=2)
        return button

    # ------------------------------------------------------------ consulta (pruebas y soporte)
    @property
    def row_ids(self) -> tuple[int, ...]:
        """Ids de las filas, en el orden en que se ven (la superior primero)."""
        return tuple(self._order)

    def row_widget(self, layer_id: int) -> _LayerRowWidget:
        return self._rows[layer_id]

    @property
    def actions(self) -> LayerActions:
        return self._actions

    @property
    def shows_empty_message(self) -> bool:
        return bool(self._empty.winfo_manager())

    # ------------------------------------------------------------ LayersView
    def show_layers(self, rows: Sequence[LayerRow], actions: LayerActions) -> None:
        self._actions = actions
        keep = {row.id for row in rows}
        for layer_id in [i for i in self._rows if i not in keep]:
            self._rows.pop(layer_id).destroy()
        for index, row in enumerate(rows):
            widget = self._rows.get(row.id)
            if widget is None:
                widget = _LayerRowWidget(self._scroll, row.id, self._controller)
                self._rows[row.id] = widget
            widget.update_row(row, actions.enabled)
            widget.grid(row=index, column=0, padx=2, pady=2, sticky="ew")
        self._order = [row.id for row in rows]
        if rows:
            self._empty.grid_remove()
            self._list_holder.grid()
        else:
            self._list_holder.grid_remove()
            self._empty.grid()
        for button, allowed in (
            (self.new_button, actions.can_new),
            (self.duplicate_button, actions.can_duplicate),
            (self.delete_button, actions.can_delete),
            (self.up_button, actions.can_move_up),
            (self.down_button, actions.can_move_down),
        ):
            button.configure(state="normal" if allowed else "disabled")
