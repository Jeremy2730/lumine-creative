"""tools/remove/controller.py

Responsabilidad:
    - Ciclo de vida de UNA sesión de trabajo de Remove: abrirla, ejecutar RMBG
      cuando el usuario lo pide, mostrar el resultado como VISTA PREVIA, y
      terminarla con OK (confirmar en el documento principal) o Cancelar
      (descartar). Gobierna el estado de la sesión (``RemoveState``) y qué
      acciones ofrece en cada momento.
    - Ser quien recibe el estado, el "ocupado" y el progreso de la tarea
      (hace de ``sink`` de ``DesignController.run_preview``) y los reenvía a su
      ventana SOLO mientras exista, de modo que un evento tardío nunca toca
      widgets destruidos.

No conoce:
    - tkinter ni CustomTkinter (la vista es ``RemoveView``; ver workspace.py), ni
      rembg (usa el pipeline existente a través de ``DesignController``).

Notas:
    - Abrir NO procesa y NO toca el documento principal: solo lee su imagen para
      mostrarla. El resultado de RMBG se calcula con ``preview`` (sin confirmar) y
      vive aquí como ``PreviewResult`` hasta que se pulsa OK o se descarta.
    - Botones: «Quitar fondo» (``run``), «Cancelar» (``cancel``) y «OK» (``ok``).
      No hay «Salir». La X de la ventana principal de Lumine (y «Salir» del menú, ``MainWindow._on_close``)
      la gobierna ``request_close`` mientras Remove está abierto, y NO cierra Lumine: sin cambios
      pendientes equivale a Cancelar; con un resultado sin confirmar pide antes una confirmación
      (``has_pending_changes``).
    - Con RMBG trabajando, Cancelar y la X NO hacen nada salvo ``RemoveView.alert()`` (el
      sonido de advertencia del sistema): ni cancelan, ni cierran, ni cambian el estado, ni
      escriben ningún mensaje. La inferencia de ONNX no se puede interrumpir y la sesión
      sigue hasta que termina (COMPLETED o ERROR).
    - OK solo existe con un resultado terminado (COMPLETED): usa
      ``DesignController.commit_preview`` (motor: ``commit``; rechaza un resultado
      obsoleto), el documento principal se actualiza por el mecanismo de siempre y
      la sesión se cierra. Si confirmar falla, la sesión NO se cierra: queda en ERROR
      con el documento intacto.
    - Cancelar (sin tarea en curso): descarta el resultado (si lo hay) y cierra la
      sesión; el documento principal no cambia. Con RMBG trabajando no hace nada (ver arriba).
    - Estados: READY → PROCESSING → COMPLETED | ERROR; desde
      ERROR se puede volver a procesar; CLOSED es final. Los
      permisos del visor los da ``InteractionState`` (ámbito TOOL); los de los
      botones, este estado (``can_run``/``can_ok``/``can_cancel``).
    - Mensajes de estado: los de la tarea llegan como eventos de progreso y aquí
      se traducen a texto (``show_progress``). La barra de la ventana es
      indeterminada mientras se procesa: la inferencia no informa de su avance y
      las fracciones por etapa son provisionales, así que no se muestra ningún
      porcentaje.
    - Una instancia = una sesión: tras CLOSED no se reutiliza. Todo ocurre en el
      hilo principal (los callbacks llegan por ``drain()``).
    - CAPAS (sin Tk; la ventana todavía no las muestra): al abrir se crea una pila con la capa
      «Original» (``LayerStack.from_image``: comparte la imagen del documento, que no se
      modifica; si no es RGBA se convierte a una imagen nueva, sin más copias) y un
      ``LayersController`` cuyo ``composite_sink`` es ``show_image`` de la ventana (el visor
      que Remove ya tiene). El resultado de RMBG entra como capa «Sin fondo» encima de
      «Original», que se oculta; la nueva queda activa. La pila vive solo mientras dura la
      sesión (sin persistencia) y se libera al cerrar.
    - ``can_ok`` (OK): COMPLETED con resultado Y al menos una capa VISIBLE (con opacidad > 0) en la
      pila. OK confirma lo que se ve, no el resultado de RMBG: con «Original» visible y «Sin fondo»
      oculta se confirma el original; con ambas, su composición; con todas ocultas no hay nada que
      confirmar y OK se deshabilita. El resultado de RMBG solo aporta la sesión (``base_revision`` y
      operación para ``commit_preview``), no el bitmap. Se mira la estructura de la pila, NO la
      identidad de la imagen compuesta (el compositor puede devolver un objeto nuevo aunque lo visible
      no cambie). Límite conocido: una capa visible pero totalmente transparente (p. ej. una capa
      nueva vacía como única visible) cuenta como contenido: la condición es estructural, no compara píxeles.
    - OK confirma la COMPOSICIÓN actual con el mismo ``commit_preview`` (mismo ``base_revision`` y
      operación aplicada que el resultado de RMBG).
    - ``has_layer_changes``: indicador independiente de ``has_pending_changes`` (que sigue siendo
      ``can_ok``) y de ``DocumentState.has_unsaved_changes``: la pila difiere de la que había al abrir
      (crear, duplicar, eliminar, renombrar, ocultar/mostrar, ordenar). Seleccionar no cuenta.
      La X pide confirmación si hay un resultado sin confirmar O cambios de capas.
    - MÁSCARA (M1; sin efecto visible): al llegar un resultado de RMBG correcto, la sesión crea y POSEE una
      ``MaskDocument`` (``mask``): alfa del resultado de RMBG sobre el RGB del documento original. Nada la usa
      todavía: no se compone, no sustituye los píxeles de «Sin fondo», no cambia OK ni Cancelar. Ciclo de vida:
      no existe al abrir ni procesando ni en ERROR; se crea UNA vez, justo antes de pasar a COMPLETED; se suelta
      al cerrar (OK, Cancelar, X, ``close``) y cuando un OK falla (el resultado ya no se ofrece). Si crearla
      falla (resultado sin alfa, tamaños distintos, memoria...), la sesión NO falla: se registra el error y
      sigue sin máscara (``mask`` es ``None``), exactamente como antes de M1; la capa «Sin fondo» y OK no
      dependen de ella. Decisión pendiente para M2: qué hacer entonces (ver el informe de M1).
      Semántica del alfa original (para M2, sin implementar aquí): ``MaskDocument`` toma solo el RGB del
      original e ignora su alfa propio. Cuando se componga desde la máscara, el alfa efectivo deberá
      combinarse con el del original ANTES de entregarlo a la máscara (propuesta: mínimo), sin tocar ``masks.py``.
"""
from __future__ import annotations

