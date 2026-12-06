"""Etapa B1: ``RemoveWorkspace`` (marco de Remove) en aislamiento, sin conectar a ``MainWindow``.

Dos bloques:
  1. ESTÁTICO (sin Tk ni CustomTkinter; se ejecuta en cualquier entorno): lee el código de
     ``tools/remove/workspace.py`` con ``ast``.
  2. GRÁFICO (necesita CustomTkinter y pantalla; se omite sin ellos): sesión real de ``RemoveController`` con
     una «IA» controlable, con la misma «IA» controlable de ``test_remove_controller.py``. Solo se declaran aprobadas las que se ejecutan.
"""
from __future__ import annotations

import ast
import time
import types
from pathlib import Path

import pytest

from tests.test_remove_controller import Env, FakeIO, GatedRemover, MainView, lumine_free
from app.controllers.design_controller import DesignController, StatusLevel
from app.services.processing_service import ProcessingService
from app.services.task_runner import BackgroundTaskRunner
from app.services.tool_registry import ToolRegistry
from core.design_engine import DesignEngine
from tools.remove import RemoveController, RemoveState

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE_PATH = ROOT / "tools" / "remove" / "workspace.py"
SOURCE = WORKSPACE_PATH.read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
CONTROLLER_TREE = ast.parse((ROOT / "tools" / "remove" / "controller.py").read_text(encoding="utf-8"))


# =============================================================== 1. ESTÁTICO (sin Tk)
def _strip_docstrings(tree: ast.AST) -> ast.AST:
    """Copia del árbol sin docstrings: los textos explicativos no cuentan como código."""
    tree = ast.parse(ast.unparse(tree))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                body.pop(0)
                if not body:
                    body.append(ast.Pass())
    return tree


CODE = _strip_docstrings(TREE)
CODE_TEXT = ast.unparse(CODE)


def calls(name: str) -> list[ast.Call]:
    return [
        n for n in ast.walk(CODE)
        if isinstance(n, ast.Call) and (getattr(n.func, "id", None) == name or getattr(n.func, "attr", None) == name)
    ]


def grid_of(receiver: str) -> list[ast.Call]:
    return [c for c in calls("grid") if ast.unparse(c.func.value) == receiver]


def kw(call: ast.Call, key: str):
    for k in call.keywords:
        if k.arg == key:
            return ast.literal_eval(k.value)
    return None


def _class(tree: ast.AST, name: str) -> ast.ClassDef:
    return next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == name)


def _signature(fn: ast.FunctionDef) -> tuple[list[str], list[str]]:
    a = fn.args
    return [x.arg for x in a.args if x.arg != "self"], [x.arg for x in a.kwonlyargs]


def test_the_workspace_is_a_frame_not_a_window():
    cls = _class(TREE, "RemoveWorkspace")
    assert [ast.unparse(b) for b in cls.bases] == ["ctk.CTkFrame"]
    assert "CTkToplevel" not in CODE_TEXT and "Toplevel" not in CODE_TEXT and "tk.Tk" not in CODE_TEXT


def test_it_implements_every_method_of_the_remove_view_contract_with_the_same_signature():
    protocol = _class(CONTROLLER_TREE, "RemoveView")
    methods = {n.name: n for n in protocol.body if isinstance(n, ast.FunctionDef)}
    assert set(methods) == {"show_image", "show_status", "set_busy", "state_changed", "alert", "close"}
    cls = _class(TREE, "RemoveWorkspace")
    own = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}
    for name, expected in methods.items():
        assert name in own, f"falta {name}"
        assert _signature(own[name]) == _signature(expected), name


@pytest.mark.parametrize(
    "forbidden",
    [
        "transient", "geometry", "minsize", "maxsize", "resizable", "protocol", "grab_set", "grab_release",
        "grab_current", "enable_maximize", "iconify", "deiconify", "withdraw", "overrideredirect", "wm_attributes",
        "attributes", "state", "zoomed", "title", "iconbitmap", "wait_window", "wait_visibility",
    ],
)
def test_it_has_no_window_mechanisms(forbidden):
    # ``state`` solo aparece como argumento de ``configure(state=...)`` de los botones, nunca como llamada.
    assert not calls(forbidden), f"el marco no debe llamar a {forbidden}()"


