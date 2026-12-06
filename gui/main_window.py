"""gui/main_window.py

Responsabilidad:
    - Ventana principal: arma los paneles (imagen, herramientas, estado),
      la barra de menús y los atajos; implementa DesignView y FileView y
      traduce los eventos de la GUI en llamadas a los controladores.
    - Mostrar los diálogos que le pide FileController (abrir, guardar como,
      cambios pendientes, aplanar para JPG), el título de la ventana y el
      cierre; no decide cuándo preguntar ni qué hacer con la respuesta.
    - Sondear (poll) al controlador cada 50 ms para procesar resultados de
      hilos en segundo plano.

No conoce:
    - Algoritmos de imagen, el motor ni las reglas de Guardar/Guardar como;
      todo pasa por DesignController y FileController.

Notas:
    - ``file_controller`` es opcional: sin él la ventana funciona como antes
      (sin acciones de archivo), lo que mantiene compatibles las pruebas que
      la construyen solo con ``controller`` y ``settings``.
    - El panel "Pipeline / procesos aplicados" está OCULTO (``grid_remove``)
      pero sigue creado y alimentado con ``set_operations``: el historial
      de operaciones y su funcionamiento interno no cambian, y volver a
      mostrarlo es una sola llamada a ``grid()``.
    - "Quitar fondo" ya no procesa: abre el espacio de trabajo de Remove (``RemoveWorkspace``: un marco
      con su visor propio, colocado en la MISMA celda central; ver tools/remove). Remove ya no es una
      ventana: minimizar, maximizar y restaurar los hace Lumine para toda la aplicación. Mientras está
      abierto, ``InteractionState`` bloquea esta ventana y se oculta el encabezado, la navegación 🏠/← y
      la barra de estado (``_sync_layout``). «Hay un workspace activo» se LEE de
      ``interaction.workspace is not None`` (no hay una bandera paralela). La X de Lumine y «Salir»
      (``_on_close``) no cierran Lumine: piden cerrar Remove (``RemoveController.request_close``: sin
      cambios pendientes cierra como Cancelar; con cambios pregunta; con RMBG trabajando solo suena el
      aviso). Ctrl+O/S/Mayús+S con Remove abierto solo emiten el aviso sonoro del workspace. Al salir
      (``InteractionState`` avisa) se destruye el marco, se sueltan las referencias y se restaura la vista.
    - Cada ``show_snapshot`` indica al visor si la imagen continúa el mismo
      documento (``_continues_document``: mismo origen y una operación más
      que antes) para conservar zoom y encuadre, o si es una imagen nueva
      para ajustarla al área. Se decide aquí porque solo la ventana ve
      ambos snapshots.
    - Espacio central: ``ImagePanel`` y ``StartView`` (pantalla de inicio con los recientes) ocupan la
      MISMA celda y viven siempre; ``_sync_center_view`` pone delante uno u otro con ``tkraise``
      según ``_snapshot is None``. Sin ``start_controller`` la ventana se comporta como antes.
      Con el inicio delante se retiran el encabezado y la barra de estado vacía (``_sync_layout``).
      Qué vista se ve lo decide ``ViewNavigation`` (vista pedida) junto con ``_snapshot`` (documento):
      🏠 (``show_start``) y ← (``show_editor``) solo alternan la vista; el documento no se cierra,
      ni se recarga, ni se descartan sus cambios, y el visor no se reconstruye.
      El sondeo también entrega a la pantalla de inicio sus resultados (``process_pending``).
    - ``_poll`` re-programa el sondeo en un ``finally``: si un callback de
      resultado lanzara una excepción, el sondeo seguiría vivo (antes se
      detenía para siempre y la aplicación quedaba "ocupada").
"""
from __future__ import annotations

import tkinter as tk

import customtkinter as ctk

