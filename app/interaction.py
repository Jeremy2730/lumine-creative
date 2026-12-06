"""app/interaction.py

Responsabilidad:
    - Estado central de la aplicación (``AppState``: IDLE / PROCESSING / ERROR)
      y política de interacción: qué acciones del usuario están permitidas
      según el estado y la herramienta que se está ejecutando.
    - Declarar EN UN SOLO LUGAR (``TOOL_POLICIES``) qué bloquea cada
      herramienta mientras se procesa. Quien quiera saber si algo está
      permitido pregunta ``can(Action)``; nadie deshabilita widgets por su
      cuenta ni consulta banderas propias de "ocupado".

No conoce:
    - tkinter, Pillow, hilos ni el motor. Es lógica pura: se prueba sin ventana.

Notas:
    - Solo el hilo principal lo usa (``DesignController.run_task`` lo cambia
      al lanzar una tarea y en los callbacks que entrega ``drain()``).
    - IDLE y ERROR permiten todo: un error nunca deja la aplicación bloqueada.
      ERROR solo informa de que la última operación falló; el siguiente
      ``begin`` o ``recover`` lo devuelve al flujo normal. La imagen de
      trabajo no se toca al fallar (el motor es atómico).
    - ``LEGACY_LOCK`` es el comportamiento que ya tenían todas las
      herramientas: mientras se procesa no se abre otra imagen, no se guarda
      y no se lanzan otras herramientas, pero el visor sigue navegable.
      "Tamaño y resolución" lo conserva EXPLÍCITAMENTE; su diálogo, además,
      es modal (``grab_set``) mientras está abierto, algo propio del diálogo
      y ajeno a esta política. (Remove ya no es una ventana: es un espacio de
      trabajo integrado en la ventana principal; su exclusión la da
      ``enter_workspace``/``leave_workspace``, no un ``grab``.)
    - ``FULL_LOCK`` (Remove): bloquea también zoom y paneo. Hoy Remove no
      tiene controles propios que mantener activos; cuando exista cancelación
      (fase de progreso y cancelación) será la primera acción que ``FULL_LOCK``
      deje disponible.
    - Una herramienta sin entrada en ``TOOL_POLICIES`` usa ``DEFAULT_POLICY``
      (el comportamiento heredado), de modo que añadir una herramienta no
      cambia el de las demás.
    - Espacio de trabajo (``enter_workspace``/``leave_workspace``): una
      herramienta con ventana propia (Remove) abre un espacio de trabajo
      mientras dura. Hay dos ámbitos, con responsabilidades separadas:
        * ``Scope.MAIN`` (el de siempre): la aplicación principal. Con un
          espacio abierto TODO está bloqueado, procese o no.
        * ``Scope.TOOL``: lo que hay DENTRO del espacio abierto (su visor).
          En reposo todo está permitido; mientras se procesa rige la política
          de la herramienta (``FULL_LOCK`` bloquea zoom y paneo de su visor).
      Sin espacio abierto nada cambia: ``can(action)`` responde igual que
      antes y ``can(action, Scope.TOOL)`` es siempre ``False``. Los botones
      propios de la ventana de la herramienta (Quitar fondo, Cancelar, Salir)
      no pasan por aquí: los decide el estado de su propia sesión.
      ``begin(tool)`` aplica la misma exclusividad a las TAREAS: con un espacio
      abierto solo empieza la de su propia herramienta (R10).
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)

__all__ = [
    "Action",
    "Scope",
    "AppState",
    "InteractionPolicy",
    "InteractionState",
    "LEGACY_LOCK",
    "FULL_LOCK",
    "DEFAULT_POLICY",
    "TOOL_POLICIES",
]


class AppState(str, Enum):
    IDLE = "idle"
    PROCESSING = "processing"
    ERROR = "error"


class Scope(str, Enum):
    """Desde dónde se pregunta un permiso: la aplicación principal o el espacio de una herramienta."""

    MAIN = "main"
    TOOL = "tool"


class Action(str, Enum):
    """Acciones del usuario que la política puede permitir o bloquear."""

    OPEN_IMAGE = "open_image"  # abrir otra imagen (menú, atajo)
    SAVE = "save"  # guardar / guardar como
    OPEN_TOOL = "open_tool"  # lanzar o abrir otra herramienta
    ZOOM = "zoom"  # rueda, botones de zoom, ajustar, 100 %
    PAN = "pan"  # arrastre, espacio + clic, barras de desplazamiento


@dataclass(frozen=True)
class InteractionPolicy:
    """Acciones bloqueadas mientras una operación se está procesando."""

    name: str
    blocked: frozenset[Action]

    def allows(self, action: Action) -> bool:
        return action not in self.blocked


LEGACY_LOCK = InteractionPolicy(
    "legacy", frozenset({Action.OPEN_IMAGE, Action.SAVE, Action.OPEN_TOOL})
)
FULL_LOCK = InteractionPolicy("full_lock", frozenset(Action))
DEFAULT_POLICY = LEGACY_LOCK

#: Política por herramienta (clave = nombre en el ``ToolRegistry``).
TOOL_POLICIES: Mapping[str, InteractionPolicy] = {
    "remove_background": FULL_LOCK,
    "size_resolution": LEGACY_LOCK,  # conserva su comportamiento actual
}


class InteractionState:
    """Estado central + permisos. Notifica a los observadores cuando cambia."""

    def __init__(
        self,
        policies: Mapping[str, InteractionPolicy] | None = None,
        default: InteractionPolicy = DEFAULT_POLICY,
    ) -> None:
        self._policies = dict(TOOL_POLICIES if policies is None else policies)
        self._default = default
        self._state = AppState.IDLE
        self._tool: str | None = None
        self._workspace: str | None = None
        self._observers: list[Callable[[InteractionState], None]] = []

    @property
    def state(self) -> AppState:
        return self._state

    @property
    def is_processing(self) -> bool:
        return self._state is AppState.PROCESSING

    @property
    def active_tool(self) -> str | None:
        """Herramienta en ejecución (``None`` si no hay tarea o no es una herramienta)."""
        return self._tool

    @property
    def workspace(self) -> str | None:
        """Herramienta con espacio de trabajo abierto (``None`` si no hay ninguno)."""
        return self._workspace

    @property
    def policy(self) -> InteractionPolicy | None:
        """Política vigente; solo existe mientras se procesa."""
        if not self.is_processing:
            return None
        return self._policies.get(self._tool, self._default) if self._tool else self._default

    def can(self, action: Action, scope: Scope = Scope.MAIN) -> bool:
        """¿Está permitida ``action``? ``scope`` dice desde dónde se pregunta (ver notas)."""
        if scope is Scope.TOOL:
            if self._workspace is None:
                return False  # no hay espacio de herramienta del que preguntar
        elif self._workspace is not None:
            return False  # la aplicación principal está bloqueada mientras hay un espacio abierto
        policy = self.policy
        return True if policy is None else policy.allows(action)

    # ---- transiciones ----
    def begin(self, tool: str | None = None) -> bool:
        """IDLE/ERROR → PROCESSING. ``False`` (sin cambios) si ya se está procesando.

        Con un espacio de trabajo abierto solo puede empezar una tarea de SU herramienta (la propia
        Remove procesa con ``tool == workspace``): cualquier otra, incluidas las que no son de una
        herramienta (``tool=None``: abrir, guardar), se rechaza aquí, la única compuerta de tareas.
        """
        if self.is_processing:
            return False
        if self._workspace is not None and tool != self._workspace:
            return False
        self._set(AppState.PROCESSING, tool)
        return True

    def end(self) -> None:
        """PROCESSING → IDLE (operación terminada con éxito)."""
        if self.is_processing:
            self._set(AppState.IDLE, None)

    def fail(self) -> None:
        """PROCESSING → ERROR (la operación falló; se liberan todos los bloqueos)."""
        if self.is_processing:
            self._set(AppState.ERROR, None)

    def recover(self) -> None:
        """ERROR → IDLE. No hace nada en otros estados."""
        if self._state is AppState.ERROR:
            self._set(AppState.IDLE, None)

    # ---- espacio de trabajo ----
    def enter_workspace(self, tool: str) -> bool:
        """Abre el espacio de ``tool``. ``False`` (sin cambios) si se procesa o ya hay uno abierto."""
        if self.is_processing or self._workspace is not None:
            return False
        self._workspace = tool
        self._notify()
        return True

    def leave_workspace(self) -> None:
        """Cierra el espacio abierto y devuelve la aplicación principal a su estado normal."""
        if self._workspace is not None:
            self._workspace = None
            self._notify()

    # ---- observadores ----
    def subscribe(self, observer: Callable[[InteractionState], None]) -> Callable[[], None]:
        """Registra ``observer`` (se llama en el hilo principal tras cada cambio). Devuelve la baja."""
        self._observers.append(observer)

        def unsubscribe() -> None:
            if observer in self._observers:
                self._observers.remove(observer)

        return unsubscribe

    def _set(self, state: AppState, tool: str | None) -> None:
        if (state, tool) == (self._state, self._tool):
            return
        self._state, self._tool = state, tool
        self._notify()

    def _notify(self) -> None:
        for observer in list(self._observers):
            try:
                observer(self)
            except Exception:  # noqa: BLE001 - un observador roto no debe dejar el estado a medias
                logger.exception("Un observador del estado de interacción falló")