def test_it_has_no_deferred_window_setup_and_only_the_progress_bar_uses_after():
    afters = calls("after")
    assert len(afters) == 1 and ast.unparse(afters[0].args[1]) == "self._bar_tick"  # el ÚNICO ``after``: la barra
    assert "_SETUP_DELAY_MS" not in CODE_TEXT and "_setup_job" not in CODE_TEXT and "_finish_window_setup" not in CODE_TEXT


def test_it_has_no_close_button_of_its_own_and_no_duplicated_discard_confirmation():
    for forbidden in ("_on_close_request", "ask_discard_changes", "DiscardChangesDialog", "request_close", "refuse_close"):
        assert forbidden not in CODE_TEXT
    assert not [c for c in calls("bind") if "Delete" in ast.unparse(c)]


def test_it_does_not_depend_on_the_main_window_nor_on_the_document():
    imported = set()
    for n in ast.walk(CODE):
        if isinstance(n, ast.ImportFrom):
            imported.add(n.module)
            imported.update(f"{n.module}.{a.name}" for a in n.names)
        elif isinstance(n, ast.Import):
            imported.update(a.name for a in n.names)
    assert not [m for m in imported if m and ("main_window" in m or "MainWindow" in m)]
    assert not [m for m in imported if m and (m.startswith("core") or m.startswith("app.services"))]
    for forbidden in ("snapshot", "commit_preview", "run_preview", "DocumentState", "replace_document", "service",
                      "MainWindow", "RemoveDialog"):
        assert forbidden not in CODE_TEXT, forbidden


def test_the_view_takes_its_shared_pieces_from_their_own_modules_not_from_the_old_window():
    sources = {n.module: {a.name for a in n.names} for n in ast.walk(CODE) if isinstance(n, ast.ImportFrom)}
    assert {"wait_value", "finish_value"} <= sources["tools.remove.progress_curves"]
    assert sources["gui.components.alerts"] == {"play_warning_sound"}
    assert not [m for m in sources if m and ("remove.dialog" in m or "window_policy" in m)]


def test_there_is_a_single_image_panel_and_a_single_layers_panel_with_the_integrated_layout():
    assert len(calls("ImagePanel")) == 1 and len(calls("LayersPanel")) == 1
    (panel,) = calls("LayersPanel")
    assert ast.unparse(panel.args[1]) == "controller.layers"
    (lg,) = grid_of("self._layers_panel")
    assert kw(lg, "column") == 1 and kw(lg, "row") == 0 and kw(lg, "sticky") == "ns"
    (vg,) = grid_of("self._viewer")
    assert kw(vg, "column") == 0 and kw(vg, "row") == 0 and kw(vg, "sticky") == "nsew"
    (bg,) = grid_of("bottom")
    assert kw(bg, "row") == 1 and kw(bg, "column") == 0 and kw(bg, "columnspan") == 2


def test_it_does_not_place_itself_and_does_not_duplicate_layer_logic():
    assert not grid_of("self") and not calls("pack")  # el anfitrión lo coloca
    assert [ast.unparse(c.func.value) for c in calls("place")] == ["self._progress"]  # solo la barra usa ``place``
    for forbidden in ("layers.set_enabled", "LayerStack", "compose(", "can_new", "layers.select", "layers.stack"):
        assert forbidden not in CODE_TEXT


def test_the_session_connection_follows_the_controller_contract():
    assert [ast.unparse(c.args[0]) for c in calls("attach_view")] == ["self"]
    assert len(calls("subscribe")) == 1
    for button, callback in (("Quitar fondo", "controller.run"), ("Cancelar", "controller.cancel"), ("OK", "controller.ok")):
        found = [c for c in calls("SecondaryButton") + calls("PrimaryButton")
                 if ast.unparse(c.args[1]) == repr(button) and ast.unparse(c.args[2]) == callback]
        assert len(found) == 1, button