import logging
from dataclasses import replace
from enum import Enum
from typing import Any, Callable, Protocol

import numpy as np
from PIL import Image

from app.controllers.design_controller import DesignController, StatusLevel
from app.controllers.layers_controller import LayersController
from app.interaction import Action, InteractionState, Scope
from core.exceptions import DesignToolError
from core.layers import RESULT_LAYER_NAME, LayerError, LayerEventKind, LayerStack
from core.models import PreviewResult
from core.progress import ProgressEvent
from tools.remove.masks import MaskDocument

logger = logging.getLogger(__name__)

__all__ = ["RemoveController", "RemoveState", "RemoveView", "TOOL_NAME"]

TOOL_NAME = "remove_background"  # clave en el ToolRegistry y en TOOL_POLICIES


class RemoveState(str, Enum):
    READY = "ready"
    PROCESSING = "processing"
    COMPLETED = "completed"
    ERROR = "error"
    CLOSED = "closed"


class RemoveView(Protocol):
    """Lo que la sesión necesita de su vista (``RemoveWorkspace`` o un doble de pruebas)."""

    def show_image(self, image: Image.Image, *, keep_view: bool) -> None: ...

    def show_status(self, message: str, level: StatusLevel) -> None: ...

    def set_busy(self, busy: bool) -> None: ...

    def state_changed(self) -> None:
        """El estado o los permisos cambiaron: la ventana vuelve a leerlos."""

    def alert(self) -> None:
        """Aviso sonoro del sistema (sin diálogo ni texto): se pidió algo que ahora no se puede hacer."""

    def close(self) -> None:
        """Destruye la ventana (se llama una sola vez)."""


_MSG_READY = "Remove listo. Pulsa «Quitar fondo» para procesar la imagen."
_MSG_DONE = "Procesamiento completado. Pulsa OK para aplicar el resultado o Cancelar para descartarlo."
_MSG_ERROR = "Error durante el procesamiento. Puedes volver a intentarlo o pulsar Cancelar."
_MSG_COMMIT_ERROR = "No se pudo aplicar el resultado."
_MSG_LAYERS_UNAVAILABLE = "No se pudo preparar la imagen para Remove."
_MSG_LAYERS_FULL = "Elimina una capa para poder quitar el fondo (máximo de capas alcanzado)."
_MSG_RESULT_AS_LAYER = "No se pudo añadir el resultado como capa."