from app.controllers.design_controller import DesignController, StatusLevel, user_visible_status
from app.controllers.file_controller import FileController, UnsavedChoice
from app.controllers.start_controller import StartController
from app.interaction import Action
from app.navigation import CenterView, ViewNavigation
from app.services.file_service import SaveSuggestion
from config.settings import Settings
from core.models import ImageSnapshot
from core.progress import ProgressEvent
from gui.components.discard_dialog import ask_discard_changes
from gui.components.dialogs import (
    ask_exit_while_processing,
    ask_flatten_to_jpg,
    ask_image_path,
    ask_save_path,
    ask_unsaved_changes,
)
from gui.components.menu_bar import MenuBar, MenuCallbacks, bind_file_shortcuts
from gui.components.nav_bar import NavBar
from gui.panels.image_panel import ImagePanel
from gui.panels.start_view import StartView
from gui.panels.status_panel import StatusPanel
from gui.panels.tools_panel import ToolsPanel
from tools.remove import RemoveController, RemoveState
from tools.remove.workspace import RemoveWorkspace
from tools.size_resolution import SizeResolutionController
from tools.size_resolution.dialog import SizeResolutionDialog

_POLL_MS = 50


def _continues_document(previous: ImageSnapshot | None, current: ImageSnapshot) -> bool:
    """True si ``current`` es el resultado de aplicar herramientas sobre ``previous``.

    Abrir una imagen (aunque sea el mismo archivo) deja ``operations`` vacío o
    con el origen distinto, así que cuenta como documento nuevo.
    """
    return (
        previous is not None
        and bool(current.operations)
        and current.source_path == previous.source_path
        and len(current.operations) > len(previous.operations)
    )