def test_destroy_is_idempotent_by_construction():
    cls = _class(TREE, "RemoveWorkspace")
    destroy = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "destroy")
    first = destroy.body[1]  # tras el docstring
    assert isinstance(first, ast.If) and ast.unparse(first.test) == "self._alive"
    assert "self._alive = False" in ast.unparse(first) and "self._unsubscribe()" in ast.unparse(first)


def test_the_old_window_modules_are_gone_and_only_the_main_window_uses_the_workspace():
    users = []
    for path in list((ROOT / "gui").rglob("*.py")) + list((ROOT / "app").rglob("*.py")) + [ROOT / "main.py"]:
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom) and n.module == "tools.remove.workspace":
                users.append(path.relative_to(ROOT).as_posix())
    assert users == ["gui/main_window.py"]  # integrado en la ventana principal, y solo ahí
    assert not (ROOT / "tools" / "remove" / "dialog.py").exists()
    assert not (ROOT / "tools" / "remove" / "window_policy.py").exists()


# =============================================================== 2. GRÁFICO (necesita Tk)
@pytest.fixture
def env(tmp_path):
    ctk = pytest.importorskip("customtkinter", reason="sin CustomTkinter")
    try:
        root = ctk.CTk()
    except Exception as exc:
        pytest.skip(f"sin pantalla: {exc}")
    e = Env()
    e.root = root
    e.op = GatedRemover()
    registry = ToolRegistry()
    registry.register("remove_background", lambda: e.op)
    e.service = ProcessingService(DesignEngine(FakeIO()), registry, tmp_path)
    e.design = DesignController(e.service, BackgroundTaskRunner())
    e.main = MainView()
    e.design.attach_view(e.main)
    e.service.open_image(tmp_path / "foto.png")
    e.doc = e.service.snapshot()
    e.remove = RemoveController(e.design)
    assert e.remove.open()
    try:
        import tools.remove.workspace as workspace_module
        root.geometry("980x760")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        e.workspace = workspace_module.RemoveWorkspace(root, e.remove)
        e.workspace.grid(row=0, column=0, sticky="nsew")  # lo coloca el anfitrión (aquí, la prueba)
    except AttributeError as exc:  # el Tk simulado no implementa algunos métodos
        root.destroy()
        pytest.skip(f"Tk simulado incompleto: {exc}")
    e.module = workspace_module
    yield e
    if e.workspace._alive:
        e.workspace.destroy()
    root.destroy()


def option(widget, key):
    try:
        return widget.cget(key)
    except Exception:
        return widget._opts[key]


def pump(env, condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        env.design.process_pending()
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("tiempo agotado")


def enabled(env):
    w = env.workspace
    return tuple(option(b, "state") == "normal" for b in (w._run_button, w._cancel_button, w._ok_button))


def bar_visible(w):
    return w._progress.winfo_manager() == "place"


def wait_hidden(env, timeout=3.0):
    end = time.monotonic() + timeout
    while bar_visible(env.workspace) and time.monotonic() < end:
        env.root.update()
        time.sleep(0.01)
    return not bar_visible(env.workspace)


def start_run(env):
    env.op.started.clear()
    env.op.gate.clear()
    env.remove.run()
    assert env.op.started.wait(5)
    env.root.update()


def finish_run(env):
    env.op.gate.set()
    env.remove.run()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)


def sounds(env, monkeypatch):
    played = []
    monkeypatch.setattr(env.module, "play_warning_sound", lambda fallback=None: played.append(fallback) or True)
    return played


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


# ---- 1. creación · 2. protocolo ----
def test_creation_builds_a_frame_inside_the_host_with_the_original_shown(env):
    import customtkinter as ctk

    w = env.workspace
    assert isinstance(w, ctk.CTkFrame) and not isinstance(w, ctk.CTkToplevel)
    assert w.master is env.root and w._alive
    assert w._viewer.viewport is not None and w._viewer._renderer.checkerboard is True
    assert env.remove.state is RemoveState.READY and env.op.calls == 0


