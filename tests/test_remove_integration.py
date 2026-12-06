"""Etapa B2: Remove integrado en ``MainWindow`` (``RemoveWorkspace`` dentro de la ventana principal).

Dos bloques:
  1. ESTÁTICO (sin Tk; se ejecuta en cualquier entorno): lee ``gui/main_window.py`` con ``ast``.
  2. GRÁFICO (necesita CustomTkinter y pantalla; se omite sin ellos): ``MainWindow`` real + sesión real de
     ``RemoveController`` con una «IA» controlable, con y sin pantalla de inicio. Solo se declaran aprobadas
     las que se ejecutan.
"""
from __future__ import annotations

import ast
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.controllers.design_controller import StatusLevel
from tests.test_remove_controller import GatedRemover, lumine_free
from tools.remove import RemoveController, RemoveState

ROOT = Path(__file__).resolve().parent.parent
MAIN_WINDOW = ROOT / "gui" / "main_window.py"
TREE = ast.parse(MAIN_WINDOW.read_text(encoding="utf-8"))


# =============================================================== 1. ESTÁTICO (sin Tk)
def _method(name: str) -> ast.FunctionDef:
    cls = next(n for n in ast.walk(TREE) if isinstance(n, ast.ClassDef) and n.name == "MainWindow")
    return next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == name)


