"""core/layer_thumbnails.py

Responsabilidad:
    - ``LayerThumbnails``: miniatura de cada capa lista para mostrar (RGB: la capa reducida sobre
      un tablero de transparencia), con una caché por ``(id, version)`` de la capa.
    - ``fit_inside``: tamaño que cabe en un recuadro conservando la proporción, sin ampliar.

No conoce:
    - Tkinter ni CustomTkinter: devuelve imágenes PIL; envolverlas en ``CTkImage`` es de la vista.

Notas:
    - La clave es ``(id, version)``: ocultar, renombrar, mover o cambiar de capa activa NO
      regeneran nada; solo ``replace_pixels`` (que sube ``version``). Las imágenes de las capas
      no se modifican en el sitio (ver core/layers.py), así que la clave es fiable.
    - Una capa duplicada comparte imagen pero tiene otro id: genera su propia miniatura.
    - Caché acotada: al pasar de ``max_entries`` se descartan las más antiguas. ``retain`` descarta
      las de capas que ya no existen.
    - No es thread-safe: úsese desde el hilo de la GUI (como el resto de los controladores).
    - Los colores y el tamaño de celda del tablero son los del visor (gui/viewport_renderer.py),
      repetidos aquí porque ``core`` no puede depender de ``gui``.
"""
from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable

from PIL import Image

from core.layers import Layer

__all__ = ["LayerThumbnails", "THUMB_SIZE", "fit_inside"]

THUMB_SIZE = 40
_CHECKER_CELL = 5
_CHECKER_LIGHT = (242, 242, 242)
_CHECKER_DARK = (204, 204, 204)


def fit_inside(size: tuple[int, int], box: tuple[int, int]) -> tuple[int, int]:
    """``size`` reducido para caber en ``box``, con la misma proporción y sin ampliar."""
    width, height = size
    box_w, box_h = box
    if width < 1 or height < 1 or box_w < 1 or box_h < 1:
        return (1, 1)
    factor = min(1.0, box_w / width, box_h / height)
    return (max(1, round(width * factor)), max(1, round(height * factor)))


class LayerThumbnails:
    def __init__(self, size: int = THUMB_SIZE, *, max_entries: int = 64) -> None:
        if isinstance(size, bool) or not isinstance(size, int) or size < 4:
            raise ValueError(f"size debe ser un entero de al menos 4 (recibido {size!r}).")
        if isinstance(max_entries, bool) or not isinstance(max_entries, int) or max_entries < 1:
            raise ValueError(f"max_entries debe ser un entero positivo (recibido {max_entries!r}).")
        self._size = size
        self._max = max_entries
        self._cache: OrderedDict[tuple[int, int], Image.Image] = OrderedDict()
        self.generated = 0  # cuántas se han generado de verdad (para pruebas y mediciones)

    @property
    def size(self) -> int:
        return self._size

    def __len__(self) -> int:
        return len(self._cache)

    def get(self, layer: Layer) -> Image.Image:
        """Miniatura RGB de ``layer`` (de la caché si su contenido no cambió)."""
        key = (layer.id, layer.version)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached
        # Solo una miniatura por capa: las versiones anteriores ya no sirven.
        for stale in [k for k in self._cache if k[0] == layer.id]:
            del self._cache[stale]
        thumb = self._build(layer.image)
        self.generated += 1
        self._cache[key] = thumb
        while len(self._cache) > self._max:
            self._cache.popitem(last=False)
        return thumb

    def retain(self, layer_ids: Iterable[int]) -> None:
        """Descarta las miniaturas de capas que ya no existen."""
        keep = set(layer_ids)
        for key in [k for k in self._cache if k[0] not in keep]:
            del self._cache[key]

    def clear(self) -> None:
        self._cache.clear()

    # ------------------------------------------------------------ interno
    def _build(self, image: Image.Image) -> Image.Image:
        size = fit_inside(image.size, (self._size, self._size))
        small = image.resize(size, Image.Resampling.BILINEAR, reducing_gap=2.0)
        board = _checkerboard(size)
        board.paste(small, (0, 0), small)  # el alfa de la capa decide cuánto tablero se ve
        return board


def _checkerboard(size: tuple[int, int]) -> Image.Image:
    width, height = size
    board = Image.new("RGB", size, _CHECKER_LIGHT)
    pixels = board.load()
    for y in range(height):
        for x in range(width):
            if ((x // _CHECKER_CELL) + (y // _CHECKER_CELL)) % 2:
                pixels[x, y] = _CHECKER_DARK
    return board