def test_it_implements_the_remove_view_protocol_and_is_attached_to_the_session(env):
    w = env.workspace
    for name in ("show_image", "show_status", "set_busy", "state_changed", "alert", "close"):
        assert callable(getattr(w, name))
    assert env.remove._view is w  # conectado solo, como el diálogo


# ---- 3. imagen · 4. mensajes · 5. controles ----
def test_open_shows_the_original_with_run_and_cancel_enabled_and_ok_disabled(env):
    w = env.workspace
    assert enabled(env) == (True, True, False)
    assert option(w._message, "text") == ""
    assert option(w._run_button, "text") == "Quitar fondo" and option(w._ok_button, "text") == "OK"
    assert w._viewer._renderer._source is not None  # la imagen original está en el visor


def test_show_image_updates_the_viewer(env):
    from PIL import Image

    w = env.workspace
    other = Image.new("RGBA", (10, 7), (1, 2, 3, 255))
    w.show_image(other, keep_view=False)
    assert w._viewer._renderer._source is other


def test_status_messages_only_show_errors_and_warnings(env):
    w = env.workspace
    for level in (StatusLevel.INFO, StatusLevel.SUCCESS):
        w.show_status("texto informativo", level)
        assert option(w._message, "text") == ""
    for level in (StatusLevel.ERROR, StatusLevel.WARNING):
        w.show_status("aviso", level)
        assert option(w._message, "text") == "aviso"


def test_buttons_and_navigation_follow_the_session_state(env):
    w = env.workspace
    env.remove.run()
    assert env.op.started.wait(5)
    assert enabled(env) == (False, True, False) and not w._viewer._zoom_enabled
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    assert enabled(env) == (False, True, True) and w._viewer._zoom_enabled
    assert option(w._message, "text") == ""


def test_no_status_messages_anywhere_but_errors_are_still_reported(env):
    w = env.workspace
    texts = []
    real = w._message.configure
    w._message.configure = lambda **kw: (texts.append(kw.get("text")), real(**kw))[1]
    start_run(env)
    env.remove.show_progress(types.SimpleNamespace(stage="Inferencia", message="procesando", percent=35))
    env.root.update()
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    assert all(not x for x in texts) and option(w._message, "text") == ""
    env.remove.cancel()


def test_errors_are_still_notified_and_a_retry_clears_them(env):
    w = env.workspace
    env.op.fail = True
    env.op.gate.set()
    env.remove.run()
    pump(env, lambda: env.remove.state is RemoveState.ERROR)
    assert "Error" in option(w._message, "text") and not bar_visible(w)
    env.op.fail = False
    start_run(env)
    assert option(w._message, "text") == ""
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)


# ---- 6. barra de progreso ----
def test_the_progress_curves_come_from_the_shared_pure_module(env):
    import tools.remove.progress_curves as curves

    assert env.module.wait_value is curves.wait_value and env.module.finish_value is curves.finish_value
    values = [env.module.wait_value(i * 0.02) for i in range(3000)]
    assert values[0] == 0 and all(b >= a for a, b in zip(values, values[1:])) and max(values) < 1.0
    fill = [env.module.finish_value(0.4, i * 0.02) for i in range(20)]
    assert fill[0] == 0.4 and fill[-1] == 1.0


def test_progress_bar_is_created_once_hidden_on_open_and_reused_every_run(env):
    w = env.workspace
    bar = w._progress
    assert not bar_visible(w) and w._bar_job is None and option(bar, "mode") == "determinate"
    assert bar.master is w and bar.master is not w._viewer
    env.op.fail = True
    env.op.gate.set()
    env.remove.run()
    pump(env, lambda: env.remove.state is RemoveState.ERROR)
    assert not bar_visible(w) and w._bar_job is None
    env.op.fail = False
    start_run(env)
    assert bar_visible(w) and w._progress is bar
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    assert wait_hidden(env) and w._progress is bar and w._bar_job is None


