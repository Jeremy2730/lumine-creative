"""gui/panels/start_view.py

Responsabilidad:
    - Pantalla de inicio: bienvenida, botón «Abrir imagen…» y una cuadrícula de tarjetas con los
      archivos recientes (miniatura, nombre, carpeta, y «No disponible» si el archivo ya no existe).
    - Estado vacío cuando no hay recientes.
    - Pintar lo que le entrega ``StartController`` (``show_items`` / ``set_thumbnail``) y avisarle
      de los clics (abrir un reciente, abrir el diálogo).

No conoce:
    - El historial, la caché de miniaturas ni cómo se abre un archivo: todo eso es del controlador.
    - El visor. Comparte el espacio central de la ventana con ``ImagePanel``; quien decide cuál va
      delante es ``MainWindow`` (``tkraise``).

Notas:
    - Es una vista pasiva: ningún método lanza trabajo pesado. Las miniaturas llegan ya cargadas
      (PIL) desde el controlador y aquí solo se envuelven en ``CTkImage`` (hilo de la GUI).
    - Se muestran con su proporción y sin ampliarlas (``fit_inside``); el recuadro de la miniatura
      tiene tamaño fijo y mientras no llega (o no existe) muestra un marcador.
    - Las tarjetas se reconstruyen en cada ``show_items``; el número de columnas se adapta al ancho
      (solo se recoloca cuando cambia).
    - Un archivo no disponible se atenúa y no responde al clic.
"""
from __future__ import annotations

from collections.abc import Sequence

import customtkinter as ctk
from PIL import Image

from app.controllers.start_controller import (
    StartController,
    StartItem,
    fit_inside,
    shorten_middle,
    shorten_path,
)
from gui.components.buttons import PrimaryButton

CARD_W, CARD_H = 200, 232
THUMB_W, THUMB_H = 176, 140
_GAP = 8
_SCROLLBAR_ROOM = 32  # margen para la barra de desplazamiento y el relleno
_NAME_CHARS, _FOLDER_CHARS = 24, 30

_CARD_COLORS = ("gray90", "gray17")
_CARD_HOVER = ("gray82", "gray22")
_CARD_MISSING = ("gray94", "gray14")
_THUMB_BG = ("gray80", "gray26")
_MUTED = ("gray40", "gray60")
_MISSING_TEXT = ("#cf222e", "#f85149")  # mismo rojo que los errores de la barra de estado


class _RecentCard(ctk.CTkFrame):
    """Tarjeta de un archivo reciente."""

    def __init__(self, master, item: StartItem, on_open) -> None:
        colors = _CARD_COLORS if item.available else _CARD_MISSING
        super().__init__(master, width=CARD_W, height=CARD_H, corner_radius=10, fg_color=colors)
        self.grid_propagate(False)
        self.columnconfigure(0, weight=1)
        self._item = item
        self._on_open = on_open
        self._normal = colors
        self._image: ctk.CTkImage | None = None  # referencia: Tk no la retiene

        self._thumb = ctk.CTkLabel(
            self,
            text="🖼",
            font=ctk.CTkFont(size=34),
            text_color=_MUTED,
            width=THUMB_W,
            height=THUMB_H,
            corner_radius=6,
            fg_color=_THUMB_BG,
        )
        self._thumb.grid(row=0, column=0, padx=12, pady=(12, 6))
        self._name = ctk.CTkLabel(
            self,
            text=shorten_middle(item.name, _NAME_CHARS),
            font=ctk.CTkFont(weight="bold"),
            anchor="w",
            text_color=None if item.available else _MUTED,  # None = color del tema
        )
        self._name.grid(row=1, column=0, padx=14, sticky="ew")
        self._folder = ctk.CTkLabel(
            self,
            text=shorten_path(item.folder, _FOLDER_CHARS),
            font=ctk.CTkFont(size=11),
            text_color=_MUTED,
            anchor="w",
        )
        self._folder.grid(row=2, column=0, padx=14, sticky="ew")
        self._children: list[ctk.CTkBaseClass] = [self._thumb, self._name, self._folder]
        if not item.available:
            status = ctk.CTkLabel(
                self,
                text="⚠ No disponible",
                font=ctk.CTkFont(size=11),
                text_color=_MISSING_TEXT,
                anchor="w",
            )
            status.grid(row=3, column=0, padx=14, pady=(2, 0), sticky="ew")
            self._children.append(status)
        else:
            for widget in (self, *self._children):
                widget.bind("<Button-1>", lambda _e: self.activate())
        for widget in (self, *self._children):
            widget.bind("<Enter>", lambda _e: self._hover(True))
            widget.bind("<Leave>", lambda _e: self._on_leave())

    def activate(self) -> None:
        """Clic en la tarjeta: abre el archivo (una tarjeta no disponible no hace nada)."""
        if self._item.available:
            self._on_open(self._item)

    def set_thumbnail(self, image: Image.Image | None) -> None:
        if image is None:
            return  # se queda el marcador
        size = fit_inside(image.size, (THUMB_W, THUMB_H))
        self._image = ctk.CTkImage(light_image=image, dark_image=image, size=size)
        self._thumb.configure(image=self._image, text="")

    def _hover(self, on: bool) -> None:
        if self._item.available:
            self.configure(fg_color=_CARD_HOVER if on else self._normal)

    def _on_leave(self) -> None:
        # Pasar de la tarjeta a uno de sus hijos también dispara «Leave»: solo cuenta salir de verdad.
        x, y = self.winfo_pointerxy()
        inside = (
            self.winfo_rootx() <= x < self.winfo_rootx() + self.winfo_width()
            and self.winfo_rooty() <= y < self.winfo_rooty() + self.winfo_height()
        )
        if not inside:
            self._hover(False)