# Texto de estado por etapa de RMBG; el resto de etapas muestra el mensaje que ellas mismas informan.
_STAGE_MESSAGES = {"Imagen": "Preparando imagen…", "Inferencia": "Eliminando fondo…"}


class RemoveController:
    def __init__(self, design: DesignController) -> None:
        self._design = design
        self._state = RemoveState.READY
        self._view: RemoveView | None = None
        self._original: Image.Image | None = None
        self._result: PreviewResult | None = None
        self._opened = False
        self._last_progress_text: str | None = None
        self._layers: LayersController | None = None
        self._layers_baseline: tuple | None = None  # firma de la pila al abrir
        self._base_auto_hidden: int | None = None  # id de «Original» mientras siga oculta por la aplicación
        self._result_image: Image.Image | None = None  # píxeles del resultado dentro de la pila
        self._unsubscribe_layers: Callable[[], None] = lambda: None
        self._last_can_ok = False
        self._mask: MaskDocument | None = None  # propiedad de la sesión; ver «MÁSCARA» en el docstring

    # ---- consulta ----
    @property
    def state(self) -> RemoveState:
        return self._state

    @property
    def result(self) -> PreviewResult | None:
        """Resultado sin aplicar (solo en COMPLETED). Descartarlo lo deja en ``None``."""
        return self._result

    @property
    def can_run(self) -> bool:
        return self._opened and self._state in (
            RemoveState.READY,
            RemoveState.ERROR,
        )

    @property
    def can_ok(self) -> bool:
        """OK solo con una sesión terminada (resultado de RMBG), sin tarea en curso, y con alguna capa VISIBLE:
        se confirma la composición visible, no exclusivamente el resultado de RMBG."""
        return (
            self._opened
            and self._state is RemoveState.COMPLETED
            and self._result is not None
            and self._has_visible_layer()
        )

    @property
    def mask(self) -> MaskDocument | None:
        """Máscara de la sesión: solo existe con un resultado de RMBG correcto (COMPLETED) y mientras la sesión
        siga abierta. ``None`` antes, en ERROR, tras cerrar o si no se pudo crear. Aún no se usa para componer."""
        return self._mask

    @property
    def layers(self) -> LayersController | None:
        """Controlador de las capas de la sesión (``None`` antes de abrir y tras cerrar)."""
        return self._layers

    @property
    def has_layer_changes(self) -> bool:
        """La pila de capas difiere de la del momento de abrir (sin contar la capa activa)."""
        layers = self._layers
        return layers is not None and layers.stack.signature() != self._layers_baseline

    @property
    def has_pending_changes(self) -> bool:
        """Hay un resultado de ESTA sesión sin confirmar ni descartar.

        Es el mismo criterio que habilita «OK» (``can_ok``): no se mantiene ninguna
        bandera paralela. Un resultado ya confirmado con OK cierra la sesión y vive en
        el documento, no aquí; abrir Remove de nuevo es otra sesión, sin resultado.
        Procesar en curso, un error o un resultado ya descartado no cuentan.
        """
        return self.can_ok

    @property
    def can_cancel(self) -> bool:
        if not self._opened or self._state is RemoveState.CLOSED:
            return False
        return True  # también procesando: el botón sigue activo y pulsarlo solo avisa con un sonido

    @property
    def interaction(self) -> InteractionState:
        """Estado central: la ventana lo observa para saber cuándo releer los permisos del visor."""
        return self._design.interaction

    def can_interact(self, action: Action) -> bool:
        """Permiso de navegación del visor de Remove (ámbito TOOL de ``InteractionState``)."""
        return self._design.interaction.can(action, Scope.TOOL)

    # ---- apertura ----
    def open(self) -> bool:
        """Abre el espacio de trabajo. No procesa ni toca el documento. ``False`` si no se puede."""
        if self._opened or self._state is RemoveState.CLOSED:
            return False
        snapshot = self._design.current_snapshot()
        if snapshot is None:
            self._design.warn("⚠️ Primero abre una imagen.")
            return False
        if not self._design.can(Action.OPEN_TOOL):
            self._design.warn("⏳ Espera a que termine el proceso actual.")
            return False
        if not self._design.interaction.enter_workspace(TOOL_NAME):
            return False
        try:  # la capa «Original» comparte la imagen del documento (no se copia ni se modifica)
            stack = LayerStack.from_image(snapshot.image)
        except Exception:  # noqa: BLE001 - sin pila no hay sesión: Lumine queda libre
            logger.exception("No se pudo crear la pila de capas de Remove")
            self._design.interaction.leave_workspace()
            self._design.warn(_MSG_LAYERS_UNAVAILABLE)
            return False
        self._original = snapshot.image  # solo lectura: ni el visor ni preview la modifican
        self._layers = LayersController(stack, composite_sink=self._show_composite)
        self._layers_baseline = stack.signature()
        self._unsubscribe_layers = stack.subscribe(self._on_layer_event)
        self._opened = True
        return True

    def attach_view(self, view: RemoveView) -> None:
        """Conecta la ventana y le entrega la imagen original sin procesar."""
        if self._state is RemoveState.CLOSED or self._original is None:
            return
        self._view = view
        view.show_image(self._original, keep_view=False)
        view.show_status(_MSG_READY, StatusLevel.INFO)
        view.state_changed()

    # ---- acciones del usuario ----
    def run(self) -> bool:
        """«Quitar fondo»: lanza RMBG (vista previa, sin confirmar). ``False`` si no procede."""
        if not self.can_run:
            return False
        if self._layers is not None and self._layers.stack.is_full:
            self._status(_MSG_LAYERS_FULL, StatusLevel.WARNING)  # el resultado no tendría dónde entrar
            return False
        previous = self._state
        self._last_progress_text = None
        self._set(RemoveState.PROCESSING)
        accepted = self._design.run_preview(
            TOOL_NAME, on_success=self._on_result, on_error=self._on_error, sink=self
        )
        if not accepted:  # ocupado o sin imagen: la sesión sigue como estaba
            self._set(previous)
        return accepted

    def ok(self) -> bool:
        """«OK»: confirma el resultado en el documento principal y cierra. ``False`` si no procede o falla."""
        if not self.can_ok:
            return False
        result = self._result
        assert result is not None and self._layers is not None
        try:
            # Se confirma lo que se ve: la composición de las capas visibles (con solo «Sin fondo» visible
            # es el propio resultado; con solo «Original» visible, el original).
            final = replace(result, image=self._layers.composite())
            snapshot = self._design.commit_preview(final, TOOL_NAME)
        except Exception as exc:  # noqa: BLE001 - se registra y se informa; el documento queda intacto
            logger.exception("No se pudo confirmar el resultado de Remove")
            self._commit_failed(exc)
            return False
        if snapshot is None:  # se estaba procesando algo: no se confirma
            return False
        self._close()
        return True

    def cancel(self) -> None:
        """«Cancelar»: descarta y vuelve a Lumine. Con RMBG trabajando solo suena el aviso del sistema."""
        if not self.can_cancel:
            return
        if self._state is RemoveState.PROCESSING:
            self._alert()
            return
        self._result = None
        self._close()

    def request_close(self, confirm_discard: Callable[[], bool]) -> bool:
        """La X de la ventana de Remove. ``False`` solo si el usuario decide «Seguir editando».

        Sin cambios pendientes cierra directamente, como Cancelar y sin preguntar. Con un
        resultado sin confirmar llama a ``confirm_discard`` (la ventana muestra el diálogo y
        devuelve ``True`` para «Descartar cambios y cerrar»). Descartar es exactamente
        ``cancel()``: no toca el documento, así que lo ya confirmado con OK nunca se pierde.
        Con RMBG trabajando no se cierra (``False``) y solo suena el aviso del sistema: ni
        pregunta ni escribe nada, y el procesamiento sigue.
        """
        if self._state is RemoveState.CLOSED:
            return True
        if self._state is RemoveState.PROCESSING:
            self._alert()
            return False
        if (self.has_pending_changes or self.has_layer_changes) and not confirm_discard():
            return False
        self.cancel()  # el estado pudo cambiar mientras se preguntaba: cancel() lo comprueba
        return True

    def close(self) -> None:
        """Cierre incondicional (aborto por un fallo al construir la vista). Idempotente."""
        self._close()

    # ---- sink de la tarea (lo llama DesignController en el hilo principal) ----
    def show_status(self, message: str, level: StatusLevel) -> None:
        self._status(message, level)

    def show_progress(self, event: ProgressEvent) -> None:
        """Etapa de RMBG → texto de estado (sin repetir el mismo mensaje)."""
        text = _STAGE_MESSAGES.get(event.stage, event.message)
        if text != self._last_progress_text:
            self._last_progress_text = text
            self._status(text, StatusLevel.INFO)

    def set_busy(self, busy: bool) -> None:
        if self._view is not None:
            self._view.set_busy(busy)

    # ---- resultado de la tarea ----
    def _on_result(self, preview: Any) -> None:
        if self._state is RemoveState.CLOSED:
            return
        layers = self._layers
        if layers is None:  # no debería ocurrir: la pila existe mientras la sesión está abierta
            self._set(RemoveState.ERROR)
            self._status(_MSG_RESULT_AS_LAYER, StatusLevel.ERROR)
            return
        layers.set_enabled(True)  # estaba bloqueada mientras RMBG trabajaba
        # El resultado entra como capa «Sin fondo» (Original se oculta, la nueva queda activa) y la
        # composición llega a la ventana por el sink: un solo repintado del visor.
        base_id = layers.stack.base_id
        base_was_visible = base_id is not None and layers.stack.get(base_id).visible
        if not layers.add_result_layer(preview.image, RESULT_LAYER_NAME) or layers.stack.active is None:
            self._set(RemoveState.ERROR)
            self._status(_MSG_RESULT_AS_LAYER, StatusLevel.ERROR)
            return
        self._result = preview
        # Solo es «ocultada por la aplicación» si estaba visible antes y la inserción la dejó oculta;
        # si el usuario ya la había ocultado, es decisión suya. Si luego toca su ojo, se anula.
        hidden_now = base_id is not None and not layers.stack.get(base_id).visible
        self._base_auto_hidden = base_id if base_was_visible and hidden_now else None
        self._result_image = layers.stack.active.image  # puede ser una conversión de ``preview.image``
        self._create_mask(preview)  # nunca falla ni cambia el resultado visible (ver ``_create_mask``)
        self._set(RemoveState.COMPLETED)
        self._status(_MSG_DONE, StatusLevel.SUCCESS)

    def _on_error(self, exc: Exception) -> None:
        # DesignController ya registró el error (log); aquí solo se refleja en la sesión.
        if self._state is RemoveState.CLOSED:
            return
        self._release_mask()
        self._set(RemoveState.ERROR)
        self._status(_MSG_ERROR, StatusLevel.ERROR)

    # ---- máscara ----
    def _create_mask(self, preview: Any) -> None:
        """Crea la máscara de la sesión a partir de un resultado de RMBG ya aceptado. No lanza nunca.

        Una sola vez por sesión-resultado: si ya hay máscara (callback repetido) no se crea otra. Memoria: el
        alfa se extrae del resultado (copia temporal que se libera al volver) y ``MaskDocument`` guarda su propia
        copia del alfa y del RGB del original (la independencia es parte de su contrato, no se comparte con el
        documento ni con las capas); aquí no se conserva ninguna referencia a los arrays temporales.
        """
        if self._mask is not None:
            logger.warning("Resultado repetido en Remove: ya hay una máscara, no se crea otra")
            return
        original = self._original
        if original is None:  # no debería ocurrir: la sesión abierta conserva el original
            logger.error("Remove: sin imagen original para crear la máscara")
            return
        try:
            image = preview.image
            if "A" not in image.getbands():
                raise ValueError(f"el resultado de RMBG no tiene canal alfa (modo {image.mode})")
            alpha = np.asarray(image.getchannel("A"))
            self._mask = MaskDocument.from_alpha(original, alpha)
        except Exception:  # noqa: BLE001 - la máscara aún no es visible: Remove sigue funcionando sin ella
            self._mask = None
            logger.exception("No se pudo crear la máscara de Remove; la sesión continúa sin ella")

    def _release_mask(self) -> None:
        self._mask = None

    # ---- internos ----
    def _commit_failed(self, exc: Exception) -> None:
        message = exc.display_message(_MSG_COMMIT_ERROR) if isinstance(exc, DesignToolError) else _MSG_COMMIT_ERROR
        self._result = None  # un resultado que no se pudo aplicar no se vuelve a ofrecer
        self._release_mask()
        self._discard_result_layers()  # retira solo el resultado y entrega al visor la composición real
        self._set(RemoveState.ERROR)
        self._status(message, StatusLevel.ERROR)

    def _alert(self) -> None:
        if self._view is not None:
            self._view.alert()

    def _close(self) -> None:
        if self._state is RemoveState.CLOSED:
            return
        view, self._view = self._view, None  # desde aquí ningún evento llega a la ventana
        self._state = RemoveState.CLOSED
        self._result = None
        self._original = None
        self._release_mask()
        self._release_layers()  # la memoria de la sesión (capas, resultado) se libera al cerrar
        try:
            if view is not None:
                view.close()
        except Exception:  # noqa: BLE001 - cerrar debe devolver SIEMPRE el control a Lumine
            logger.exception("Falló el cierre de la ventana de Remove")
        finally:
            self._design.interaction.leave_workspace()

    def _set(self, state: RemoveState) -> None:
        self._state = state
        if self._layers is not None:  # con RMBG trabajando el panel de capas no se puede tocar
            self._layers.set_enabled(state is not RemoveState.PROCESSING)
        self._last_can_ok = self.can_ok
        self._changed()

    # ---- capas ----
    def _show_composite(self, image: Image.Image) -> None:
        """``composite_sink`` de la pila: la composición va al visor que la ventana ya tiene."""
        if self._view is not None:
            self._view.show_image(image, keep_view=True)

    def _has_visible_layer(self) -> bool:
        """Hay al menos una capa visible (y con opacidad) que componer: algo que confirmar."""
        layers = self._layers
        if layers is None:
            return False
        return any(layer.visible and layer.opacity > 0 for layer in layers.stack.layers)

    def _on_layer_event(self, _event) -> None:
        """Un cambio en la pila: OK se habilita o deshabilita al instante (solo si cambió de verdad)."""
        if _event.kind is LayerEventKind.VISIBILITY and _event.layer_id == self._base_auto_hidden:
            self._base_auto_hidden = None  # el usuario decidió sobre «Original»: ya no es cosa de la aplicación
        if self._state is not RemoveState.COMPLETED:
            return
        can_ok = self.can_ok
        if can_ok != self._last_can_ok:
            self._last_can_ok = can_ok
            self._changed()

    def _discard_result_layers(self) -> None:
        """Retira de la pila las capas con los píxeles del resultado (y sus duplicados) y deja el visor
        mostrando la composición REAL de lo que queda.

        - Las demás capas se conservan tal cual (nombres, orden, visibilidad, modificaciones).
        - «Original» solo se vuelve a mostrar si sigue como la dejó la propia aplicación al ocultarla
          al llegar el resultado (``_base_auto_hidden``, se anula en cuanto el usuario toca su ojo): si cambió su visibilidad después,
          esa decisión se respeta.
        - La imagen mostrada sale del compositor. Única particularidad: si lo que se ve es solo
          «Original», se entrega el objeto del documento (mismos píxeles, sin la copia RGBA de un
          documento RGB), que es lo que el visor tenía antes de procesar.
        """
        layers, wanted = self._layers, self._result_image
        auto_hidden, self._base_auto_hidden = self._base_auto_hidden, None
        self._result_image = None
        if layers is None or wanted is None:
            return
        stack = layers.stack
        layers.set_composite_sink(None)  # un solo repintado, al final y con el estado completo
        try:
            for layer in [l for l in stack.layers if l.image is wanted]:
                try:
                    stack.remove(layer.id)
                except LayerError:  # era la única capa: se queda
                    pass
            if auto_hidden is not None:
                try:
                    stack.set_visible(auto_hidden, True)
                except LayerError:  # el usuario la eliminó
                    pass
        finally:
            layers.set_composite_sink(self._show_composite)
        image = layers.composite()
        base_image = stack.layers[0].image if len(stack) else None
        if image is base_image and self._original is not None:
            image = self._original
        self._show_composite(image)

    def _release_layers(self) -> None:
        layers, self._layers = self._layers, None
        self._unsubscribe_layers()
        self._unsubscribe_layers = lambda: None
        self._layers_baseline = None
        self._result_image = None
        self._base_auto_hidden = None
        if layers is not None:
            layers.close()

    def _changed(self) -> None:
        if self._view is not None:
            self._view.state_changed()

    def _status(self, message: str, level: StatusLevel) -> None:
        if self._view is not None:
            self._view.show_status(message, level)