def test_progress_bar_advances_without_resets_then_completes_and_disappears(env):
    w = env.workspace
    seen = []
    real_set = w._progress.set
    w._progress.set = lambda v: (seen.append(v), real_set(v))[1]
    start_run(env)
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        env.root.update()
        time.sleep(0.01)
    assert len(seen) > 15 and all(b >= a for a, b in zip(seen, seen[1:])) and seen[-1] < 1.0
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    assert bar_visible(w) and w._bar_finish_t0 is not None
    assert wait_hidden(env) and w._bar_job is None and 1.0 in seen


def test_progress_bar_on_error_hides_without_completing(env):
    w = env.workspace
    seen = []
    real_set = w._progress.set
    w._progress.set = lambda v: (seen.append(v), real_set(v))[1]
    env.op.fail = True
    env.op.gate.set()
    env.remove.run()
    pump(env, lambda: env.remove.state is RemoveState.ERROR)
    assert not bar_visible(w) and w._bar_job is None and 1.0 not in seen


def test_progress_bar_is_centered_on_the_viewer_and_does_not_move_it(env):
    w = env.workspace
    env.root.update()
    canvas = w._viewer.view_area
    before = (canvas.winfo_width(), canvas.winfo_height(), canvas.winfo_rooty())
    start_run(env)
    cx, cy = canvas.winfo_rootx() + canvas.winfo_width() / 2, canvas.winfo_rooty() + canvas.winfo_height() / 2
    ox = w._progress.winfo_rootx() + w._progress.winfo_width() / 2
    oy = w._progress.winfo_rooty() + w._progress.winfo_height() / 2
    assert abs(ox - cx) <= 2 and abs(oy - cy) <= 2
    assert (canvas.winfo_width(), canvas.winfo_height(), canvas.winfo_rooty()) == before
    assert [x for x in w.winfo_children() if x.winfo_manager() == "place"] == [w._progress]
    env.op.gate.set()


def test_the_bar_is_not_part_of_the_image_the_session_produces(env):
    w = env.workspace
    finish_run(env)
    assert w._progress.master is w and w._progress not in w._viewer.winfo_children()
    expected = env.doc.image.convert("RGBA")
    env.remove.ok()
    out = env.service.snapshot().image.convert("RGBA")
    assert out.convert("RGB").tobytes() == expected.convert("RGB").tobytes()


def test_closing_or_cancelling_leaves_no_bar_animation_running(env):
    w = env.workspace
    start_run(env)
    assert bar_visible(w) and w._bar_job is not None
    env.remove.close()
    assert not w._alive and w._bar_job is None
    env.op.gate.set()


def test_cancelling_during_the_final_fill_leaves_no_animation(env):
    w = env.workspace
    finish_run(env)
    assert bar_visible(w) and w._bar_job is not None
    env.remove.cancel()
    assert not w._alive and w._bar_job is None


def center_of(widget):
    return (widget.winfo_rootx() + widget.winfo_width() / 2, widget.winfo_rooty() + widget.winfo_height() / 2)


def test_progress_bar_is_centered_on_the_image_area_with_the_approved_size_and_follows_resizes(env):
    w = env.workspace
    w.update()
    start_run(env)
    canvas, bar = w._viewer.view_area, w._progress
    (cx, cy), (ox, oy) = center_of(canvas), center_of(bar)
    assert abs(ox - cx) <= 2 and abs(oy - cy) <= 2
    assert abs(bar.winfo_width() - bar._apply_widget_scaling(env.module._BAR_WIDTH)) <= 2
    assert abs(bar.winfo_height() - bar._apply_widget_scaling(env.module._BAR_HEIGHT)) <= 2
    assert env.module._BAR_WIDTH == 189  # ancho aprobado (~5 cm a 96 DPI)
    for geometry in ("1100x800", "820x640", "980x760"):  # redimensionar la ventana anfitriona
        env.root.geometry(geometry)
        w.update()
        time.sleep(0.15)
        w.update()
        (cx, cy), (ox, oy) = center_of(canvas), center_of(bar)
        assert abs(ox - cx) <= 2 and abs(oy - cy) <= 2
    env.op.gate.set()


