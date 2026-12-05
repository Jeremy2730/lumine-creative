"""tools/remove/workspace.py

Responsabilidad:
    - Espacio de trabajo de Remove como MARCO (``CTkFrame``) que un anfitrión pondrá dentro de su
      propia ventana: su PROPIO visor (``ImagePanel`` con tablero de transparencia y zoom mínimo =
      ajuste de la imagen completa), el ``LayersPanel`` de la sesión y un contenedor inferior con el
      mensaje de estado y los botones Quitar fondo, Cancelar y OK. La barra de carga se ancla al visor.
    - Implementar ``RemoveView``: mostrar imágenes y mensajes que entrega ``RemoveController`` y
      habilitar botones y navegación según lo que éste (y ``InteractionState``) permiten.

No conoce:
    - Cuándo procede cada acción ni qué pasa al pulsarla: cada botón solo llama al controlador.
    - A la ventana principal (``MainWindow``), ni a su documento: es una vista. No toca el documento
      ni decide nada de las capas; recibe la imagen ya preparada por el controlador.
    - Ningún mecanismo de ventana: no es un ``Toplevel`` ni crea ninguno. No tiene X propia, ni
      ``transient``/``geometry``/``minsize``/``protocol``/``grab``, ni parches Win32 de ventana, ni trabajos
      diferidos de configuración de ventana. Quién lo coloca, lo muestra y lo destruye es el anfitrión.

Notas:
    - Es la ÚNICA vista de Remove: ``MainWindow`` lo crea (uno por sesión) en su celda central y lo destruye
      al terminar la sesión. Arquitectura: ``MainWindow → RemoveWorkspace → RemoveController``.
    - Cierre: la solicitud (X de la ventana principal, Cancelar, OK) la resuelve
      ``RemoveController`` (``request_close``, ``cancel``, ``ok``); la confirmación de descarte
      (``gui.components.discard_dialog.ask_discard_changes``) se la pasa ``MainWindow`` al controlador y NO
      se duplica aquí. El controlador llama a ``close()`` al terminar.
    - Distribución: columna 0 = visor (con peso), columna 1 = ``LayersPanel`` (240 px); el contenedor
      inferior ocupa las dos (``columnspan=2``).
    - Barra de carga: la curva de espera, el llenado final y los tiempos están en
      ``tools/remove/progress_curves.py`` (funciones puras). Una barra por marco, un único ``after``
      (``_bar_job``) que se cancela al ocultar y al destruir. Sus medidas (``_BAR_WIDTH`` × ``_BAR_HEIGHT``,
      px lógicos; 189 son ~5 cm a 96 DPI) y las de los botones y el mensaje son constantes de este módulo.
    - Sin mensajes de estado: ``show_status`` solo muestra ERROR y WARNING; el resto se muestra vacío.
    - Seguridad al cerrar: ``destroy()`` es idempotente, da de baja la suscripción al estado y marca el
      marco como muerto; cualquier evento posterior se ignora en vez de tocar widgets destruidos.
    - No verificado con Tk real aquí (el entorno de desarrollo no tiene pantalla).
"""
from __future__ import annotations

import logging
import tkinter as tk
from time import perf_counter

import customtkinter as ctk
from PIL import Image

from app.controllers.design_controller import StatusLevel
from app.interaction import Action
from gui.components.alerts import play_warning_sound
from gui.components.buttons import PrimaryButton, SecondaryButton
from gui.panels.image_panel import ImagePanel
from gui.panels.layers_panel import LayersPanel
from gui.panels.status_panel import STATUS_COLORS
from tools.remove.controller import RemoveController, RemoveState
from tools.remove.progress_curves import FINISH_S, FRAME_MS, HOLD_S, finish_value, wait_value

logger = logging.getLogger(__name__)

# Barra de carga: ~5 cm (189 px a 96 DPI; CustomTkinter escala el ancho lógico con el DPI de la pantalla).
# Es solo la barra (sin tarjeta ni fondo), centrada sobre el área de la imagen; extremos rectos.
_BAR_WIDTH, _BAR_HEIGHT = 189, 15
_MESSAGE_HEIGHT = 58  # alto fijo del mensaje: hasta tres líneas, sin recortar ni mover el resto
_BUTTON_WIDTH, _BUTTON_HEIGHT = 96, 30  # algo menores que los botones habituales (36-38 px de alto)
_BUTTON_GAP = 8


