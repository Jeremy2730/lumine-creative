"""gui/viewport_renderer.py

Responsabilidad:
    - Producir los PÍXELES que muestra el visor para un estado de
      ``ViewportModel``: recorta y escala solo la parte visible de la
      imagen y devuelve el resultado junto con el punto del viewport donde
      debe pintarse.
    - Evitar trabajo repetido: conserva niveles reducidos de la imagen
      (construidos solo cuando hacen falta y reutilizados) y recuerda el
      último resultado, de modo que cambiar el tamaño de la ventana o
      redibujar sin cambios no vuelve a reducir la imagen original.

No conoce:
    - tkinter ni customtkinter, eventos, controladores, el motor de
      procesamiento ni la ventana.
    - Geometría propia: qué parte se ve y dónde se pinta se lo pregunta
      siempre a ``ViewportModel.visible_area()``; aquí no se calcula zoom,
      posición, centrado ni límites.

Notas:
    - Nunca modifica la imagen que recibe: solo la lee. Todo lo que
      devuelve es una imagen NUEVA; el zoom, el paneo y el redimensionado
      son transformaciones de visualización.
    - Niveles reducidos: con zoom < 1 se dibuja desde un nivel
      ``Image.reduce(2**k)`` elegido para que la escala restante quede en
      (0,5; 1]. Cada nivel se construye una sola vez por imagen (a partir
      del nivel ya construido más cercano, si lo hay) y se descarta al
      cambiar de imagen. Con zoom ≥ 1 se dibuja desde la imagen original,
      recortando primero la zona visible, así el coste no depende del
      tamaño de la imagen.
    - Los niveles y los remuestreos de Pillow componen con el alfa
      premultiplicado: reducir no inventa halos en los bordes
      semitransparentes.
    - Política de remuestreo (aislada en ``_resample_for`` para revisarla
      cuando exista zoom interactivo): LANCZOS al reducir, BICUBIC al
      ampliar (suave, como se veía hasta ahora) y copia exacta de píxeles
      al 100 % sobre coordenadas enteras.
    - Tablero de transparencia (``set_checkerboard``, desactivado por
      omisión: el visor principal no cambia): se compone SOLO sobre el recorte
      visible, ya remuestreado, y siempre produce una imagen NUEVA y opaca;
      la imagen de origen y los niveles reducidos no se tocan, así que el
      tablero nunca llega a los píxeles del documento ni al guardado. Si el
      recorte no tiene transparencia real (todo opaco) se devuelve tal cual.
      Las celdas tienen un tamaño constante en pantalla (no crecen con el
      zoom) y el patrón se ancla a la posición de la imagen en el viewport,
      de modo que acompaña al paneo. Las dos tonalidades son neutras.
    - Contenido que cambia EN SITIO (invalidación, ``invalidate``): ``set_image`` con la misma
      instancia no invalida nada, así que quien modifica los píxeles de la imagen que se muestra
      debe avisar con ``invalidate(region)`` (rectángulo ``(x0, y0, x1, y1)`` en píxeles de la
      imagen, extremo exclusivo, como ``Image.crop``) o ``invalidate()`` (global, región
      desconocida). Cada invalidación efectiva descarta el último resultado y sube
      ``content_revision``; el siguiente ``render`` lee los píxeles nuevos. Una invalidación sin
      efecto real (rectángulo vacío o fuera de la imagen, o de otra imagen) no hace nada y
      devuelve ``False``. A zoom < 1 el nivel reducido que se usa queda al día así: el
      rectángulo se acumula por nivel y se aplica SOLO cuando ese nivel se necesita (varias
      invalidaciones antes de un render cuestan una sola actualización), recalculando solo la
      región afectada con la misma reducción (``reduce`` por bloques alineados, sobre el nivel
      padre ya actualizado) que construyó el nivel, de modo que el resultado es idéntico al de
      reconstruirlo entero. Si la región es mayor que la mitad de la imagen o el nivel no
      concuerda con su padre, se rehace el nivel entero: la corrección va antes que la
      velocidad. No hay copias de imagen completa: la actualización parcial solo reserva el
      parche.
    - Un solo hilo: el renderizado ocurre en el hilo de la interfaz y no
      introduce concurrencia. Las optimizaciones de render más agresivas
      (baja calidad durante la interacción, niveles en segundo plano) se
      dejan para una fase posterior.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image

from gui.viewport import ViewportModel

__all__ = ["RenderedView", "ViewportRenderer", "CHECKER_CELL_PX", "CHECKER_LIGHT", "CHECKER_DARK"]

CHECKER_CELL_PX = 8  # lado de cada cuadrado del tablero, en píxeles de pantalla
CHECKER_LIGHT = (242, 242, 242, 255)
CHECKER_DARK = (204, 204, 204, 255)

_INTEGER_TOLERANCE = 1e-6  # para decidir si un recorte cae en coordenadas enteras
_PARTIAL_MAX_FRACTION = 0.5  # una región mayor que esta fracción de la imagen se invalida entera

Region = tuple[int, int, int, int]  # (x0, y0, x1, y1), extremo exclusivo, en píxeles de la imagen


@dataclass(frozen=True)
class RenderedView:
    """Píxeles listos para mostrar y su esquina superior izquierda en el viewport."""

    image: Image.Image
    x: int
    y: int


def _parse_region(region) -> tuple[float, float, float, float]:
    """Valida que ``region`` sea ``(x0, y0, x1, y1)`` (4 números finitos, ``x1 >= x0``, ``y1 >= y0``).

    Una región mal formada es un error de quien llama, no «sin cambios»: lanza ``ValueError``.
    """
    try:
        values = tuple(region)
    except TypeError:
        raise ValueError(f"region debe ser (x0, y0, x1, y1), recibido {region!r}.") from None
    if len(values) != 4 or any(
        isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in values
    ):
        raise ValueError(f"region debe ser (x0, y0, x1, y1) con números finitos, recibido {region!r}.")
    if values[2] < values[0] or values[3] < values[1]:
        raise ValueError(f"region invertida {region!r}: se esperaba x1 >= x0 e y1 >= y0.")
    return values


def _clip_region(values, width: int, height: int) -> Region | None:
    """Enteros (redondeo HACIA FUERA) acotados a la imagen; ``None`` si queda vacía.

    La vacuidad se decide con los valores ORIGINALES: un rectángulo sin área (un punto, una línea) es
    «sin cambios» aunque el redondeo hacia fuera le diera un píxel.
    """
    if values[2] <= values[0] or values[3] <= values[1]:
        return None
    x0, y0 = max(0, math.floor(values[0])), max(0, math.floor(values[1]))
    x1, y1 = min(width, math.ceil(values[2])), min(height, math.ceil(values[3]))
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def _union(a: Region | None, b: Region) -> Region:
    if a is None:
        return b
    return min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])


def _resample_for(zoom: float) -> Image.Resampling:
    return Image.Resampling.LANCZOS if zoom < 1.0 else Image.Resampling.BICUBIC


class ViewportRenderer:
    """Convierte (imagen + ``ViewportModel``) en píxeles. No guarda geometría."""

    def __init__(self) -> None:
        self._source: Image.Image | None = None
        self._levels: dict[int, Image.Image] = {}
        self._level_parent: dict[int, int] = {}  # factor -> factor del nivel del que se derivó
        self._dirty: dict[int, Region] = {}  # factor -> región (píxeles de la imagen) pendiente de aplicar
        self._revision = 0
        self._last_key: tuple | None = None
        self._last_view: RenderedView | None = None
        self._checker = False
        self._checker_cell = CHECKER_CELL_PX
        self._pattern: tuple[tuple[int, int, int], Image.Image] | None = None

    @property
    def checkerboard(self) -> bool:
        return self._checker

    def set_checkerboard(self, enabled: bool, cell: int = CHECKER_CELL_PX) -> None:
        """Activa o desactiva el tablero tras las zonas transparentes (solo visual)."""
        if isinstance(cell, bool) or not isinstance(cell, int) or cell < 1:
            raise ValueError(f"cell debe ser un entero positivo, recibido {cell!r}.")
        if (bool(enabled), cell) == (self._checker, self._checker_cell):
            return
        self._checker, self._checker_cell = bool(enabled), cell
        self._last_key = None  # lo ya renderizado ya no vale
        self._last_view = None

    @property
    def source(self) -> Image.Image | None:
        return self._source

    @property
    def level_factors(self) -> tuple[int, ...]:
        """Factores de reducción construidos hasta ahora (1 = la imagen original)."""
        return tuple(sorted(self._levels))

    @property
    def content_revision(self) -> int:
        """Sube con cada cambio efectivo de lo que se dibuja: otra imagen o una invalidación."""
        return self._revision

    def set_image(self, image: Image.Image) -> None:
        """Establece la imagen a dibujar. La misma imagen no invalida nada (ver ``invalidate``); otra, sí."""
        if image is self._source:
            return
        self._source = image
        self._drop_derived()

    def invalidate(self, region: Region | None = None, *, image: Image.Image | None = None) -> bool:
        """Avisa de que los píxeles de la imagen mostrada cambiaron EN SITIO.

        ``region``: rectángulo ``(x0, y0, x1, y1)`` (extremo exclusivo, píxeles de la imagen; los
        decimales se redondean hacia fuera y se acota a la imagen) o ``None`` si no se conoce
        (invalidación global). ``image``: la imagen que cambió; si no es la que se muestra ahora
        (aviso tardío de otra imagen) se ignora. Devuelve ``True`` si hubo un cambio efectivo
        (el siguiente ``render`` reflejará los píxeles nuevos) y ``False`` si no había nada que
        hacer: sin imagen, otra imagen, o región vacía / fuera de la imagen. No copia la imagen.
        """
        values = _parse_region(region) if region is not None else None  # mal formada: falla siempre
        source = self._source
        if source is None or (image is not None and image is not source):
            return False
        if values is not None:
            rect = _clip_region(values, source.width, source.height)
            if rect is None:
                return False  # fuera de la imagen o vacía: nada cambió de lo que se ve
            area = (rect[2] - rect[0]) * (rect[3] - rect[1])
            if area <= _PARTIAL_MAX_FRACTION * source.width * source.height:
                for factor in self._levels:
                    if factor > 1:
                        self._dirty[factor] = _union(self._dirty.get(factor), rect)
                self._forget_last()
                self._revision += 1
                return True
        self._drop_derived()  # global, o región demasiado grande para compensar el parcheo
        return True

    def render(self, model: ViewportModel) -> RenderedView | None:
        """Píxeles del estado actual del modelo; ``None`` si no hay imagen o nada que pintar."""
        source = self._source
        if source is None:
            return None
        if model.image_size != (float(source.width), float(source.height)):
            raise ValueError(
                f"El modelo describe una imagen de {model.image_size} y el renderizador "
                f"tiene una de {source.size}."
            )
        area = model.visible_area()
        if area is None:
            return None
        phase = self._checker_phase(model, area) if self._checker else None
        key = (area, model.zoom, phase)
        if key == self._last_key and self._last_view is not None:
            return self._last_view  # nada cambió: no se vuelve a renderizar

        x0, y0, x1, y1 = area.destination
        size = (x1 - x0, y1 - y0)
        level = self._level(self._level_factor(model.zoom))
        scale_x, scale_y = level.width / source.width, level.height / source.height
        box = self._clamped_box(
            (
                area.source[0] * scale_x,
                area.source[1] * scale_y,
                area.source[2] * scale_x,
                area.source[3] * scale_y,
            ),
            level.size,
        )
        pixels = self._pixels(level, box, size, model.zoom)
        if phase is not None:
            pixels = self._over_checkerboard(pixels, phase)
        view = RenderedView(image=pixels, x=x0, y=y0)
        self._last_key, self._last_view = key, view
        return view

    # ------------------------------------------------------------ internos
    def _level_factor(self, zoom: float) -> int:
        """Mayor potencia de 2 con zoom·factor ≤ 1 (1 si zoom ≥ 1), sin bajar de 1 px."""
        if zoom >= 1.0 or self._source is None:
            return 1
        factor = 2 ** int(math.floor(math.log2(1.0 / zoom)))
        smallest = min(self._source.size)
        while factor > 1 and smallest // factor < 1:
            factor //= 2
        return max(1, factor)

    def _forget_last(self) -> None:
        self._last_key = None
        self._last_view = None

    def _drop_derived(self) -> None:
        """Descarta niveles, regiones pendientes y último resultado (otra imagen / invalidación global)."""
        self._levels = {1: self._source} if self._source is not None else {}
        self._level_parent = {}
        self._dirty = {}
        self._forget_last()
        self._revision += 1

    def _level(self, factor: int) -> Image.Image:
        level = self._levels.get(factor)
        if level is None:
            base_factor = max(f for f in self._levels if f < factor)  # el 1 siempre existe
            parent = self._level(base_factor)  # el padre, ya al día
            level = parent.reduce(factor // base_factor)
            self._levels[factor] = level
            self._level_parent[factor] = base_factor
            self._dirty.pop(factor, None)
            return level
        if factor in self._dirty:
            level = self._refresh_level(factor, level)
        return level

    def _refresh_level(self, factor: int, level: Image.Image) -> Image.Image:
        """Aplica la región pendiente de un nivel: solo se recalcula esa región (alineada a bloques)."""
        rect = self._dirty.pop(factor)
        base = self._level_parent[factor]
        parent = self._level(base)  # primero el padre: de él se vuelve a derivar
        step = factor // base
        expected = (-(-parent.width // step), -(-parent.height // step))
        if level.size != expected or level.mode != parent.mode:
            level = parent.reduce(step)  # no concuerda con su padre: se rehace entero
            self._levels[factor] = level
            return level
        # región de la imagen -> píxeles del padre (cada uno cubre ``base`` píxeles) -> alineada a bloques de
        # ``step`` (los extremos derecho/inferior pueden ser el borde del padre, que no es múltiplo)
        x0, y0 = rect[0] // base // step * step, rect[1] // base // step * step
        x1 = min(_ceil_div(_ceil_div(rect[2], base), step) * step, parent.width)
        y1 = min(_ceil_div(_ceil_div(rect[3], base), step) * step, parent.height)
        patch = parent.crop((x0, y0, x1, y1)).reduce(step)  # recorta ANTES: no convierte la imagen entera
        level.paste(patch, (x0 // step, y0 // step))
        return level

    def _checker_phase(self, model: ViewportModel, area) -> tuple[int, int]:
        """Desfase del patrón: el tablero queda anclado a la imagen, no a la pantalla."""
        period = 2 * self._checker_cell
        x0, y0 = area.destination[0], area.destination[1]
        return (x0 - round(model.position[0])) % period, (y0 - round(model.position[1])) % period

    def _over_checkerboard(self, pixels: Image.Image, phase: tuple[int, int]) -> Image.Image:
        """``pixels`` sobre el tablero (imagen nueva, opaca). Sin transparencia real, tal cual."""
        if pixels.mode not in ("RGBA", "LA", "PA") and "transparency" not in pixels.info:
            return pixels
        rgba = pixels if pixels.mode == "RGBA" else pixels.convert("RGBA")
        if rgba.getchannel("A").getextrema()[0] >= 255:
            return pixels  # todo opaco: nada que mostrar detrás
        width, height = rgba.size
        base = self._pattern_base(width, height)
        pattern = base.crop((phase[0], phase[1], phase[0] + width, phase[1] + height))
        return Image.alpha_composite(pattern, rgba).convert("RGB")

    def _pattern_base(self, width: int, height: int) -> Image.Image:
        """Tablero que cubre ``width × height`` más un periodo (para recortar con cualquier desfase)."""
        cell = self._checker_cell
        key = (width, height, cell)
        if self._pattern is not None and self._pattern[0] == key:
            return self._pattern[1]
        period = 2 * cell
        tile = Image.new("RGBA", (period, period), CHECKER_LIGHT)
        tile.paste(CHECKER_DARK, (0, 0, cell, cell))
        tile.paste(CHECKER_DARK, (cell, cell, period, period))
        row = Image.new("RGBA", (width + period, period))
        for x in range(0, width + period, period):
            row.paste(tile, (x, 0))
        base = Image.new("RGBA", (width + period, height + period))
        for y in range(0, height + period, period):
            base.paste(row, (0, y))
        self._pattern = (key, base)
        return base

    @staticmethod
    def _clamped_box(
        box: tuple[float, float, float, float], size: tuple[int, int]
    ) -> tuple[float, float, float, float]:
        """Acota el recorte a la imagen (por errores de coma flotante) y evita áreas vacías."""
        width, height = size
        x0 = min(max(box[0], 0.0), width - 1e-6)
        y0 = min(max(box[1], 0.0), height - 1e-6)
        x1 = min(max(box[2], x0 + 1e-6), float(width))
        y1 = min(max(box[3], y0 + 1e-6), float(height))
        return x0, y0, x1, y1

    @staticmethod
    def _pixels(
        level: Image.Image,
        box: tuple[float, float, float, float],
        size: tuple[int, int],
        zoom: float,
    ) -> Image.Image:
        rounded = tuple(round(v) for v in box)
        exact = (
            math.isclose(zoom, 1.0, rel_tol=1e-12)
            and all(abs(v - r) <= _INTEGER_TOLERANCE for v, r in zip(box, rounded))
            and (rounded[2] - rounded[0], rounded[3] - rounded[1]) == size
        )
        if exact:  # 100 % sobre coordenadas enteras: copia exacta de píxeles
            return level.crop(rounded)
        return level.resize(size, _resample_for(zoom), box=box)