class MainWindow(ctk.CTk):
    """Implementa ``DesignView`` (herramientas) y ``FileView`` (archivos)."""

    def __init__(
        self,
        controller: DesignController,
        settings: Settings,
        file_controller: FileController | None = None,
        start_controller: StartController | None = None,
    ) -> None:
        ctk.set_appearance_mode(settings.appearance_mode)
        ctk.set_default_color_theme(settings.color_theme)
        super().__init__()

        self._controller = controller
        self._file_controller = file_controller
        self._start_controller = start_controller
        self._closed = False
        self._size_resolution = SizeResolutionController(controller)
        self._remove: RemoveController | None = None  # sesión de Remove abierta (si la hay)
        self._remove_view: RemoveWorkspace | None = None  # marco de Remove (uno por sesión)
        self._remove_close_pending = False  # hay una petición de cierre de Remove en curso (confirmación abierta)
        self._settings = settings
        self._snapshot: ImageSnapshot | None = None
        self._navigation = ViewNavigation()  # vista pedida (inicio/editor); el documento es ``_snapshot``
        self._status_message_shown = False  # hay un aviso/error visible en la barra de estado
        self._status_busy = False  # hay trabajo en curso (barra de progreso)

        self.title(settings.app_title)
        self.geometry(settings.window_size)
        self.minsize(820, 640)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self._build_header()
        self._image_panel = ImagePanel(self)
        self._image_panel.grid(row=1, column=0, padx=16, pady=8, sticky="nsew")
        # La pantalla de inicio comparte la celda del visor (mismo espacio central): ambos viven
        # siempre y ``_sync_center_view`` solo decide cuál va delante.
        self._start_view: StartView | None = None
        if start_controller is not None:
            self._start_view = StartView(self, start_controller, settings.app_title)
            self._start_view.grid(row=1, column=0, padx=16, pady=8, sticky="nsew")
            start_controller.attach_view(self._start_view)

        # Botones 🏠 / ← entre las dos vistas: en la misma fila que el encabezado, a la izquierda.
        self._nav_bar = NavBar(self, self.show_start, self.show_editor)
        self._nav_bar.grid(row=0, column=0, padx=16, pady=(16, 4), sticky="w")
        self._nav_bar.grid_remove()  # sin pantalla de inicio no hay a dónde volver

        self._tools_panel = ToolsPanel(self)
        self._tools_panel.grid(row=2, column=0, padx=16, pady=8, sticky="ew")
        self._tools_panel.grid_remove()  # oculto por ahora; se sigue alimentando en show_snapshot

        self._status_panel = StatusPanel(self)
        self._status_panel.grid(row=3, column=0, padx=16, pady=(8, 16), sticky="ew")

        self._build_menu()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        controller.interaction.subscribe(lambda _state: self._on_interaction_changed())
        self._refresh_controls()
        self._sync_center_view()
        if start_controller is not None:
            start_controller.refresh()  # en segundo plano: no retrasa el arranque
        self.after(_POLL_MS, self._poll)

    def _build_menu(self) -> None:
        files = self._file_controller
        noop = lambda: None  # noqa: E731 - sin FileController las acciones de archivo no hacen nada
        open_action = files.open_dialog if files else noop
        save_action = files.save if files else noop
        save_as_action = files.save_as if files else noop
        self._menu = MenuBar(
            self,
            MenuCallbacks(
                open=open_action,
                save=save_action,
                save_as=save_as_action,
                exit=self._on_close,
                tools=tuple(
                    (label, self._from_editor(action))
                    for label, action in (
                        ("Quitar fondo", self._on_remove),
                        ("Semitono", self._controller.comic_effect),
                        ("Tamaño y resolución…", self._on_size_resolution),
                        ("Dar nitidez", self._controller.sharpen),
                    )
                ),
            ),
        )
        if files:
            # Los enlaces son de la ventana principal y los widgets de Remove (ahora dentro de ella) los
            # reciben: con Remove abierto solo suena el aviso, sin texto ni acción sobre el documento.
            bind_file_shortcuts(
                self,
                on_open=self._unless_workspace(open_action),
                on_save=self._unless_workspace(save_action),
                on_save_as=self._unless_workspace(save_as_action),
            )

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color="transparent")
        self._header = header  # se oculta mientras se ve la pantalla de inicio (``_sync_layout``)
        header.grid(row=0, column=0, padx=16, pady=(16, 4), sticky="ew")
        header.columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header,
            text=self._settings.app_title,
            font=ctk.CTkFont(size=22, weight="bold"),
        ).grid(row=0, column=0)
        ctk.CTkLabel(
            header, text=self._settings.author, text_color=("gray40", "gray60")
        ).grid(row=1, column=0)

    # ---- DesignView (lo que llama el controlador) ----
    def show_snapshot(self, snapshot: ImageSnapshot) -> None:
        keep_view = _continues_document(self._snapshot, snapshot)
        self._snapshot = snapshot
        self._navigation.show_editor()  # una imagen nueva o procesada se ve en el editor
        self._sync_center_view()
        self._image_panel.show(snapshot.image, keep_view=keep_view)
        self._tools_panel.set_operations([op.label for op in snapshot.operations])
        if self._file_controller is not None:
            self._file_controller.on_snapshot(snapshot)  # título y estado de cambios
        self._refresh_controls()

    def show_status(self, message: str, level: StatusLevel) -> None:
        self._status_panel.set_message(message, level)
        self._status_message_shown = bool(user_visible_status(message, level))
        self._sync_layout()

    def show_progress(self, event: ProgressEvent) -> None:
        if self._closed:
            return  # un evento tardío no debe tocar widgets de una ventana destruida
        self._status_panel.set_progress(event)
        self._status_busy = True
        self._sync_layout()

    def set_busy(self, busy: bool) -> None:
        self._status_panel.set_busy(busy)  # barra de progreso; los permisos los da InteractionState
        self._status_busy = busy
        self._sync_layout()

    # ---- FileView (lo que pide FileController) ----
    def ask_open_path(self) -> str | None:
        return ask_image_path(self._settings.allowed_extensions, parent=self)

    def ask_save_path(self, suggestion: SaveSuggestion) -> str | None:
        return ask_save_path(suggestion, parent=self)

    def ask_unsaved_changes(self, name: str) -> UnsavedChoice:
        return ask_unsaved_changes(name, parent=self)

    def ask_flatten_to_jpg(self) -> bool:
        return ask_flatten_to_jpg(parent=self)

    def set_window_title(self, title: str) -> None:
        self.title(title)

    def ask_exit_while_processing(self, has_unsaved_changes: bool) -> bool:
        return ask_exit_while_processing(has_unsaved_changes, parent=self)

    def exit_application(self) -> None:
        self._closed = True
        if self._start_controller is not None:
            self._start_controller.close()
        self.destroy()

    # ---- eventos de la GUI ----
    def _on_close(self) -> None:
        """Cerrar con la X y "Salir" convergen aquí (respeta cambios pendientes)."""
        session = self._remove
        if session is not None and session.state is not RemoveState.CLOSED:
            # Con Remove abierto no se cierra Lumine: la X pide cerrar Remove. La decisión (sin cambios →
            # como Cancelar; con cambios → confirmación; RMBG trabajando → solo aviso) es del controlador.
            if self._remove_close_pending:
                return  # ya hay una petición en curso (la confirmación está abierta)
            self._remove_close_pending = True
            try:
                session.request_close(lambda: ask_discard_changes(self))
            finally:
                self._remove_close_pending = False
            return
        if self._file_controller is not None:
            self._file_controller.request_exit()
        else:
            self.exit_application()

    def _on_remove(self) -> None:
        """Abre el espacio de trabajo de Remove. NO procesa: eso lo pide el usuario en su ventana."""
        if self._remove is not None:
            return  # una sola sesión (y un solo marco) a la vez
        session = RemoveController(self._controller)
        if not session.open():
            return
        try:
            view = RemoveWorkspace(self, session)  # se conecta solo a la sesión
            view.grid(row=1, column=0, sticky="nsew")  # misma celda central; él ya trae sus márgenes
            view.tkraise()
        except Exception:
            session.close()  # si el marco no se pudo construir, Lumine no puede quedar bloqueado
            raise
        self._remove, self._remove_view = session, view
        # El aviso o error que Lumine mostraba antes pertenece a un contexto que se cierra: no debe
        # reaparecer al salir. Remove escribe sus mensajes en su propio espacio, no en esta barra.
        self.show_status("", StatusLevel.INFO)
        self._sync_layout()

    def _on_size_resolution(self) -> None:
        if self._snapshot is None:
            return
        size_px = self._snapshot.size
        dpi_is_reliable = self._snapshot.dpi is not None
        reference_dpi = self._snapshot.dpi or self._settings.resolution_dpi_fallback
        width_cm = self._size_resolution.cm_from_dpi(size_px[0], reference_dpi)
        height_cm = self._size_resolution.cm_from_dpi(size_px[1], reference_dpi)
        SizeResolutionDialog(
            self,
            controller=self._size_resolution,
            current_size_px=size_px,
            initial_width_cm=width_cm,
            initial_height_cm=height_cm,
            original_dpi=reference_dpi,
            dpi_is_reliable=dpi_is_reliable,
            default_dpi=reference_dpi,
            max_recommended_px=self._settings.resolution_max_recommended_px,
            on_accept=lambda w, h, d, resample, method: self._size_resolution.apply(
                w, h, d, resample=resample, method=method
            ),
        )

    # ---- navegación inicio <-> editor (no toca el documento) ----
    @property
    def _has_document(self) -> bool:
        return self._snapshot is not None

    @property
    def _workspace_active(self) -> bool:
        """Hay un espacio de trabajo de herramienta abierto: la fuente de verdad es ``InteractionState``."""
        return self._controller.interaction.workspace is not None

    def show_start(self) -> None:
        """🏠: muestra la pantalla de inicio. El documento y el visor siguen vivos y sin cambios."""
        if self._workspace_active:
            return  # con Remove abierto no se cambia de vista
        self._navigation.show_start()
        self._sync_center_view()

    def show_editor(self) -> None:
        """←: vuelve al editor con el mismo documento (sin recargar nada ni reconstruir el visor)."""
        if self._workspace_active:
            return  # con Remove abierto no se cambia de vista
        self._navigation.show_editor()
        self._sync_center_view()

    def show_document(self) -> None:
        """FileView opcional: ``FileController`` lo llama si se pide el archivo ya abierto."""
        self.show_editor()

    def _from_editor(self, action):
        """Las herramientas actúan sobre el documento: se pasa al editor antes de lanzarlas."""

        def run() -> None:
            if self._has_document:
                self.show_editor()
            action()

        return run

    def _start_front(self) -> bool:
        return self._navigation.visible(self._has_document) is CenterView.START

    def _sync_center_view(self) -> None:
        """Pone delante la pantalla de inicio (sin documento) o el visor (con documento).

        La fuente de verdad es ``_snapshot``: ``None`` mientras no se haya abierto ninguna imagen.
        No se crea ni se destruye nada: ``tkraise`` solo cambia el orden de apilado.
        Con un workspace abierto no se sube ni Inicio ni el visor: se queda delante el workspace.
        """
        if self._workspace_active:
            if self._remove_view is not None:
                self._remove_view.tkraise()
            self._sync_layout()
            return
        if self._start_view is None:
            return
        if self._start_front():
            self._start_view.tkraise()
        else:
            self._image_panel.tkraise()
        self._sync_layout()

    def _sync_layout(self) -> None:
        """Con la pantalla de inicio delante, ese panel ocupa todo el espacio central.

        Solo en ese caso se retira el encabezado (nombre y autor: el nombre ya está en la barra de
        título) y la barra de estado mientras no tenga nada que mostrar; si hay un aviso, un error
        o trabajo en curso (p. ej. al abrir un archivo) la barra de estado vuelve a aparecer.
        Con el visor delante todo queda como estaba. Solo cambia la distribución (grid_remove / grid).
        """
        if self._workspace_active:
            # Remove tiene su propio mensaje y barra de carga: sin encabezado, navegación ni barra de estado.
            self._header.grid_remove()
            self._nav_bar.grid_remove()
            self._status_panel.grid_remove()
            return
        if self._start_view is None:
            self._header.grid()  # restaura lo que ocultó un workspace (sin pantalla de inicio no hay más lógica)
            self._status_panel.grid()
            return
        start_front = self._start_front()
        home = self._navigation.can_go_home(self._has_document)
        back = self._navigation.can_go_back(self._has_document)
        self._nav_bar.set_mode(home=home, back=back)
        if home or back:
            self._nav_bar.grid()
        else:
            self._nav_bar.grid_remove()
        if start_front:
            self._header.grid_remove()
        else:
            self._header.grid()
        status_needed = (not start_front) or self._status_message_shown or self._status_busy
        if status_needed:
            self._status_panel.grid()
        else:
            self._status_panel.grid_remove()
        if start_front:
            bottom = 8 if status_needed else 16
            top = 8 if back else 16  # la flecha de regreso ocupa la fila de arriba
            self._start_view.grid_configure(pady=(top, bottom))
        else:
            self._start_view.grid_configure(pady=8)

    def _on_interaction_changed(self) -> None:
        """``InteractionState`` avisa (entrar/salir de un workspace, procesar...)."""
        self._refresh_controls()
        if self._remove_view is not None and not self._workspace_active:
            self._release_remove()  # el workspace terminó (OK, Cancelar o cierre)
        self._sync_layout()

    def _release_remove(self) -> None:
        """Fin de la sesión de Remove: destruye el marco, suelta las referencias, restaura la vista y el foco."""
        view, self._remove_view = self._remove_view, None
        self._remove = None
        if view is not None:
            try:
                view.destroy()  # idempotente: el controlador ya lo cerró
            except tk.TclError:
                pass
        self._sync_center_view()
        try:
            self.focus_set()  # D5: el foco vuelve a la ventana principal
        except tk.TclError:
            pass

    def _unless_workspace(self, action):
        """Atajo de archivo: con Remove abierto solo el aviso sonoro del workspace (sin texto ni acción)."""

        def run() -> None:
            if self._workspace_active:
                if self._remove_view is not None:
                    self._remove_view.alert()
                return
            action()

        return run

    def _refresh_controls(self) -> None:
        """Lleva a la GUI lo que dice ``InteractionState``: menú y navegación del visor."""
        can = self._controller.can
        has_image = self._snapshot is not None
        files = self._file_controller
        self._menu.set_state(
            can_open=files is not None and can(Action.OPEN_IMAGE),
            can_save=files is not None and files.has_document and can(Action.SAVE),
            can_use_tools=has_image and can(Action.OPEN_TOOL),
        )
        self._image_panel.set_navigation_enabled(zoom=can(Action.ZOOM), pan=can(Action.PAN))
        # Cambiar de vista no toca el documento, pero no se ofrece mientras algo está en curso
        # (abrir, guardar, procesar o la sesión de Remove).
        self._nav_bar.set_enabled(can(Action.OPEN_IMAGE))

    def _poll(self) -> None:
        try:
            self._controller.process_pending()
            if self._start_controller is not None:
                self._start_controller.process_pending()  # miniaturas y lista de recientes
        finally:
            if not self._closed:
                self.after(_POLL_MS, self._poll)