class RemoveWorkspace(ctk.CTkFrame):
    """Implementa ``RemoveView``. Crearlo tras ``RemoveController.open()``; se conecta solo.

    No se coloca a sí mismo: el anfitrión lo pone con ``grid``/``place`` y lo trae al frente.
    """

    def __init__(self, master, controller: RemoveController) -> None:
        super().__init__(master, fg_color="transparent")
        self._controller = controller
        self._alive = True
        self._busy = False
        self._bar_job: str | None = None  # el ÚNICO ``after`` de la animación de la barra
        self._bar_t0 = 0.0  # inicio de la espera en curso
        self._bar_finish_t0: float | None = None  # inicio del llenado final (None = aún barriendo)
        self._bar_finish_from = 0.0
        self._bar_pending = False  # RMBG terminó; falta saber si bien (COMPLETED) o no
        self._unsubscribe = lambda: None  # se reemplaza al final; destroy() debe poder correr antes
        try:
            self._build(controller)
        except Exception:
            self.destroy()  # sin marco a medias
            raise

    def _build(self, controller: RemoveController) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)

        # Visor propio, independiente del principal.
        self._viewer = ImagePanel(self, fit_min_zoom=True, transparency_checkerboard=True)
        self._viewer.grid(row=0, column=0, padx=(16, 8), pady=(16, 8), sticky="nsew")

        # Panel de capas: del ``LayersController`` de la sesión (se conecta solo); aquí no se decide nada.
        self._layers_panel: LayersPanel | None = None
        if controller.layers is not None:
            self._layers_panel = LayersPanel(self, controller.layers)
            self._layers_panel.grid(row=0, column=1, padx=(0, 16), pady=(16, 8), sticky="ns")

        # Contenedor inferior: mensaje a la izquierda, botones a la derecha.
        bottom = ctk.CTkFrame(self, corner_radius=12)
        bottom.grid(row=1, column=0, columnspan=2, padx=16, pady=(8, 16), sticky="ew")
        bottom.columnconfigure(0, weight=1)

        self._message = ctk.CTkLabel(
            bottom, text="", anchor="nw", justify="left", height=_MESSAGE_HEIGHT
        )
        self._message.grid(row=0, column=0, padx=(16, 8), pady=12, sticky="ew")
        text_reserved = 3 * _BUTTON_WIDTH + 2 * _BUTTON_GAP + 16 + 16 + 8 + 16
        bottom.bind(
            "<Configure>",
            lambda e: self._message.configure(wraplength=max(e.width - text_reserved, 120)),
        )

        buttons = ctk.CTkFrame(bottom, fg_color="transparent")
        buttons.grid(row=0, column=1, rowspan=2, padx=(0, 16), pady=12, sticky="e")
        self._run_button = SecondaryButton(buttons, "Quitar fondo", controller.run)
        self._cancel_button = SecondaryButton(buttons, "Cancelar", controller.cancel)
        self._ok_button = PrimaryButton(buttons, "OK", controller.ok)
        for column, button in enumerate((self._run_button, self._cancel_button, self._ok_button)):
            button.configure(width=_BUTTON_WIDTH, height=_BUTTON_HEIGHT)
            button.grid(row=0, column=column, padx=(0 if column == 0 else _BUTTON_GAP, 0))

        self._build_progress_bar()
        self._unsubscribe = controller.interaction.subscribe(lambda _state: self.state_changed())
        controller.attach_view(self)

    # ---- RemoveView ----
    def show_image(self, image: Image.Image, *, keep_view: bool) -> None:
        if self._alive:
            self._viewer.show(image, keep_view=keep_view)

    def show_status(self, message: str, level: StatusLevel) -> None:
        if not self._alive:
            return
        if level not in (StatusLevel.ERROR, StatusLevel.WARNING):
            message = ""  # solo errores y avisos
        self._message.configure(text=message, text_color=STATUS_COLORS[level])

    def set_busy(self, busy: bool) -> None:
        if not self._alive:
            return
        self._busy = busy
        if busy:
            self._start_bar()
        else:
            # RMBG terminó, pero aún no se sabe si bien: el estado final llega justo después y
            # ``state_changed`` lo resuelve.
            self._bar_pending = True
            self._resolve_bar()

    def state_changed(self) -> None:
        if not self._alive:
            return
        c = self._controller
        self._set_enabled(self._run_button, c.can_run)
        self._set_enabled(self._cancel_button, c.can_cancel)
        self._set_enabled(self._ok_button, c.can_ok)
        self._viewer.set_navigation_enabled(
            zoom=c.can_interact(Action.ZOOM), pan=c.can_interact(Action.PAN)
        )
        self._resolve_bar()

    def alert(self) -> None:
        """Solo el sonido de advertencia del sistema: sin diálogo, texto ni cambio de estado."""
        if self._alive:
            play_warning_sound(self.bell)

    def close(self) -> None:
        self.destroy()

    # ---- internos ----
    @staticmethod
    def _set_enabled(button: ctk.CTkButton, enabled: bool) -> None:
        button.configure(state="normal" if enabled else "disabled")

    # ---- barra de carga: mostrar, animar, completar y ocultar (una instancia, un ``after``) ----
    def _build_progress_bar(self) -> None:
        """Crea, UNA vez, la barra: hermana del visor y creada después (Tk la apila encima), anclada al
        canvas con ``place(in_=...)`` (no entra en el ``grid``: no cambia las medidas del visor).
        Determinada y con extremos rectos."""
        self._progress = ctk.CTkProgressBar(
            self, mode="determinate", width=_BAR_WIDTH, height=_BAR_HEIGHT, corner_radius=0
        )
        self._progress.set(0)

    def _show_bar(self) -> None:
        self._progress.place(in_=self._viewer.view_area, relx=0.5, rely=0.5, anchor="center")

    def _start_bar(self) -> None:
        self._cancel_bar_job()
        self._bar_pending = False
        self._bar_finish_t0 = None
        self._bar_t0 = perf_counter()
        self._progress.set(0)
        self._show_bar()
        self._bar_tick()

    def _resolve_bar(self) -> None:
        """Tras ``set_busy(False)``: éxito → completa el recorrido y desaparece; cualquier otro final
        (error, descartado, cerrado) → se oculta sin completar. Espera mientras la sesión PROCESA."""
        if not self._bar_pending or self._busy:
            return
        state = self._controller.state
        if state is RemoveState.PROCESSING:
            return
        self._bar_pending = False
        if state is RemoveState.COMPLETED:
            self._bar_finish_from = wait_value(perf_counter() - self._bar_t0)
            self._bar_finish_t0 = perf_counter()
            if self._bar_job is None:
                self._bar_tick()
        else:
            self._hide_bar()

    def _bar_tick(self) -> None:
        self._bar_job = None
        if not self._alive:
            return
        now = perf_counter()
        if self._bar_finish_t0 is None:
            value = wait_value(now - self._bar_t0)
        else:
            elapsed = now - self._bar_finish_t0
            if elapsed >= FINISH_S + HOLD_S:
                self._hide_bar()
                return
            value = finish_value(self._bar_finish_from, elapsed)
        self._progress.set(value)
        self._bar_job = self.after(FRAME_MS, self._bar_tick)

    def _hide_bar(self) -> None:
        self._cancel_bar_job()
        self._bar_pending = False
        self._bar_finish_t0 = None
        self._progress.place_forget()
        self._progress.set(0)

    def _cancel_bar_job(self) -> None:
        job, self._bar_job = self._bar_job, None
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass

    def destroy(self) -> None:
        """Idempotente. Da de baja la suscripción y marca el marco como muerto antes de destruirlo."""
        if self._alive:
            self._alive = False
            self._unsubscribe()
            self._cancel_bar_job()  # sin animación ni callback de carga tras cerrar
        super().destroy()
