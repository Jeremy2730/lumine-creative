"""app/controllers/start_controller.py

Responsabilidad:
    - Coordinar ``RecentFiles`` y ``ThumbnailService`` para la pantalla de inicio: lista de
      recientes lista para pintar (``StartItem``) y miniaturas que llegan una a una.
    - Abrir un reciente por el flujo existente (``FileController.open_path``, inyectado como
      función): este controlador no tiene una segunda lógica de apertura.
    - Hacer todo el trabajo de disco (consultar el historial, comprobar que los archivos
      existen, generar o leer miniaturas) en un hilo de segundo plano y entregar los
      resultados a la vista SOLO desde ``process_pending()``, que llama el hilo de la GUI.

No conoce:
    - Tkinter ni widgets. La vista implementa ``StartScreenView`` (``show_items`` y
      ``set_thumbnail``) y solo la tocan llamadas hechas desde ``process_pending()``.
    - El JSON de recientes ni la caché: solo usa las APIs públicas de ambos servicios.

Notas:
    - Mecanismo de hilos: el mismo ``BackgroundTaskRunner`` del resto de la aplicación (una cola
      que se vacía en el hilo de la GUI). Los hilos de trabajo nunca llaman a la vista.
    - Cada ``refresh()`` abre una «generación»: los resultados de una generación anterior se
      descartan, así dos refrescos seguidos no se pisan ni pintan datos viejos.
    - Las miniaturas se piden de una en una (la siguiente se encola al llegar la anterior): la
      lista aparece enseguida y las imágenes entran según se generan.
    - Un archivo ausente se muestra como no disponible; el historial NO se toca (puede ser una
      unidad desconectada). La caché sí se depura con ``retain`` usando todas las rutas del
      historial, ausentes incluidas.
    - Un fallo al leer el historial o generar una miniatura se registra y no afecta a abrir archivos.
"""
from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from PIL import Image

from app.services.recent_files import RecentEntry, RecentFiles, path_key
from app.services.task_runner import BackgroundTaskRunner
from app.services.thumbnails import ThumbnailService

logger = logging.getLogger(__name__)

__all__ = [
    "StartController",
    "StartItem",
    "StartScreenView",
    "fit_inside",
    "shorten_middle",
    "shorten_path",
]


@dataclass(frozen=True)
class StartItem:
    """Un archivo reciente listo para mostrar."""

    key: str  # ``path_key``: identifica la tarjeta aunque cambie la escritura de la ruta
    path: Path
    name: str
    folder: str  # carpeta que lo contiene, completa (la vista la acorta)
    last_opened: datetime
    available: bool  # False si el archivo ya no existe (p. ej. unidad desconectada)

    @classmethod
    def from_entry(cls, entry: RecentEntry) -> "StartItem":
        return cls(
            key=path_key(entry.path),
            path=entry.path,
            name=entry.path.name or str(entry.path),
            folder=str(entry.path.parent),
            last_opened=entry.last_opened,
            available=entry.available,
        )


class StartScreenView(Protocol):
    """Lo que el controlador necesita de la pantalla de inicio (la implementa ``StartView``)."""

    def show_items(self, items: Sequence[StartItem]) -> None:
        """Reemplaza la lista mostrada (vacía = estado vacío)."""

    def set_thumbnail(self, key: str, image: Image.Image | None) -> None:
        """Miniatura de la tarjeta ``key``; ``None`` si no hay (se mantiene el marcador)."""