class StartView(ctk.CTkFrame):
    """Vista de inicio del espacio central. Implementa ``StartScreenView``."""

    def __init__(self, master, controller: StartController, app_title: str) -> None:
        super().__init__(master, corner_radius=12)
        self._controller = controller
        self._cards: dict[str, _RecentCard] = {}
        self._order: list[str] = []
        self._columns = 0
        self._last_images: dict[str, Image.Image] = {}  # para repintar tras reconstruir las tarjetas
        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        ctk.CTkLabel(
            self, text=f"Bienvenido a {app_title}", font=ctk.CTkFont(size=26, weight="bold")
        ).grid(row=0, column=0, padx=24, pady=(28, 2))
        ctk.CTkLabel(
            self,
            text="Abre una imagen para comenzar o continúa con un archivo reciente.",
            text_color=_MUTED,
        ).grid(row=1, column=0, padx=24)
        PrimaryButton(self, "📂  Abrir imagen…", controller.open_dialog, width=190).grid(
            row=2, column=0, padx=24, pady=(16, 8)
        )

        self._recent_area = ctk.CTkFrame(self, fg_color="transparent")
        self._recent_area.grid(row=3, column=0, padx=16, pady=(8, 16), sticky="nsew")
        self._recent_area.columnconfigure(0, weight=1)
        self._recent_area.rowconfigure(1, weight=1)
        self._section_title = ctk.CTkLabel(
            self._recent_area, text="Archivos recientes", font=ctk.CTkFont(weight="bold"), anchor="w"
        )
        self._section_title.grid(row=0, column=0, padx=8, pady=(0, 4), sticky="w")
        # El CTkScrollableFrame va siempre colocado dentro de un contenedor propio; lo que se
        # muestra u oculta es el contenedor (grid_remove sobre el marco desplazable no es fiable).
        self._list_holder = ctk.CTkFrame(self._recent_area, fg_color="transparent")
        self._list_holder.grid(row=1, column=0, sticky="nsew")
        self._list_holder.columnconfigure(0, weight=1)
        self._list_holder.rowconfigure(0, weight=1)
        self._scroll = ctk.CTkScrollableFrame(self._list_holder, fg_color="transparent")
        self._scroll.grid(row=0, column=0, sticky="nsew")
        self._empty = ctk.CTkLabel(
            self._recent_area,
            text="Todavía no hay archivos recientes.\nAbre tu primera imagen para empezar.",
            text_color=_MUTED,
            justify="center",
        )
        self._empty.grid(row=1, column=0)
        # Hasta que llegue la primera lista no se muestra ni la cuadrícula ni el estado vacío.
        self._section_title.grid_remove()
        self._list_holder.grid_remove()
        self._empty.grid_remove()
        self.bind("<Configure>", self._on_configure)

    # ------------------------------------------------------------ StartScreenView
    def show_items(self, items: Sequence[StartItem]) -> None:
        for card in self._cards.values():
            card.destroy()
        self._cards.clear()
        self._order = []
        if not items:
            self._section_title.grid_remove()
            self._list_holder.grid_remove()
            self._empty.grid()
            self._last_images.clear()
            return
        self._empty.grid_remove()
        self._section_title.grid()
        self._list_holder.grid()
        keep = {item.key for item in items}
        self._last_images = {k: v for k, v in self._last_images.items() if k in keep}
        for item in items:
            card = _RecentCard(self._scroll, item, self._controller.open_item)
            self._cards[item.key] = card
            self._order.append(item.key)
            image = self._last_images.get(item.key)
            if image is not None:
                card.set_thumbnail(image)
        self._columns = 0  # fuerza recolocar
        self._relayout()

    def set_thumbnail(self, key: str, image: Image.Image | None) -> None:
        card = self._cards.get(key)
        if card is None:
            return  # la lista cambió mientras tanto
        if image is not None:
            self._last_images[key] = image
        card.set_thumbnail(image)

    # ------------------------------------------------------------ disposición
    def _on_configure(self, _event=None) -> None:
        self._relayout()

    def _relayout(self) -> None:
        if not self._order:
            return
        usable = max(self.winfo_width() - _SCROLLBAR_ROOM, CARD_W)
        columns = max(1, usable // (CARD_W + 2 * _GAP))
        if columns == self._columns:
            return
        self._columns = columns
        for index, key in enumerate(self._order):
            self._cards[key].grid(
                row=index // columns, column=index % columns, padx=_GAP, pady=_GAP
            )