def wait_laid_out(env, widget, timeout=5.0):
    """Espera a que Tk termine de distribuir y mapear ``widget`` (tamaño real, no el 1x1 inicial).

    Con ``root.geometry(...)`` el gestor de ventanas aplica el tamaño de forma asíncrona (sobre todo en
    Windows): un solo ``update()`` puede dejar al visor en (1, 1) todavía.
    """
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        env.root.update()
        if widget.winfo_ismapped() and widget.winfo_width() > 50 and widget.winfo_height() > 50:
            env.root.update()
            return
        time.sleep(0.01)
    raise AssertionError("el visor no llegó a distribuirse")


def viewer_box(env, canvas):
    """Medidas del visor relativas al marco (no dependen de dónde el gestor de ventanas ponga la ventana)."""
    w = env.workspace
    return (canvas.winfo_width(), canvas.winfo_height(), canvas.winfo_rooty() - w.winfo_rooty())


def test_zoom_and_pan_do_not_move_the_bar_and_the_bar_does_not_move_the_viewer(env):
    w = env.workspace
    canvas = w._viewer.view_area
    wait_laid_out(env, canvas)  # la medida inicial se toma con el visor ya distribuido
    size_before = viewer_box(env, canvas)
    assert size_before[0] > 50 and size_before[1] > 50
    env.op.gate.set()
    env.remove.run()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    w.update()
    assert bar_visible(w)  # completando el recorrido: el zoom/paneo ya están permitidos
    before = center_of(w._progress)
    w._viewer.zoom_in()
    w._viewer.viewport.pan_by(-30, -20)
    w.update()
    after = center_of(w._progress)
    assert abs(before[0] - after[0]) <= 1 and abs(before[1] - after[1]) <= 1
    assert viewer_box(env, canvas) == size_before
    assert wait_hidden(env)
    assert viewer_box(env, canvas) == size_before  # ocultar la barra no mueve ni redimensiona el visor
    w._viewer.fit_to_window()
    w.update()
    assert all(canvas.type(i) != "window" for i in canvas.find_all())  # la barra no es un elemento del canvas


def test_there_is_no_opaque_card_only_the_bar_with_flat_ends(env):
    w = env.workspace
    assert not hasattr(w, "_progress_overlay") and w._progress.master is w
    assert option(w._progress, "corner_radius") == 0  # sin esquinas con el color del fondo
    start_run(env)
    assert [x for x in w.winfo_children() if x.winfo_manager() == "place"] == [w._progress]  # ni tarjeta ni texto
    assert w._progress.winfo_width() <= w._progress._apply_widget_scaling(env.module._BAR_WIDTH) + 2
    env.op.gate.set()


def test_selection_alone_is_not_a_layer_change_in_a_fresh_session(env):
    w, lc = env.workspace, env.remove.layers
    assert env.remove.has_layer_changes is False
    lc.new_layer()
    new_id, base = lc.stack.active_id, lc.stack.base_id
    w.update()
    before = env.remove.has_layer_changes
    w._layers_panel.row_widget(base).activate()
    w._layers_panel.row_widget(new_id).activate()
    w.update()
    assert env.remove.has_layer_changes is before is True  # la nueva capa sí cuenta; seleccionar no añade nada
    lc.delete()  # vuelve a la pila inicial
    w._layers_panel.row_widget(lc.stack.base_id).activate()
    w.update()
    assert env.remove.has_layer_changes is False


# ---- 7. capas en el panel · 8. actualización al cambiar las capas ----
def test_layers_panel_sits_right_of_the_only_viewer_and_bottom_spans_both_columns(env):
    from gui.panels.image_panel import ImagePanel
    from gui.panels.layers_panel import LayersPanel

    w = env.workspace
    env.root.update()
    panel = w._layers_panel
    assert isinstance(panel, LayersPanel) and panel.master is w
    assert int(panel.grid_info()["column"]) == 1 and int(w._viewer.grid_info()["column"]) == 0
    assert panel.winfo_rootx() >= w._viewer.winfo_rootx() + w._viewer.winfo_width()
    assert [x for x in _descendants(w) if isinstance(x, ImagePanel)] == [w._viewer]
    assert int(w._message.master.grid_info()["columnspan"]) == 2