# ---------------------------------------------------------------- utilidades de presentación (puras)
def fit_inside(size: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    """Tamaño de ``size`` reducido para caber en ``box``, con la misma proporción y sin ampliar."""
    width, height = size
    box_w, box_h = box
    if width < 1 or height < 1 or box_w < 1 or box_h < 1:
        return (1, 1)
    factor = min(1.0, box_w / width, box_h / height)
    return (max(1, round(width * factor)), max(1, round(height * factor)))


def shorten_middle(text: str, limit: int) -> str:
    """``text`` con «…» en el medio si pasa de ``limit`` caracteres (conserva el principio y la extensión)."""
    if limit < 1:
        return ""
    if len(text) <= limit:
        return text
    if limit <= 3:
        return text[:limit]
    keep = limit - 1
    tail = keep // 2
    head = keep - tail
    return text[:head] + "…" + text[len(text) - tail :]


def shorten_path(text: str, limit: int) -> str:
    """Ruta acortada por el principio («…\\carpeta\\sub») si pasa de ``limit`` caracteres."""
    if limit < 1:
        return ""
    if len(text) <= limit:
        return text
    if limit <= 1:
        return text[-limit:]
    return "…" + text[len(text) - (limit - 1) :]


class StartController:
    """Datos y carga en segundo plano de la pantalla de inicio. Sin Tkinter."""

    def __init__(
        self,
        recent_files: RecentFiles,
        thumbnails: ThumbnailService,
        *,
        open_path: Callable[[Path], None],
        open_dialog: Callable[[], None],
        runner: BackgroundTaskRunner | None = None,
    ) -> None:
        self._recent = recent_files
        self._thumbnails = thumbnails
        self._open_path = open_path
        self._open_dialog = open_dialog
        self._runner = runner or BackgroundTaskRunner()
        self._view: StartScreenView | None = None
        self._generation = 0
        self._items: tuple[StartItem, ...] = ()
        self._closed = False

    # ---- ciclo de vida ----
    def attach_view(self, view: StartScreenView) -> None:
        self._view = view

    def close(self) -> None:
        """Cierre de la aplicación: no se entrega nada más a la vista."""
        self._closed = True
        self._generation += 1
        self._runner.close()

    def process_pending(self) -> None:
        """Entrega a la vista lo que terminaron los hilos. Llamar periódicamente desde el hilo de la GUI."""
        if not self._closed:
            self._runner.drain()

    # ---- consulta ----
    @property
    def items(self) -> tuple[StartItem, ...]:
        """La última lista entregada a la vista."""
        return self._items

    # ---- acciones ----
    def refresh(self) -> None:
        """Vuelve a leer el historial y a pedir las miniaturas (en segundo plano)."""
        if self._closed:
            return
        self._generation += 1
        generation = self._generation

        def work() -> list[StartItem]:
            entries = self._recent.entries(include_missing=True)
            if entries:
                try:  # depura miniaturas de archivos que salieron del historial (las ausentes se conservan)
                    self._thumbnails.retain(entry.path for entry in entries)
                except Exception:  # noqa: BLE001 - la caché es un extra
                    logger.warning("No se pudo depurar la caché de miniaturas.", exc_info=True)
            return [StartItem.from_entry(entry) for entry in entries]

        def done(items: list[StartItem]) -> None:
            if generation != self._generation:
                return  # llegó tarde: ya hay un refresco más nuevo
            self._items = tuple(items)
            if not self._call_view("show_items", self._items):
                return
            self._load_thumbnails(generation, [item for item in items if item.available])

        def failed(exc: Exception) -> None:
            logger.warning("No se pudo leer el historial de recientes: %s", exc)
            if generation == self._generation:
                self._items = ()
                self._call_view("show_items", self._items)

        self._runner.submit(work, done, failed)

    def notify_opened(self, path: str | os.PathLike[str] | None = None) -> None:
        """Un archivo se abrió bien (y ya está en el historial): actualiza la lista."""
        self.refresh()

    def open_item(self, item: StartItem) -> bool:
        """Abre un reciente con el flujo existente. False si no está disponible (no se intenta)."""
        if not item.available:
            return False
        self._open_path(item.path)
        return True

    def open_dialog(self) -> None:
        """«Abrir imagen…»: el mismo comando del menú Archivo."""
        self._open_dialog()

    # ---- miniaturas ----
    def _load_thumbnails(self, generation: int, pending: list[StartItem]) -> None:
        """Pide la miniatura del primero de ``pending``; al llegar, encadena la siguiente."""
        if generation != self._generation or not pending:
            return
        item = pending.pop(0)

        def work() -> Image.Image | None:
            thumbnail = self._thumbnails.get(item.path)  # nunca lanza; None si no se pudo
            return thumbnail.load_image() if thumbnail is not None else None

        def deliver(image: Image.Image | None) -> None:
            if generation != self._generation:
                return
            self._call_view("set_thumbnail", item.key, image)
            self._load_thumbnails(generation, pending)

        def failed(exc: Exception) -> None:
            logger.info("Sin miniatura para %s: %s", item.path, exc)
            deliver(None)

        self._runner.submit(work, deliver, failed)

    def _call_view(self, method: str, *args: object) -> bool:
        """Llama a la vista sin dejar que un fallo suyo detenga el sondeo. False si no pudo."""
        if self._view is None:
            return False
        try:
            getattr(self._view, method)(*args)
            return True
        except Exception:  # noqa: BLE001 - la pantalla de inicio no debe tumbar la ventana
            logger.warning("La pantalla de inicio falló en %s.", method, exc_info=True)
            return False
