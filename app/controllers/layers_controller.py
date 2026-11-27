"""app/controllers/layers_controller.py

Responsabilidad:
    - Orquestar una ``LayerStack``: recibir las acciones del panel (seleccionar, ocultar/mostrar,
      renombrar, subir/bajar, nueva capa vacía, duplicar, eliminar, añadir el resultado «Sin
      fondo») y, tras cada cambio, entregar (a) las filas del panel a la vista y (b) la imagen
      compuesta a quien la muestre (``composite_sink``).
    - Decidir qué acciones están disponibles en cada momento (``LayerActions``).

No conoce:
    - Tkinter ni widgets: la vista implementa ``LayersView``. Tampoco conoce el visor, Remove, el
      motor ni RMBG: la imagen compuesta sale por ``composite_sink`` y la integración decide qué
      hace con ella (p. ej. ``RemoveView.show_image``).

Notas:
    - Todo ocurre en el hilo de la GUI. Una llamada a la vista o al ``composite_sink`` que falla se
      registra y no interrumpe al controlador ni deja la pila a medias.
    - Las acciones devuelven ``True`` si cambiaron algo y ``False`` si no procedían (deshabilitado,
      id inexistente, nombre vacío, límite de capas, última capa...). No lanzan por eso.
    - ``set_enabled(False)`` (p. ej. mientras RMBG trabaja) bloquea todas las acciones y se lo
      comunica a la vista.
    - La imagen compuesta solo se recalcula cuando cambia el aspecto (``LayerStack.render_key``, caché
      en ``composite()``) y solo se entrega al sink tras un cambio visual (alta, baja, orden,
      visibilidad, píxeles) o con ``publish()``: renombrar o cambiar de capa activa no tocan el visor.
    - Las miniaturas se piden por capa a ``LayerThumbnails`` (caché por ``(id, version)``).
    - ``add_result_layer`` entrega la imagen a la pila SIN copiarla (``copy=False``): el resultado de
      RMBG es una imagen nueva que nadie más modificará (contrato de propiedad en core/layers.py).
    - ``add_result_layer`` aplica la regla del proyecto: el resultado entra como capa nueva
      encima de «Original», «Original» se oculta y la nueva queda activa, en un solo repintado.
    - Alcance (primera versión): la pila vive mientras el documento está abierto; no se guarda en
      disco ni las capas van a PNG/JPEG (ver core/layers.py).
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Protocol

from PIL import Image

from core.layer_compositor import compose
from core.layer_thumbnails import LayerThumbnails
from core.layers import RESULT_LAYER_NAME, LayerError, LayerEvent, LayerEventKind, LayerStack

logger = logging.getLogger(__name__)

__all__ = ["LayerActions", "LayerRow", "LayersController", "LayersView"]

_VISUAL_EVENTS = frozenset(
    {
        LayerEventKind.ADDED,
        LayerEventKind.REMOVED,
        LayerEventKind.MOVED,
        LayerEventKind.VISIBILITY,
        LayerEventKind.OPACITY,
        LayerEventKind.OFFSET,
        LayerEventKind.PIXELS,
    }
)


@dataclass(frozen=True)
class LayerRow:
    """Una fila del panel, lista para pintar (la primera es la capa superior)."""

    id: int
    name: str
    visible: bool
    active: bool
    thumbnail: Image.Image  # RGB sobre tablero (ver LayerThumbnails)


@dataclass(frozen=True)
class LayerActions:
    """Qué acciones están disponibles ahora."""

    enabled: bool = True
    can_new: bool = False
    can_duplicate: bool = False
    can_delete: bool = False
    can_move_up: bool = False
    can_move_down: bool = False


class LayersView(Protocol):
    """Lo que el controlador necesita del panel (lo implementa ``LayersPanel`` o un doble de pruebas)."""

    def show_layers(self, rows: Sequence[LayerRow], actions: LayerActions) -> None:
        """Pinta la lista completa (vacía = estado «Sin capas») y el estado de las acciones."""


class LayersController:
    """Sin Tkinter. Una instancia por pila."""

    def __init__(
        self,
        stack: LayerStack,
        *,
        composite_sink: Callable[[Image.Image], None] | None = None,
        thumbnails: LayerThumbnails | None = None,
    ) -> None:
        self._stack = stack
        self._sink = composite_sink
        self._thumbs = thumbnails or LayerThumbnails()
        self._view: LayersView | None = None
        self._enabled = True
        self._closed = False
        self._batch = 0
        self._pending: set[LayerEventKind] = set()
        self._composite: Image.Image | None = None
        self._composite_key: tuple | None = None
        self._unsubscribe = stack.subscribe(self._on_event)

    # ---------------------------------------------------------------- consulta
    @property
    def stack(self) -> LayerStack:
        return self._stack

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def actions(self) -> LayerActions:
        stack = self._stack
        active = stack.active
        if not self._enabled or active is None:
            return LayerActions(enabled=self._enabled, can_new=self._enabled and not stack.is_full)
        index = stack.index_of(active.id)
        return LayerActions(
            enabled=True,
            can_new=not stack.is_full,
            can_duplicate=not stack.is_full,
            can_delete=len(stack) > 1,
            can_move_up=index < len(stack) - 1,
            can_move_down=index > 0,
        )

    def rows(self) -> tuple[LayerRow, ...]:
        """Filas de la lista, la capa superior primero."""
        active = self._stack.active_id
        return tuple(
            LayerRow(
                id=layer.id,
                name=layer.name,
                visible=layer.visible,
                active=layer.id == active,
                thumbnail=self._thumbs.get(layer),
            )
            for layer in self._stack.top_first()
        )

    def composite(self) -> Image.Image:
        """Imagen compuesta actual (calculada solo si cambió el aspecto)."""
        key = self._stack.render_key()
        if self._composite is None or key != self._composite_key:
            self._composite = compose(self._stack)
            self._composite_key = key
        return self._composite

    # ---------------------------------------------------------------- ciclo de vida
    def attach_view(self, view: LayersView) -> None:
        """Conecta el panel y le entrega el estado actual."""
        if self._closed:
            return
        self._view = view
        self._push_view()

    def set_composite_sink(self, sink: Callable[[Image.Image], None] | None) -> None:
        self._sink = sink

    def publish(self) -> None:
        """Entrega ahora la imagen compuesta actual al sink (p. ej. al abrir Remove)."""
        self._deliver_composite()

    def set_enabled(self, enabled: bool) -> None:
        """Habilita o bloquea todas las acciones (p. ej. mientras RMBG procesa)."""
        if self._closed or self._enabled == bool(enabled):
            return
        self._enabled = bool(enabled)
        self._push_view()

    def close(self) -> None:
        """Deja de escuchar la pila y de llamar a la vista y al sink. Idempotente."""
        if self._closed:
            return
        self._closed = True
        self._unsubscribe()
        self._view = None
        self._sink = None
        self._thumbs.clear()

    # ---------------------------------------------------------------- acciones
    def select(self, layer_id: int) -> bool:
        return self._act(lambda: self._stack.set_active(layer_id))

    def set_visible(self, layer_id: int, visible: bool) -> bool:
        return self._act(lambda: self._stack.set_visible(layer_id, visible))

    def toggle_visible(self, layer_id: int) -> bool:
        return self._act(lambda: self._stack.set_visible(layer_id, not self._stack.get(layer_id).visible))

    def rename(self, layer_id: int, name: str) -> bool:
        """Un nombre vacío o demasiado largo se rechaza (la vista vuelve a pintar el anterior)."""
        changed = self._act(lambda: self._stack.rename(layer_id, name))
        if not changed:
            self._push_view()  # restablece el texto que la vista pudo dejar a medias
        return changed

    def move_up(self) -> bool:
        return self._move(+1)

    def move_down(self) -> bool:
        return self._move(-1)

    def new_layer(self) -> bool:
        """Capa vacía y transparente encima de la activa; queda activa."""
        return self._act(lambda: self._stack.add_layer() and True)

    def duplicate(self) -> bool:
        """Copia de la capa activa justo encima; queda activa."""
        return self._act(lambda: self._stack.duplicate() and True)

    def delete(self) -> bool:
        """Elimina la capa activa (nunca la última)."""
        return self._act(lambda: self._stack.remove() or True)

    def add_result_layer(self, image: Image.Image, name: str = RESULT_LAYER_NAME) -> bool:
        """Resultado de «Quitar fondo»: capa nueva encima de «Original», que se oculta; la nueva queda
        activa. Todo en un solo repintado. ``False`` si no cabe (tamaño distinto, límite de capas)."""

        def apply() -> bool:
            base = self._stack.base_id
            with self._batched():
                layer = self._stack.add_layer(image, name, above=base, activate=True)
                if base is not None:
                    self._stack.set_visible(base, False)
            return layer is not None

        return self._act(apply)

    # ---------------------------------------------------------------- internos
    def _move(self, delta: int) -> bool:
        def apply() -> bool:
            active = self._stack.active_id
            return active is not None and self._stack.move(active, delta)

        return self._act(apply)

    def _act(self, operation: Callable[[], bool | None]) -> bool:
        if self._closed or not self._enabled:
            return False
        try:
            with self._batched():  # una acción = un repintado, aunque la pila emita varios eventos
                return bool(operation())
        except LayerError as exc:
            logger.info("Acción de capas rechazada: %s", exc)
            return False

    @contextmanager
    def _batched(self):
        """Agrupa varios cambios de la pila en un solo repintado."""
        self._batch += 1
        try:
            yield
        finally:
            self._batch -= 1
            if self._batch == 0 and self._pending:
                self._flush()

    def _on_event(self, event: LayerEvent) -> None:
        if self._closed:
            return
        self._pending.add(event.kind)
        if self._batch == 0:
            self._flush()

    def _flush(self) -> None:
        kinds, self._pending = self._pending, set()
        if kinds & _VISUAL_EVENTS:
            self._deliver_composite()
        self._push_view()

    def _deliver_composite(self) -> None:
        sink = self._sink
        if sink is None:
            return
        image = self.composite()
        try:
            sink(image)
        except Exception:  # noqa: BLE001 - el visor no debe dejar la pila a medias
            logger.warning("El destino de la imagen compuesta falló.", exc_info=True)

    def _push_view(self) -> None:
        view = self._view
        if view is None:
            return
        try:
            self._thumbs.retain(layer.id for layer in self._stack.layers)
            view.show_layers(self.rows(), self.actions)
        except Exception:  # noqa: BLE001 - un fallo del panel no debe tumbar la ventana
            logger.warning("El panel de capas falló al pintar.", exc_info=True)