def test_original_is_listed_and_rmbg_adds_sin_fondo_with_original_hidden(env):
    w, s = env.workspace, env.remove.layers.stack
    assert w._layers_panel.row_ids == (s.base_id,)
    start_run(env)
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    env.root.update()
    ids = w._layers_panel.row_ids
    assert len(ids) == 2 and s.get(ids[0]).name == "Sin fondo" and s.get(ids[1]).name == "Original"
    assert s.get(s.base_id).visible is False and s.active_id == ids[0]
    assert w._viewer._renderer._source is s.get(ids[0]).image


def test_panel_is_blocked_while_rmbg_works_and_free_afterwards(env):
    w = env.workspace
    p = w._layers_panel
    start_run(env)
    assert option(p.new_button, "state") == "disabled" and option(p.delete_button, "state") == "disabled"
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    env.root.update()
    assert option(p.new_button, "state") == "normal"


def test_eye_button_recomposes_the_viewer_and_selection_does_not(env):
    w = env.workspace
    finish_run(env)
    env.root.update()
    top, base = w._layers_panel.row_ids
    shown = w._viewer._renderer._source
    changes_before = env.remove.has_layer_changes
    w._layers_panel.row_widget(base).activate()
    env.root.update()
    assert w._viewer._renderer._source is shown and env.remove.has_layer_changes is changes_before
    w._layers_panel.row_widget(base).eye_button.invoke()
    env.root.update()
    assert w._viewer._renderer._source is not shown


def test_new_duplicate_rename_move_and_delete_work_from_the_workspace(env):
    w, s = env.workspace, env.remove.layers.stack
    p = w._layers_panel
    p.new_button.invoke()
    p.duplicate_button.invoke()
    env.root.update()
    assert len(s) == 3 and len(p.row_ids) == 3
    p.delete_button.invoke()
    env.root.update()
    assert len(s) == 2 and len(p.row_ids) == 2


# ---- 9. OK y Cancelar · 10. cierre idempotente · 11. actualizaciones de estado ----
def test_ok_applies_through_the_controller_and_destroys_the_frame(env):
    finish_run(env)
    w = env.workspace
    w._ok_button.invoke()
    assert env.remove.state is RemoveState.CLOSED and not w._alive
    assert lumine_free(env) and len(env.main.snapshots) == 1


def test_cancel_closes_without_changes(env):
    w = env.workspace
    w._cancel_button.invoke()
    assert env.remove.state is RemoveState.CLOSED and not w._alive and lumine_free(env)
    assert env.main.snapshots == [] and env.service.snapshot().image is env.doc.image


def test_close_request_without_pending_changes_closes_as_cancel(env):
    assert env.remove.request_close(lambda: pytest.fail("no había cambios pendientes"))
    assert env.remove.state is RemoveState.CLOSED and not env.workspace._alive and lumine_free(env)
    assert env.main.snapshots == [] and env.service.snapshot().image is env.doc.image


def test_close_request_with_a_pending_result_keep_editing_and_discard(env):
    finish_run(env)
    w, result, asked = env.workspace, env.remove.result, []
    assert not env.remove.request_close(lambda: asked.append(1) or False)
    assert asked == [1] and w._alive and env.remove.result is result and env.remove.can_ok
    assert env.main.snapshots == [] and env.design.interaction.workspace == "remove_background"
    assert env.remove.request_close(lambda: True)
    assert env.remove.state is RemoveState.CLOSED and not w._alive and lumine_free(env)
    assert env.main.snapshots == [] and env.service.snapshot().image is env.doc.image


