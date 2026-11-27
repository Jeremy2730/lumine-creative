"""core/layers.py

Responsabilidad:
    - Modelo PURO de capas de una imagen: ``Layer`` (nombre, imagen RGBA, visibilidad y los campos
      reservados ``kind``/``opacity``/``offset``/``locked``) y ``LayerStack`` (la lista ordenada, la
      capa activa y los eventos de cambio).
    - Validar todo lo que entra: tamaño igual al del lienzo, nombres, máximo de capas, ids existentes.

No conoce:
    - Tkinter, la GUI, el visor, el motor de Lumine ni RMBG. No compone ni genera miniaturas
      (``core/layer_compositor.py`` y ``core/layer_thumbnails.py``).

Notas:
    - Orden: ``layers[0]`` es la capa INFERIOR (como compone el modelo y como lo hace PhotoCraft);
      ``top_first()`` da el orden de una lista en pantalla.
    - ``Layer`` es INMUTABLE (``frozen=True``): cada cambio de propiedad (visibilidad, nombre,
      opacidad, posición, píxeles) crea una instancia nueva con ``dataclasses.replace`` y la pila
      sustituye a la anterior. Quien guarde un ``Layer`` tiene una FOTO de ese momento; para el
      estado vigente se vuelve a pedir por id (``stack.get(id)``). Así nadie puede cambiar desde
      fuera ``version``, ``visible``, ``image``..., y copiar la pila o duplicar una capa es seguro.
    - Las imágenes de las capas NO se modifican nunca en el sitio: para cambiar píxeles se
      sustituye el objeto con ``replace_pixels`` (sube ``version``). Por eso duplicar una capa o
      copiar la pila (``copy()``, superficial) comparte las imágenes sin copiar píxeles, y las
      cachés pueden fiarse de ``(id, version)``.

Contrato de propiedad de las imágenes (``add_layer``, ``replace_pixels``, ``from_image``):
    - PIL no permite imágenes de solo lectura, así que la protección es un contrato explícito
      (más ``check_integrity`` en pruebas/depuración).
    - Por omisión (``copy=False``) la pila TOMA la imagen sin copiarla: desde ese momento es
      propiedad de la pila (y de las capas que la comparten) y NADIE la modifica en el sitio:
      ni quien la entregó, ni el compositor, ni el visor, ni las herramientas. Lo mismo vale para
      cualquier ``layer.image`` que se lea y para lo que devuelva ``compose``.
    - ``copy=False`` es correcto cuando la imagen es NUEVA (la devolvió una operación, que por
      contrato ``ImageOperation.apply`` no muta su entrada) o cuando es una imagen que el
      programa ya trata como inmutable y de la que no se va a pedir un buffer de trabajo (la imagen
      del documento ``snapshot.image`` o un ``PreviewResult.image``: así la capa «Original» no
      duplica en memoria la imagen del documento).
    - ``copy=True`` hace falta si quien la entrega SIGUE teniéndola y puede modificarla después
      (un búfer de trabajo, algo sobre lo que se dibuja o se reutiliza entre llamadas) o la
      comparte con algo que la modifica en el sitio. Cuesta una copia de la imagen (~4·W·H bytes).
    - Una imagen que no es RGBA se convierte (se crea una nueva): en ese caso ``copy`` no añade
      otra copia y el original de quien llama no queda compartido.
    - ``replace_pixels`` rechaza entregar el MISMO objeto que ya tiene la capa con ``copy=False``:
      sería la señal de «la modifiqué en el sitio», que rompe a los duplicados que la comparten.
      Con ``copy=True`` o con una imagen nueva sí se acepta.
    - Comprobación de integridad (solo pruebas/depuración): con ``debug_integrity=True`` (o la
      variable de entorno ``LUMINE_DEBUG_LAYERS=1``) la pila guarda una huella de cada imagen al
      entrar y ``check_integrity()`` devuelve los ids de las capas cuyos píxeles ya no coinciden.
      Desactivada por omisión: no hay ningún hash en la ruta normal (ni al componer).
    - Una capa nueva sin imagen es transparente y del tamaño del lienzo. Toda capa es RGBA.
    - Los ids no se reutilizan nunca dentro de una pila.
    - Solo la pila cambia a las capas; quien la usa recibe ``LayerEvent`` por ``subscribe``. Un
      suscriptor que falla se registra y no interrumpe a los demás ni deja la pila a medias.

Alcance de esta primera versión (decisión del proyecto):
    - La pila vive en memoria mientras el documento está abierto. NO se guarda en disco: no hay
      persistencia entre reinicios de Lumine.
    - Las capas NO se guardan en PNG/JPEG: al guardar, Lumine escribe la imagen aplanada (la que
      se confirma con OK en Remove).
    - ``opacity``, ``offset``, ``locked`` y ``kind`` existen para no migrar el modelo después; la
      interfaz de esta versión no los cambia.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from enum import Enum

from PIL import Image

logger = logging.getLogger(__name__)

__all__ = [
    "BASE_LAYER_NAME",
    "MAX_LAYERS",
    "MAX_NAME_LENGTH",
    "NEW_LAYER_PREFIX",
    "RESULT_LAYER_NAME",
    "Layer",
    "LayerError",
    "LayerEvent",
    "LayerEventKind",
    "LayerKind",
    "LayerStack",
]

MAX_LAYERS = 8  # cada capa es una imagen RGBA completa (~4·W·H bytes si sus píxeles no se comparten)
MAX_NAME_LENGTH = 60
BASE_LAYER_NAME = "Original"
RESULT_LAYER_NAME = "Sin fondo"
NEW_LAYER_PREFIX = "Capa"
_COPY_SUFFIX = "copia"


class LayerError(ValueError):
    """Operación de capas no válida (id inexistente, nombre vacío, tamaño distinto, límite...)."""


class LayerKind(str, Enum):
    IMAGE = "image"  # única en esta versión; las futuras (ajuste, texto...) se añadirían aquí


class LayerEventKind(str, Enum):
    ADDED = "added"
    REMOVED = "removed"
    MOVED = "moved"
    VISIBILITY = "visibility"
    RENAMED = "renamed"
    OPACITY = "opacity"
    OFFSET = "offset"
    ACTIVE = "active"
    PIXELS = "pixels"


@dataclass(frozen=True)
class LayerEvent:
    kind: LayerEventKind
    layer_id: int


@dataclass(frozen=True)
class Layer:
    """Una capa: valor inmutable. Los cambios los hace ``LayerStack`` creando una instancia nueva."""

    id: int
    name: str
    image: Image.Image  # RGBA, del tamaño del lienzo; nunca se modifica en el sitio
    visible: bool = True
    kind: LayerKind = LayerKind.IMAGE
    opacity: float = 1.0  # reservado: 0..1
    offset: tuple[int, int] = (0, 0)  # reservado: posición de la esquina superior izquierda
    locked: bool = False  # reservado
    version: int = 0  # sube con cada cambio de píxeles: clave de las cachés

    def __post_init__(self) -> None:
        _check_opacity(self.opacity)
        _check_offset(self.offset)


class LayerStack:
    """Capas de un lienzo, de la inferior a la superior, con una capa activa."""

    def __init__(
        self,
        canvas_size: tuple[int, int],
        *,
        max_layers: int = MAX_LAYERS,
        debug_integrity: bool | None = None,
    ) -> None:
        width, height = canvas_size
        if not (_is_int(width) and _is_int(height)) or width < 1 or height < 1:
            raise LayerError(f"Tamaño de lienzo no válido: {canvas_size!r}.")
        if not _is_int(max_layers) or max_layers < 1:
            raise LayerError(f"Máximo de capas no válido: {max_layers!r}.")
        self._canvas = (width, height)
        self._max = max_layers
        self._layers: list[Layer] = []
        self._active: int | None = None
        self._base: int | None = None
        self._next_id = 1
        self._listeners: list[Callable[[LayerEvent], None]] = []
        self._debug = (
            os.environ.get("LUMINE_DEBUG_LAYERS") == "1" if debug_integrity is None else bool(debug_integrity)
        )
        self._digests: dict[int, bytes] = {}  # solo con ``debug_integrity``

    @classmethod
    def from_image(
        cls, image: Image.Image, name: str = BASE_LAYER_NAME, *, copy: bool = False, **kwargs
    ) -> "LayerStack":
        """Pila de una sola capa (activa) con ``image``: la «Original» del documento.
        Ver el contrato de propiedad (``copy``) en el docstring del módulo."""
        stack = cls(image.size, **kwargs)
        layer = stack.add_layer(image, name, copy=copy)
        stack._base = layer.id
        return stack

    # ---------------------------------------------------------------- consulta
    @property
    def canvas_size(self) -> tuple[int, int]:
        return self._canvas

    @property
    def max_layers(self) -> int:
        return self._max

    @property
    def layers(self) -> tuple[Layer, ...]:
        """De la capa inferior a la superior."""
        return tuple(self._layers)

    def top_first(self) -> tuple[Layer, ...]:
        """Orden de una lista en pantalla: la capa superior primero."""
        return tuple(reversed(self._layers))

    def __len__(self) -> int:
        return len(self._layers)

    def __iter__(self) -> Iterator[Layer]:
        return iter(tuple(self._layers))

    def __contains__(self, layer_id: object) -> bool:
        return any(layer.id == layer_id for layer in self._layers)

    @property
    def active_id(self) -> int | None:
        return self._active

    @property
    def active(self) -> Layer | None:
        return self._find(self._active) if self._active is not None else None

    @property
    def base_id(self) -> int | None:
        """Id de la capa «Original» (la de ``from_image``) si todavía existe."""
        return self._base

    def get(self, layer_id: int) -> Layer:
        return self._require(layer_id)

    def index_of(self, layer_id: int) -> int:
        """Posición desde abajo (0 = inferior)."""
        self._require(layer_id)
        return next(i for i, layer in enumerate(self._layers) if layer.id == layer_id)

    @property
    def is_full(self) -> bool:
        return len(self._layers) >= self._max

    def render_key(self) -> tuple:
        """Identifica el aspecto compuesto: cambia si y solo si puede cambiar la composición.

        Renombrar o cambiar la capa activa NO la cambian.
        """
        return tuple(
            (layer.id, layer.version, layer.visible, layer.opacity, layer.offset) for layer in self._layers
        )

    def signature(self) -> tuple:
        """Firma de TODO lo que el usuario puede cambiar en la pila: ids, nombres, visibilidad,
        opacidad, posición, versión de los píxeles y orden. NO incluye la capa activa: seleccionar
        otra capa no es una modificación. Dos firmas iguales = misma pila a efectos de «cambios»
        (crear y luego eliminar, o ocultar y volver a mostrar, vuelven a la firma inicial)."""
        return tuple(
            (layer.id, layer.name, layer.visible, layer.opacity, layer.offset, layer.version)
            for layer in self._layers
        )

    def unique_name(self, wanted: str) -> str:
        """``wanted`` si está libre; si no, ``wanted 2``, ``wanted 3``..."""
        names = {layer.name for layer in self._layers}
        if wanted not in names:
            return wanted
        n = 2
        while True:
            suffix = f" {n}"
            candidate = wanted[: MAX_NAME_LENGTH - len(suffix)] + suffix
            if candidate not in names:
                return candidate
            n += 1

    # ---------------------------------------------------------------- suscripción
    def subscribe(self, listener: Callable[[LayerEvent], None]) -> Callable[[], None]:
        """Avisa de cada cambio. Devuelve la función que da de baja al suscriptor."""
        self._listeners.append(listener)

        def unsubscribe() -> None:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

        return unsubscribe

    # ---------------------------------------------------------------- mutaciones
    def add_layer(
        self,
        image: Image.Image | None = None,
        name: str | None = None,
        *,
        above: int | None = None,
        visible: bool = True,
        activate: bool = True,
        copy: bool = False,
    ) -> Layer:
        """Añade una capa. Sin ``image`` es transparente. Va encima de ``above`` (por omisión, de la
        activa; sin activa, arriba del todo).

        ``image``: la pila la toma sin copiarla (``copy=False``); con ``copy=True`` guarda una copia
        propia. Cuándo usar cada una: ver el contrato de propiedad en el docstring del módulo."""
        if self.is_full:
            raise LayerError(f"No se admiten más de {self._max} capas.")
        pixels = self._prepare_image(image, copy=copy)
        if above is None:
            above = self._active
        position = self.index_of(above) + 1 if above is not None else len(self._layers)
        if name is None:
            name = self.unique_name(self._next_default_name())
        else:
            name = self._clean_name(name)
        layer = Layer(id=self._next_id, name=name, image=pixels, visible=bool(visible))
        self._next_id += 1
        self._layers.insert(position, layer)
        self._track(layer)
        self._emit(LayerEventKind.ADDED, layer.id)
        if activate:
            self.set_active(layer.id)
        elif self._active is None:
            self.set_active(layer.id)
        return layer

    def duplicate(self, layer_id: int | None = None) -> Layer:
        """Copia de la capa (por omisión la activa) justo encima de ella. Comparte la imagen
        (no se copian píxeles: nunca se modifican en el sitio). La copia queda activa."""
        source = self._require(self._active if layer_id is None else layer_id)
        if self.is_full:
            raise LayerError(f"No se admiten más de {self._max} capas.")
        base = source.name[: MAX_NAME_LENGTH - len(_COPY_SUFFIX) - 1] + f" {_COPY_SUFFIX}"
        duplicate = replace(source, id=self._next_id, name=self.unique_name(base), version=0)
        self._next_id += 1
        self._layers.insert(self.index_of(source.id) + 1, duplicate)
        if source.id in self._digests:  # misma imagen: misma huella
            self._digests[duplicate.id] = self._digests[source.id]
        self._emit(LayerEventKind.ADDED, duplicate.id)
        self.set_active(duplicate.id)
        return duplicate

    def remove(self, layer_id: int | None = None) -> None:
        """Elimina una capa (por omisión la activa). Nunca la última."""
        target = self._require(self._active if layer_id is None else layer_id)
        if len(self._layers) <= 1:
            raise LayerError("No se puede eliminar la única capa.")
        index = self.index_of(target.id)
        del self._layers[index]
        self._digests.pop(target.id, None)
        if self._base == target.id:
            self._base = None
        successor: Layer | None = None
        if self._active == target.id:  # pasa a la vecina de abajo; si era la inferior, a la nueva inferior
            successor = self._layers[max(index - 1, 0)]
            self._active = successor.id  # el estado es coherente en cada evento
        self._emit(LayerEventKind.REMOVED, target.id)
        if successor is not None:
            self._emit(LayerEventKind.ACTIVE, successor.id)

    def move(self, layer_id: int, delta: int) -> bool:
        """Sube (``delta`` > 0) o baja (< 0) una capa. Se detiene en los extremos. ``True`` si se movió."""
        layer = self._require(layer_id)
        if not _is_int(delta):
            raise LayerError(f"Desplazamiento no válido: {delta!r}.")
        index = self.index_of(layer_id)
        target = min(max(index + delta, 0), len(self._layers) - 1)
        if target == index:
            return False
        del self._layers[index]
        self._layers.insert(target, layer)
        self._emit(LayerEventKind.MOVED, layer_id)
        return True

    def set_visible(self, layer_id: int, visible: bool) -> bool:
        layer = self._require(layer_id)
        if layer.visible == bool(visible):
            return False
        self._update(layer, visible=bool(visible))
        self._emit(LayerEventKind.VISIBILITY, layer_id)
        return True

    def rename(self, layer_id: int, name: str) -> bool:
        layer = self._require(layer_id)
        cleaned = self._clean_name(name)
        if layer.name == cleaned:
            return False
        self._update(layer, name=cleaned)
        self._emit(LayerEventKind.RENAMED, layer_id)
        return True

    def set_opacity(self, layer_id: int, opacity: float) -> bool:
        """Opacidad 0..1 (reservada: la interfaz de esta versión no la cambia)."""
        layer = self._require(layer_id)
        _check_opacity(opacity)
        if layer.opacity == opacity:
            return False
        self._update(layer, opacity=float(opacity))
        self._emit(LayerEventKind.OPACITY, layer_id)
        return True

    def set_offset(self, layer_id: int, offset: tuple[int, int]) -> bool:
        """Posición de la esquina superior izquierda (reservada: sin interfaz en esta versión)."""
        layer = self._require(layer_id)
        _check_offset(offset)
        offset = (offset[0], offset[1])
        if layer.offset == offset:
            return False
        self._update(layer, offset=offset)
        self._emit(LayerEventKind.OFFSET, layer_id)
        return True

    def set_active(self, layer_id: int) -> bool:
        self._require(layer_id)
        if self._active == layer_id:
            return False
        self._active = layer_id
        self._emit(LayerEventKind.ACTIVE, layer_id)
        return True

    def replace_pixels(self, layer_id: int, image: Image.Image, *, copy: bool = False) -> None:
        """Sustituye la imagen de la capa (la anterior no se modifica). Sube ``version``.

        ``copy=False``: la pila toma ``image`` sin copiarla (debe ser un objeto NUEVO o inmutable
        para el resto del programa). ``copy=True``: guarda una copia propia (úsese si quien llama
        sigue teniendo la imagen y puede modificarla). Pasar el mismo objeto que ya tiene la capa
        con ``copy=False`` se rechaza: equivaldría a haberlo modificado en el sitio."""
        layer = self._require(layer_id)
        if image is layer.image and not copy:
            raise LayerError(
                "Es la misma imagen que ya tiene la capa: entregue una imagen nueva o use copy=True "
                "(las imágenes de las capas no se modifican en el sitio)."
            )
        pixels = self._prepare_image(image, copy=copy)
        updated = self._update(layer, image=pixels, version=layer.version + 1)
        self._track(updated)
        self._emit(LayerEventKind.PIXELS, layer_id)

    def copy(self) -> "LayerStack":
        """Copia independiente y SUPERFICIAL: mismos ids, capa activa y «Original»; las capas (valores
        inmutables) y sus imágenes se comparten sin copiar píxeles; sin suscriptores."""
        clone = LayerStack(self._canvas, max_layers=self._max, debug_integrity=self._debug)
        clone._layers = list(self._layers)
        clone._active = self._active
        clone._base = self._base
        clone._next_id = self._next_id
        clone._digests = dict(self._digests)
        return clone

    # ---------------------------------------------------------------- integridad (solo pruebas / depuración)
    @property
    def debug_integrity(self) -> bool:
        return self._debug

    def check_integrity(self) -> tuple[int, ...]:
        """Ids de las capas (de abajo arriba) cuyos píxeles ya no coinciden con los que entraron.

        Solo disponible con ``debug_integrity``: calcula un hash completo de cada capa, no apto
        para la ruta normal. Sin él lanza ``LayerError`` (devolver «nada roto» sería engañoso)."""
        if not self._debug:
            raise LayerError("La comprobación de integridad está desactivada (debug_integrity=False).")
        return tuple(
            layer.id
            for layer in self._layers
            if self._digests.get(layer.id) != _digest(layer.image)
        )

    # ---------------------------------------------------------------- internos
    def _find(self, layer_id: int | None) -> Layer | None:
        for layer in self._layers:
            if layer.id == layer_id:
                return layer
        return None

    def _require(self, layer_id: int | None) -> Layer:
        layer = self._find(layer_id)
        if layer is None:
            raise LayerError(f"No existe la capa {layer_id!r}.")
        return layer

    def _update(self, layer: Layer, **changes) -> Layer:
        """Sustituye ``layer`` en la pila por una copia con ``changes`` (``Layer`` es inmutable)."""
        updated = replace(layer, **changes)
        self._layers[self._layers.index(layer)] = updated
        return updated

    def _track(self, layer: Layer) -> None:
        if self._debug:
            self._digests[layer.id] = _digest(layer.image)

    def _prepare_image(self, image: Image.Image | None, *, copy: bool = False) -> Image.Image:
        if image is None:
            return Image.new("RGBA", self._canvas, (0, 0, 0, 0))
        if not isinstance(image, Image.Image):
            raise LayerError("La capa necesita una imagen de PIL.")
        if image.size != self._canvas:
            raise LayerError(
                f"La imagen ({image.width}×{image.height}) no tiene el tamaño del lienzo "
                f"({self._canvas[0]}×{self._canvas[1]})."
            )
        if image.mode != "RGBA":
            return image.convert("RGBA")  # ya es un objeto nuevo: no hace falta otra copia
        return image.copy() if copy else image

    @staticmethod
    def _clean_name(name: str) -> str:
        if not isinstance(name, str):
            raise LayerError("El nombre de la capa debe ser texto.")
        cleaned = " ".join(name.split())
        if not cleaned:
            raise LayerError("El nombre de la capa no puede estar vacío.")
        if len(cleaned) > MAX_NAME_LENGTH:
            raise LayerError(f"El nombre no puede pasar de {MAX_NAME_LENGTH} caracteres.")
        return cleaned

    def _next_default_name(self) -> str:
        pattern = re.compile(rf"^{re.escape(NEW_LAYER_PREFIX)} (\d+)$")
        highest = 0
        for layer in self._layers:
            match = pattern.match(layer.name)
            if match:
                highest = max(highest, int(match.group(1)))
        return f"{NEW_LAYER_PREFIX} {highest + 1}"

    def _emit(self, kind: LayerEventKind, layer_id: int) -> None:
        event = LayerEvent(kind, layer_id)
        for listener in tuple(self._listeners):
            try:
                listener(event)
            except Exception:  # noqa: BLE001 - un suscriptor no debe romper la pila
                logger.exception("Un suscriptor de la pila de capas falló en %s.", kind.value)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _digest(image: Image.Image) -> bytes:
    """Huella completa de los píxeles. Solo para ``check_integrity`` (coste alto)."""
    hasher = hashlib.blake2b(digest_size=16)
    hasher.update(f"{image.mode}{image.size}".encode())
    hasher.update(image.tobytes())
    return hasher.digest()


def _check_opacity(opacity: object) -> None:
    if isinstance(opacity, bool) or not isinstance(opacity, (int, float)) or not math.isfinite(opacity):
        raise LayerError(f"Opacidad no válida: {opacity!r}.")
    if not 0.0 <= opacity <= 1.0:
        raise LayerError(f"La opacidad debe estar entre 0 y 1 (recibido {opacity!r}).")


def _check_offset(offset: object) -> None:
    if not (isinstance(offset, tuple) and len(offset) == 2 and all(_is_int(v) for v in offset)):
        raise LayerError(f"Posición no válida: {offset!r}.")