def _body_without_doc(fn: ast.FunctionDef) -> list[ast.stmt]:
    body = list(fn.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
        body = body[1:]
    return body


def _calls(node: ast.AST, name: str) -> list[ast.Call]:
    return [
        n for n in ast.walk(node)
        if isinstance(n, ast.Call) and (getattr(n.func, "id", None) == name or getattr(n.func, "attr", None) == name)
    ]


def _importers_of_the_workspace(paths):
    """Archivos que IMPORTAN el workspace (los docstrings que lo nombran no cuentan)."""
    found = []
    for path in paths:
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module == "tools.remove.workspace":
                found.append(path.relative_to(ROOT).as_posix())
    return found


def test_main_window_uses_the_workspace_and_no_longer_the_dialog_window():
    imported = {a.name for n in ast.walk(TREE) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "RemoveWorkspace" in imported and "RemoveDialog" not in imported
    assert "ask_discard_changes" in imported  # la confirmación de descarte, de su propio módulo
    sources = {n.module for n in ast.walk(TREE) if isinstance(n, ast.ImportFrom)}
    assert "gui.components.discard_dialog" in sources and "tools.remove.workspace" in sources
    assert not [m for m in sources if m and ("remove.dialog" in m or "window_policy" in m)]
    text = MAIN_WINDOW.read_text(encoding="utf-8")
    assert "_remove_dialog" not in text and "refuse_close" not in text and ".lift()" not in text


def test_the_workspace_is_created_in_one_place_in_the_central_cell():
    (create,) = _calls(TREE, "RemoveWorkspace")
    assert ast.unparse(create.args[0]) == "self" and ast.unparse(create.args[1]) == "session"
    grids = [c for c in _calls(_method("_on_remove"), "grid") if ast.unparse(c.func.value) == "view"]
    (grid,) = grids
    kw = {k.arg: ast.literal_eval(k.value) for k in grid.keywords}
    assert kw == {"row": 1, "column": 0, "sticky": "nsew"}


def test_workspace_active_is_read_from_interaction_state_with_no_parallel_flag():
    prop = _method("_workspace_active")
    assert any(ast.unparse(d) == "property" for d in prop.decorator_list)
    (ret,) = [n for n in _body_without_doc(prop)]
    assert ast.unparse(ret) == "return self._controller.interaction.workspace is not None"
    assigned = {
        ast.unparse(t) for n in ast.walk(TREE) if isinstance(n, ast.Assign) for t in n.targets
        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self"
    }
    assert not {a for a in assigned if "workspace_open" in a or "remove_active" in a or "remove_open" in a}


@pytest.mark.parametrize("name", ["show_start", "show_editor"])
def test_navigation_is_protected_while_a_workspace_is_active(name):
    first = _body_without_doc(_method(name))[0]
    assert isinstance(first, ast.If) and ast.unparse(first.test) == "self._workspace_active"
    assert ast.unparse(first.body[0]).startswith("return")


def test_x_of_lumine_asks_the_controller_to_close_remove_without_duplicating_its_logic():
    fn = _method("_on_close")
    (req,) = _calls(fn, "request_close")
    assert "ask_discard_changes" in ast.unparse(req)
    code = ast.unparse(fn)
    for forbidden in ("has_pending_changes", "has_layer_changes", "cancel(", "can_ok", "PROCESSING"):
        assert forbidden not in code  # la decisión es del controlador
    assert not _calls(fn, "exit_application") or "request_exit" in code


def test_layout_hides_header_navigation_and_status_before_any_other_rule():
    first = _body_without_doc(_method("_sync_layout"))[0]
    assert isinstance(first, ast.If) and ast.unparse(first.test) == "self._workspace_active"
    hidden = {ast.unparse(c.func.value) for c in _calls(first, "grid_remove")}
    assert hidden == {"self._header", "self._nav_bar", "self._status_panel"}
    assert isinstance(first.body[-1], ast.Return)


def test_center_view_never_raises_start_or_editor_over_the_workspace():
    first = _body_without_doc(_method("_sync_center_view"))[0]
    assert isinstance(first, ast.If) and ast.unparse(first.test) == "self._workspace_active"
    assert "tkraise" in ast.unparse(first) and "_start_view.tkraise" not in ast.unparse(first)
    assert "_image_panel.tkraise" not in ast.unparse(first)


def test_the_three_file_shortcuts_go_through_the_workspace_guard():
    (bind,) = [c for c in _calls(_method("_build_menu"), "bind_file_shortcuts")]
    wrapped = {k.arg: ast.unparse(k.value) for k in bind.keywords}
    assert wrapped == {
        "on_open": "self._unless_workspace(open_action)",
        "on_save": "self._unless_workspace(save_action)",
        "on_save_as": "self._unless_workspace(save_as_action)",
    }
    guard = ast.unparse(_method("_unless_workspace"))
    assert "alert()" in guard and "self._workspace_active" in guard


def test_leaving_the_workspace_releases_the_frame_references_and_restores_focus():
    changed = ast.unparse(_method("_on_interaction_changed"))
    assert "self._workspace_active" in changed and "_release_remove()" in changed
    release = ast.unparse(_method("_release_remove"))
    for needed in ("self._remove_view", "self._remove = None", "view.destroy()", "self.focus_set()",
                   "self._sync_center_view()"):
        assert needed in release, needed
    assert "(self._remove_view, None)" in release  # la referencia se toma y se suelta en una sola asignación
    subscribe = [c for c in _calls(_method("__init__"), "subscribe")]
    assert len(subscribe) == 1 and "_on_interaction_changed" in ast.unparse(subscribe[0])


def test_a_single_session_and_frame_at_a_time_and_failures_do_not_leave_lumine_blocked():
    code = ast.unparse(_method("_on_remove"))
    assert "if self._remove is not None" in code and "session.close()" in code and "raise" in code


def test_production_code_only_main_window_references_the_workspace():
    paths = list((ROOT / "gui").rglob("*.py")) + list((ROOT / "app").rglob("*.py")) + [ROOT / "main.py"]
    assert _importers_of_the_workspace(paths) == ["gui/main_window.py"]


# =============================================================== 2. GRÁFICO (necesita Tk)
TITLE = "Lumine Creative"
CTRL, CTRL_SHIFT = 0x4, 0x5


@pytest.fixture(params=["sin_inicio", "con_inicio"])
def app(request, tmp_path, monkeypatch, tk_gc_on_main_thread):
    ctk = pytest.importorskip("customtkinter", reason="sin CustomTkinter")
    import tkinter as tk

    from PIL import Image

    import gui.main_window as main_window
    from app.application import build_controllers, build_start_controller
    from config.settings import Settings
    from gui.main_window import MainWindow
    from tools.remove import workspace as workspace_module

    settings = Settings(output_dir=tmp_path / "descargas", app_title=TITLE)
    try:
        design, files = build_controllers(settings)
        start = build_start_controller(settings, files) if request.param == "con_inicio" else None
        win = MainWindow(design, settings, files, start)
    except tk.TclError:
        pytest.skip("sin display")
    design.attach_view(win)
    files.attach_view(win)
    op = GatedRemover()
    design._service._registry.register("remove_background", lambda: op)  # la «IA» controlable
    calls = SimpleNamespace(open=[], save=[], discard=[], played=[], focus=[])
    answers = SimpleNamespace(discard=False)
    monkeypatch.setattr(main_window, "ask_image_path", lambda extensions, parent=None: calls.open.append(1))
    monkeypatch.setattr(main_window, "ask_save_path", lambda suggestion, parent=None: calls.save.append(1))
    monkeypatch.setattr(
        main_window, "ask_discard_changes", lambda parent: calls.discard.append(parent) or answers.discard
    )
    monkeypatch.setattr(workspace_module, "play_warning_sound", lambda fallback=None: calls.played.append(1) or True)
    src = tmp_path / "origen"
    src.mkdir()
    img = Image.new("RGB", (40, 20), "teal")
    path = src / "foto.png"
    img.save(path)
    env = SimpleNamespace(
        win=win, design=design, files=files, op=op, calls=calls, answers=answers, path=path,
        with_start=start is not None, ctk=ctk,
    )
    settle(env)
    files.open_path(path)
    settle(env)
    env.doc = design._service.snapshot()
    yield env
    if not win._closed:
        win.exit_application()


def settle(env, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        env.win.update()
        env.design.process_pending()
        if not env.design.is_busy:
            env.win.update()
            return
        time.sleep(0.01)
    raise AssertionError("timeout")


def pump(env, seconds=0.2):
    end = time.time() + seconds
    while time.time() < end:
        env.win.update()
        time.sleep(0.01)


def pump_until(env, condition, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        env.win.update()
        env.design.process_pending()
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("tiempo agotado")


def open_remove(env):
    env.win._menu.tools_menu.invoke(0)  # «Quitar fondo», como el usuario
    env.win.update()
    return env.win._remove_view


def finish_run(env):
    env.op.gate.set()
    env.win._remove.run()
    pump_until(env, lambda: env.win._remove.state is RemoveState.COMPLETED)


def shown(widget):
    return bool(widget.winfo_ismapped())


def children_of_type(env, cls):
    out, stack = [], list(env.win.winfo_children())
    while stack:
        w = stack.pop()
        if isinstance(w, cls):
            out.append(w)
        stack.extend(w.winfo_children())
    return out


def key_in(widget, keysym, state):
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def document_unchanged(env):
    now = env.design._service.snapshot()
    return (
        now.image is env.doc.image
        and (now.source_path, now.operations, now.status) == (env.doc.source_path, env.doc.operations, env.doc.status)
    )


# ---- apertura y salida ----
def test_remove_opens_integrated_in_the_main_window_without_any_independent_window(app):
    from tools.remove.workspace import RemoveWorkspace

    view = open_remove(app)
    win = app.win
    assert isinstance(view, RemoveWorkspace) and view.master is win and view._alive
    assert not isinstance(view, app.ctk.CTkToplevel)
    info = view.grid_info()
    assert int(info["row"]) == 1 and int(info["column"]) == 0 and set(info["sticky"]) == set("nsew")  # Tk normaliza el orden ("nesw")
    assert children_of_type(app, RemoveWorkspace) == [view]
    assert children_of_type(app, app.ctk.CTkToplevel) == []  # ninguna ventana independiente
    assert win._remove.state is RemoveState.READY and app.design.interaction.workspace == "remove_background"
    assert not app.op.calls and shown(view)


def test_header_navigation_and_status_bar_are_hidden_while_remove_is_active_and_restored_after(app):
    win = app.win
    assert shown(win._header) and shown(win._status_panel)  # partida: el editor delante
    view = open_remove(app)
    pump(app, 0.1)
    assert not shown(win._header) and not shown(win._nav_bar) and not shown(win._status_panel)
    win.show_status("aviso mientras Remove está abierto", StatusLevel.WARNING)
    win.set_busy(True)
    win.set_busy(False)
    pump(app, 0.1)
    assert not shown(win._header) and not shown(win._status_panel)  # nada los vuelve a mostrar
    win._remove.cancel()
    pump(app, 0.1)
    assert shown(win._header) and shown(win._status_panel)  # diseño normal restaurado
    assert shown(win._nav_bar) == app.with_start  # con inicio hay 🏠; sin él no hay a dónde ir
    assert not view.winfo_exists()


def test_entering_remove_clears_the_main_status_once_and_only_after_the_session_exists():
    code = _method("_on_remove")
    clears = [c for c in _calls(code, "show_status") if ast.unparse(c.func) == "self.show_status"]
    assert [ast.unparse(c) for c in clears] == ["self.show_status('', StatusLevel.INFO)"]
    text = ast.unparse(code)
    assert text.index("= (session, view)") < text.index("self.show_status")
    assert text.index("session.close()") < text.index("self.show_status")  # un fallo al construir no borra nada


def main_status_text(env):
    return env.win._status_panel._label.cget("text")


@pytest.mark.parametrize("level", [StatusLevel.WARNING, StatusLevel.ERROR])
def test_an_earlier_warning_or_error_does_not_come_back_after_cancelling_remove(app, level):
    win = app.win
    win.show_status("aviso anterior de Lumine", level)
    win.update()
    assert "aviso anterior" in main_status_text(app)  # partida: visible
    open_remove(app)
    pump(app, 0.1)
    assert main_status_text(app) == ""  # al entrar se limpia
    win._remove.cancel()
    pump(app, 0.1)
    assert shown(win._status_panel) and main_status_text(app) == "" and win._status_message_shown is False


@pytest.mark.parametrize("level", [StatusLevel.WARNING, StatusLevel.ERROR])
def test_an_earlier_warning_or_error_does_not_come_back_after_confirming_remove(app, level):
    win = app.win
    win.show_status("aviso anterior de Lumine", level)
    view = open_remove(app)
    finish_run(app)
    view._ok_button.invoke()
    pump(app, 0.1)
    assert win._remove is None and len(app.design._service.snapshot().operations) == 1
    assert "aviso anterior" not in main_status_text(app) and win._status_message_shown is False


def test_the_messages_of_remove_go_to_its_own_space_and_never_to_the_main_status_bar(app):
    win = app.win
    view = open_remove(app)
    pump(app, 0.1)
    app.op.started.clear()
    app.op.gate.clear()
    win._remove.run()
    assert app.op.started.wait(5)
    # El controlador de Remove emite su propio texto de etapa (INFO: «Eliminando fondo…», que la vista
    # muestra en blanco) cuando llega el progreso de RMBG; el último mensaje manda. Se espera a que ese
    # progreso ya haya llegado para que no borre después los mensajes de la prueba.
    pump_until(app, lambda: win._remove._last_progress_text is not None)
    pump(app, 0.1)
    win._remove.show_status("aviso propio de Remove", StatusLevel.WARNING)
    assert "aviso propio" in view._message.cget("text")
    win._remove.show_status("error propio de Remove", StatusLevel.ERROR)
    pump(app, 0.1)
    assert main_status_text(app) == "" and win._status_message_shown is False and not win._status_busy
    assert "error propio" in view._message.cget("text")  # el último, en el espacio de Remove
    app.op.gate.set()
    pump_until(app, lambda: win._remove.state is RemoveState.COMPLETED)
    assert main_status_text(app) == ""
    win._remove.cancel()
    pump(app, 0.1)
    assert main_status_text(app) == ""  # ni siquiera tras salir


def test_cancel_returns_to_the_editor_destroys_the_frame_and_keeps_the_document(app, monkeypatch):
    win = app.win
    spy = []
    monkeypatch.setattr(win, "focus_set", lambda: spy.append(1))
    view = open_remove(app)
    session = win._remove
    view._cancel_button.invoke()
    pump(app, 0.1)
    assert session.state is RemoveState.CLOSED and not view._alive and not view.winfo_exists()
    assert win._remove is None and win._remove_view is None
    assert spy == [1]  # D5: el foco vuelve a la ventana principal
    assert document_unchanged(app) and app.design._service.snapshot().operations == () and lumine_free(app)
    assert win._navigation.visible(True).value == "editor"  # el editor, no el inicio
    assert win._snapshot is not None


def test_ok_applies_the_result_closes_remove_and_shows_it_in_the_editor(app):
    win = app.win
    view = open_remove(app)
    finish_run(app)
    view._ok_button.invoke()
    pump(app, 0.1)
    assert not view.winfo_exists() and win._remove is None and win._remove_view is None
    current = app.design._service.snapshot()
    assert len(current.operations) == 1 and current.image is not app.doc.image  # el documento SÍ cambió (OK)
    assert win._snapshot.image is current.image and win._snapshot.operations == current.operations
    assert shown(win._header) and shown(win._status_panel) and lumine_free(app)


# ---- X de Lumine (D1) ----
def test_x_of_lumine_without_pending_changes_closes_remove_like_cancel_and_not_lumine(app):
    win = app.win
    view = open_remove(app)
    win._on_close()
    pump(app, 0.1)
    assert app.calls.discard == []  # sin cambios pendientes no se pregunta
    assert win._remove is None and not view.winfo_exists() and not win._closed
    assert document_unchanged(app) and lumine_free(app)


def test_x_of_lumine_with_a_pending_result_uses_the_existing_confirmation(app):
    win = app.win
    view = open_remove(app)
    finish_run(app)
    app.answers.discard = False  # «Seguir editando»
    win._on_close()
    assert app.calls.discard == [win]  # la confirmación existente, sobre la ventana principal
    assert view._alive and win._remove.state is RemoveState.COMPLETED and win._remove.can_ok and not win._closed
    assert document_unchanged(app) and app.design.interaction.workspace == "remove_background"
    app.answers.discard = True  # «Descartar cambios y cerrar»
    win._on_close()
    pump(app, 0.1)
    assert len(app.calls.discard) == 2 and win._remove is None and not view.winfo_exists() and not win._closed
    assert document_unchanged(app) and lumine_free(app)


def test_x_and_exit_during_rmbg_only_play_the_warning_sound_and_never_leave_remove(app):
    win = app.win
    view = open_remove(app)
    app.op.started.clear()
    win._remove.run()
    assert app.op.started.wait(5)
    pump(app, 0.1)
    win._on_close()  # la X
    win._on_close()  # «Salir» del menú llama a la misma función (``MenuCallbacks(exit=self._on_close)``)
    pump(app, 0.1)
    assert len(app.calls.played) == 2 and app.calls.discard == []
    assert view._alive and win._remove.state is RemoveState.PROCESSING and not win._closed
    app.op.gate.set()
    pump_until(app, lambda: win._remove.state is RemoveState.COMPLETED)
    assert view._alive and document_unchanged(app)


def test_a_second_close_request_while_the_confirmation_is_open_is_ignored(app, monkeypatch):
    import gui.main_window as main_window

    win = app.win
    open_remove(app)
    finish_run(app)
    asked, nested = [], []

    def ask(parent):
        asked.append(parent)
        win._on_close()  # petición anidada mientras la confirmación está abierta
        nested.append(len(asked))
        return False

    monkeypatch.setattr(main_window, "ask_discard_changes", ask)
    win._on_close()
    assert len(asked) == 1 and nested == [1] and win._remove_close_pending is False


# ---- navegación (D5, D7) ----
def test_home_and_back_do_nothing_while_remove_is_active(app):
    win = app.win
    open_remove(app)
    before = win._navigation.visible(True)
    win.show_start()
    win.show_editor()
    win.show_document()
    pump(app, 0.1)
    assert win._navigation.visible(True) is before and not shown(win._nav_bar)
    # Inicio, el visor y Remove comparten la celda y siguen "mapeados" aunque estén tapados
    # (``winfo_ismapped`` no distingue): lo que importa es qué hay DELANTE en el orden de apilado.
    stacked = [c for c in win.winfo_children() if c in (win._image_panel, win._start_view, win._remove_view)]
    assert stacked[-1] is win._remove_view
    assert shown(win._remove_view)


def test_home_and_back_work_normally_again_once_remove_is_closed(app):
    win = app.win
    if win._start_view is None:
        pytest.skip("sin pantalla de inicio no hay a dónde navegar")
    open_remove(app)
    win.show_start()  # ignorado mientras Remove está activo
    win._remove.cancel()
    pump(app, 0.1)
    assert win._remove_view is None and win._remove is None

    def front():
        return [c for c in win.winfo_children() if c in (win._image_panel, win._start_view)][-1]

    win.show_start()
    win.update()
    assert front() is win._start_view
    win.show_editor()
    win.update()
    assert front() is win._image_panel


# ---- atajos (D6) ----
@pytest.mark.parametrize("keysym,state,what", [("o", CTRL, "open"), ("s", CTRL, "save"), ("S", CTRL_SHIFT, "save")])
def test_file_shortcuts_are_blocked_with_remove_active_and_only_the_sound_plays(app, keysym, state, what):
    win = app.win
    view = open_remove(app)
    status_before = win._status_panel._label.cget("text")
    for widget in (view._viewer.view_area, view):  # las teclas de widgets DENTRO del workspace llegan a la ventana
        app.calls.played.clear()
        key_in(widget, keysym, state)
        assert len(app.calls.played) == 1
    assert getattr(app.calls, what) == []  # ningún diálogo de abrir/guardar
    assert document_unchanged(app) and win._status_panel._label.cget("text") == status_before
    assert not shown(win._header) and not shown(win._status_panel)  # sin texto ni cambio de layout
    assert win._remove.state is RemoveState.READY


def test_shortcuts_work_again_after_leaving_remove(app):
    win = app.win
    open_remove(app)
    win._remove.cancel()
    pump(app, 0.1)
    app.calls.played.clear()
    key_in(win, "o", CTRL)
    assert app.calls.open == [1] and app.calls.played == []


# ---- ciclo de vida (D3) ----
def test_no_stale_subscriptions_callbacks_or_duplicate_instances(app):
    from tools.remove.workspace import RemoveWorkspace

    win = app.win
    observers = lambda: len(app.design.interaction._observers)  # noqa: E731
    base = observers()
    first = open_remove(app)
    assert observers() == base + 1  # solo la del workspace
    win._on_remove()  # una segunda petición no crea otro marco ni otra sesión
    win._menu.tools_menu.invoke(0)
    pump(app, 0.1)
    assert children_of_type(app, RemoveWorkspace) == [first] and observers() == base + 1
    start_run = app.op.started
    start_run.clear()
    app.op.gate.clear()
    win._remove.run()
    assert start_run.wait(5)
    pump(app, 0.1)
    app.op.gate.set()
    pump_until(app, lambda: win._remove.state is RemoveState.COMPLETED)
    win._remove.cancel()
    pump(app, 0.1)
    assert first._alive is False and first._bar_job is None and observers() == base
    assert children_of_type(app, RemoveWorkspace) == [] and win._remove is None and win._remove_view is None
    win.update()
    app.design.process_pending()
    win._on_interaction_changed()  # un aviso tardío no toca nada
    second = open_remove(app)  # una nueva sesión crea un marco nuevo
    assert second is not first and children_of_type(app, RemoveWorkspace) == [second] and observers() == base + 1
    win._remove.cancel()
    pump(app, 0.1)
    assert observers() == base


def test_a_failure_building_the_frame_does_not_leave_lumine_blocked(app, monkeypatch):
    import gui.main_window as main_window

    def boom(*args, **kwargs):
        raise RuntimeError("no se pudo construir")

    monkeypatch.setattr(main_window, "RemoveWorkspace", boom)
    with pytest.raises(RuntimeError):
        app.win._on_remove()
    pump(app, 0.1)
    assert lumine_free(app) and app.win._remove is None and app.win._remove_view is None
    assert shown(app.win._header) and shown(app.win._status_panel)


def test_main_window_never_modifies_the_document_while_remove_is_open(app):
    open_remove(app)
    finish_run(app)
    app.win._remove.layers.new_layer()
    pump(app, 0.1)
    assert document_unchanged(app)


# ---- cobertura que antes daba la ventana flotante ----
def test_x_with_only_layer_changes_asks_and_a_selection_alone_does_not(app):
    win = app.win
    view = open_remove(app)
    base = win._remove.layers.stack.base_id
    view._layers_panel.row_widget(base).activate()  # solo selección: cierra sin preguntar
    win._on_close()
    pump(app, 0.1)
    assert app.calls.discard == [] and win._remove is None and document_unchanged(app)
    view = open_remove(app)
    view._layers_panel.new_button.invoke()  # un cambio de capas sí cuenta
    pump(app, 0.1)
    app.answers.discard = False
    win._on_close()
    assert app.calls.discard == [win] and view._alive and win._remove.has_layer_changes
    app.answers.discard = True
    win._on_close()
    pump(app, 0.1)
    assert win._remove is None and not view.winfo_exists() and document_unchanged(app)


windows_only = pytest.mark.skipif(sys.platform != "win32", reason="comportamiento de ventanas de Windows")


@windows_only
def test_minimizing_and_restoring_lumine_with_remove_open_keeps_the_workspace_as_it_was(app):
    win = app.win
    view = open_remove(app)
    finish_run(app)
    shown_image = view._viewer._renderer._source
    win.iconify()
    assert wait_for(app, lambda: win.state() == "iconic")  # se minimiza toda la aplicación: no hay otra ventana
    assert children_of_type(app, app.ctk.CTkToplevel) == []
    win.deiconify()
    assert wait_for(app, lambda: win.state() == "normal")
    assert view._alive and shown(view) and view._viewer._renderer._source is shown_image
    assert win._remove.state is RemoveState.COMPLETED and win._remove.can_ok and document_unchanged(app)


@windows_only
def test_maximizing_and_restoring_lumine_resizes_the_workspace_with_it(app):
    win = app.win
    view = open_remove(app)
    win.update()
    before = (view.winfo_width(), view.winfo_height())
    win.state("zoomed")
    assert wait_for(app, lambda: win.state() == "zoomed")
    assert view.winfo_width() >= before[0] and view.winfo_height() >= before[1] and shown(view)
    win.state("normal")
    assert wait_for(app, lambda: win.state() == "normal")
    assert shown(view) and view._alive


def wait_for(env, condition, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        env.win.update()
        if condition():
            return True
        time.sleep(0.02)
    return condition()