def test_close_request_or_cancel_during_rmbg_only_alert_and_keep_working(env, monkeypatch):
    played, w = sounds(env, monkeypatch), env.workspace
    start_run(env)
    before = (option(w._message, "text"), enabled(env))
    w._cancel_button.invoke()
    assert not env.remove.request_close(lambda: pytest.fail("no debe preguntar con RMBG en curso"))
    env.root.update()
    assert len(played) == 2 and w._alive and env.remove.state is RemoveState.PROCESSING
    assert (option(w._message, "text"), enabled(env)) == before and bar_visible(w)
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    assert env.op.calls == 1 and env.main.snapshots == []  # nada aplicado sin OK


def test_the_alert_is_a_system_sound_and_never_raises(env, monkeypatch):
    played = sounds(env, monkeypatch)
    env.workspace.alert()
    assert played == [env.workspace.bell]


def test_close_and_destroy_are_idempotent_and_late_updates_do_nothing(env):
    w = env.workspace
    env.remove.close()
    w.destroy()
    w.close()
    w.state_changed()
    w.show_status("tarde", StatusLevel.ERROR)
    w.set_busy(True)
    w.show_image(env.doc.image, keep_view=True)
    w.alert()
    assert not w._alive and w._bar_job is None and lumine_free(env)


def test_state_updates_reach_the_view_and_stop_after_closing(env):
    w, calls_seen = env.workspace, []
    real = w.state_changed
    w.state_changed = lambda: (calls_seen.append(1), real())[1]
    interaction = env.design.interaction
    # Con el workspace abierto (R10) solo puede empezar la tarea de su propia herramienta.
    assert interaction.begin("remove_background") and calls_seen  # un cambio de estado llega a la vista
    interaction.end()
    seen = len(calls_seen)
    assert seen >= 2
    env.remove.close()
    after_close = len(calls_seen)
    interaction.begin("remove_background")
    interaction.end()
    assert len(calls_seen) == after_close  # dada de baja la suscripción: ya no llegan eventos


# ---- 12. sin ventanas independientes · 13. sin MainWindow · 14. sin tocar el documento ----
def test_no_independent_window_is_created(env):
    import customtkinter as ctk

    w = env.workspace
    env.root.update()
    finish_run(env)
    env.root.update()
    toplevels = [x for x in _descendants(env.root) if isinstance(x, (ctk.CTkToplevel,))]
    assert toplevels == [] and w.winfo_toplevel() is env.root
    assert [x for x in env.root.winfo_children() if x is not w and isinstance(x, ctk.CTkToplevel)] == []


def test_the_view_never_modifies_the_main_document_until_ok(env):
    w = env.workspace
    original = env.service.snapshot()
    finish_run(env)
    w._layers_panel.new_button.invoke()
    w._viewer.zoom_in()
    w.state_changed()
    env.root.update()
    # ``snapshot()`` devuelve una vista inmutable NUEVA en cada llamada (no tiene identidad propia): el
    # documento no cambió si es la misma imagen (un commit la sustituiría) y el resto del estado es igual.
    now = env.service.snapshot()
    assert env.main.snapshots == []  # solo el controlador aplica, y solo con OK
    assert now.image is original.image
    assert (now.source_path, now.operations, now.status) == (
        original.source_path, original.operations, original.status
    )
    env.remove.ok()
    assert len(env.main.snapshots) == 1


def test_the_viewer_keeps_its_zoom_toolbar_from_the_start(env):
    panel = env.workspace._viewer
    assert panel._toolbar.winfo_manager() == "grid"
    assert [b.cget("text") for b in panel._buttons] == ["−", "+", "Ajustar", "100 %"]


def test_layout_survives_resizing_of_the_host(env):
    w = env.workspace
    for geometry in ("1200x900", "820x640", "980x760"):
        env.root.geometry(geometry)
        env.root.update()
        panel, viewer = w._layers_panel, w._viewer
        assert panel.winfo_width() > 200 and viewer.winfo_width() > 300
        assert panel.winfo_rootx() >= viewer.winfo_rootx() + viewer.winfo_width() - 2
        bottom = w._message.master
        assert bottom.winfo_width() >= viewer.winfo_width() + panel.winfo_width()
