"""tests/test_start_controller.py

Responsabilidad:
    - ``StartController``: coordinación de ``RecentFiles`` y ``ThumbnailService`` para la pantalla de
      inicio sin Tkinter: lista, miniaturas en segundo plano, generaciones, archivos ausentes,
      apertura por el flujo existente y seguridad de hilos.
    - Cableado en ``application`` (``build_start_controller``) y aviso de ``FileController``.

No conoce:
    - Widgets (no requiere display; ver ``test_start_view.py`` para la ventana). Todo va a carpetas
      temporales.
"""
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.application import build_controllers, build_start_controller, build_thumbnail_service
from app.controllers.start_controller import (
    StartController,
    StartItem,
    fit_inside,
    shorten_middle,
    shorten_path,
)
from app.services.recent_files import FILE_NAME, RecentFiles, path_key
from app.services.thumbnails import ThumbnailService
from config.settings import Settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MAIN_THREAD = threading.get_ident()


class RecordingView:
    """Vista falsa: anota qué se le llamó y desde qué hilo."""

    def __init__(self):
        self.lists: list[list[StartItem]] = []
        self.thumbs: list[tuple[str, Image.Image | None]] = []
        self.threads: set[int] = set()
        self.events: list[str] = []

    def show_items(self, items):
        self.threads.add(threading.get_ident())
        self.events.append("items")
        self.lists.append(list(items))

    def set_thumbnail(self, key, image):
        self.threads.add(threading.get_ident())
        self.events.append("thumb")
        self.thumbs.append((key, image))


def png(path: Path, size=(400, 300), seed=0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.random.default_rng(seed).integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
    Image.fromarray(data, "RGB").save(path)
    return path


def pump(controller, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        controller.process_pending()
        if condition():
            return
        time.sleep(0.005)
    raise AssertionError("timeout esperando al segundo plano")


def settle(controller, view, expected_thumbs):
    pump(controller, lambda: len(view.thumbs) >= expected_thumbs)


class Stack:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.recent = RecentFiles(tmp_path / "datos" / FILE_NAME)
        self.thumbs = ThumbnailService(tmp_path / "datos" / "thumbnails")
        self.opened: list[Path] = []
        self.dialogs = 0
        self.controller = StartController(
            self.recent,
            self.thumbs,
            open_path=self.opened.append,
            open_dialog=lambda: setattr(self, "dialogs", self.dialogs + 1),
        )
        self.view = RecordingView()
        self.controller.attach_view(self.view)

    def add(self, name, **kw) -> Path:
        path = png(self.tmp / "src" / name, **kw)
        self.recent.record(path)
        return path


@pytest.fixture
def stack(tmp_path):
    return Stack(tmp_path)


# ---------------------------------------------------------------- utilidades puras
@pytest.mark.parametrize(
    "size,box,expected",
    [
        ((400, 300), (176, 140), (176, 132)),
        ((300, 400), (176, 140), (105, 140)),
        ((40, 30), (176, 140), (40, 30)),  # sin ampliar
        ((176, 140), (176, 140), (176, 140)),
        ((5000, 3), (176, 140), (176, 1)),
        ((0, 10), (176, 140), (1, 1)),
    ],
)
def test_fit_inside_keeps_proportion_and_never_upscales(size, box, expected):
    assert fit_inside(size, box) == expected
    out = fit_inside(size, box)
    assert out[0] <= max(box[0], 1) and out[1] <= max(box[1], 1)
    if size[0] and size[1] and size[0] <= box[0] and size[1] <= box[1]:
        assert out == size


def test_shorten_helpers():
    assert shorten_middle("corto.png", 24) == "corto.png"
    long = "una_fotografia_con_un_nombre_larguisimo_de_verdad.jpeg"
    short = shorten_middle(long, 24)
    assert len(short) == 24 and short.startswith("una_f") and short.endswith(".jpeg") and "…" in short
    assert shorten_middle("a" * 24, 24) == "a" * 24 and shorten_path("b" * 30, 30) == "b" * 30  # justo en el límite
    assert shorten_middle("abcdef", 3) == "abc" and shorten_middle("abc", 0) == ""
    assert shorten_path("C:\\a\\b", 30) == "C:\\a\\b"
    p = shorten_path("C:\\Users\\ADMIN\\Pictures\\Vacaciones\\2026\\Playa", 20)
    assert len(p) == 20 and p.startswith("…") and p.endswith("Playa")
    assert shorten_path("abc", 0) == "" and shorten_path("abcdef", 1) == "f"


def test_start_item_from_entry(tmp_path):
    path = png(tmp_path / "carpeta" / "foto.png")
    recent = RecentFiles(tmp_path / FILE_NAME)
    recent.record(path)
    item = StartItem.from_entry(recent.entries()[0])
    assert item.name == "foto.png" and item.folder == str(path.parent) and item.available
    assert item.key == path_key(path) and item.path == path
    assert item.last_opened.tzinfo is not None


# ---------------------------------------------------------------- estado vacío y lista
def test_empty_history_shows_empty_list(stack):
    stack.controller.refresh()
    pump(stack.controller, lambda: stack.view.lists)
    assert stack.view.lists == [[]] and stack.view.thumbs == []
    assert stack.controller.items == ()


def test_recent_items_most_recent_first(stack):
    a, b, c = (stack.add(n, seed=i) for i, n in enumerate(("a.png", "b.png", "c.png")))
    stack.controller.refresh()
    pump(stack.controller, lambda: stack.view.lists)
    assert [i.path for i in stack.view.lists[0]] == [c, b, a]
    assert all(i.available for i in stack.view.lists[0])


def test_view_receives_nothing_until_process_pending(stack):
    stack.add("a.png")
    stack.controller.refresh()
    time.sleep(0.2)  # el hilo ya terminó, pero nada llega a la vista por su cuenta
    assert stack.view.lists == [] and stack.view.thumbs == []
    pump(stack.controller, lambda: stack.view.lists)
    assert len(stack.view.lists) == 1


def test_refresh_does_not_block_the_caller(stack):
    gate = threading.Event()
    real = stack.recent.entries

    def slow(**kw):
        gate.wait(5)
        return real(**kw)

    stack.recent.entries = slow  # type: ignore[method-assign]
    stack.add("a.png")
    started = time.perf_counter()
    stack.controller.refresh()
    assert time.perf_counter() - started < 0.5  # volvió sin esperar al disco
    assert stack.view.lists == []
    gate.set()
    pump(stack.controller, lambda: stack.view.lists)


# ---------------------------------------------------------------- miniaturas
def test_thumbnails_arrive_for_every_available_item(stack):
    paths = [stack.add(f"{i}.png", seed=i) for i in range(3)]
    stack.controller.refresh()
    settle(stack.controller, stack.view, 3)
    keys = {path_key(p) for p in paths}
    assert {k for k, _ in stack.view.thumbs} == keys
    for _, image in stack.view.thumbs:
        assert isinstance(image, Image.Image) and max(image.size) <= 256
    assert len(list(stack.thumbs.cache_dir.glob("*.jpg"))) == 3


def test_thumbnail_keeps_proportion(stack):
    stack.add("ancha.png", size=(1000, 250))
    stack.controller.refresh()
    settle(stack.controller, stack.view, 1)
    image = stack.view.thumbs[0][1]
    assert image.size == (256, 64)


def test_list_is_shown_before_thumbnails(stack):
    for i in range(3):
        stack.add(f"{i}.png", seed=i)
    stack.controller.refresh()
    settle(stack.controller, stack.view, 3)
    assert stack.view.events == ["items", "thumb", "thumb", "thumb"]  # la lista llega antes que las imágenes


def test_missing_files_are_listed_unavailable_and_not_thumbnailed(stack):
    keep = stack.add("a.png")
    gone = stack.add("b.png", seed=1)
    gone.unlink()
    stack.controller.refresh()
    settle(stack.controller, stack.view, 1)
    time.sleep(0.05)
    stack.controller.process_pending()
    items = {i.path: i for i in stack.view.lists[0]}
    assert items[keep].available and not items[gone].available
    assert [k for k, _ in stack.view.thumbs] == [path_key(keep)]
    # el historial NO se toca: puede ser una unidad desconectada
    assert gone in [e.path for e in stack.recent.entries(include_missing=True)]


def test_unreadable_original_gets_none_without_breaking_the_rest(stack):
    bad = stack.tmp / "src" / "rota.png"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"no soy una imagen")
    stack.recent.record(bad)
    good = stack.add("ok.png")
    stack.controller.refresh()
    settle(stack.controller, stack.view, 2)
    by_key = dict(stack.view.thumbs)
    assert by_key[path_key(bad)] is None and by_key[path_key(good)] is not None
    assert bad.exists()  # nunca se borra el original


def test_thumbnail_service_exception_becomes_none(tmp_path):
    class Exploding(ThumbnailService):
        def get(self, path):
            raise RuntimeError("fallo inesperado")

    recent = RecentFiles(tmp_path / FILE_NAME)
    recent.record(png(tmp_path / "a.png"))
    controller = StartController(recent, Exploding(tmp_path / "c"), open_path=lambda p: None, open_dialog=lambda: None)
    view = RecordingView()
    controller.attach_view(view)
    controller.refresh()
    settle(controller, view, 1)
    assert view.thumbs[0][1] is None


def test_cache_is_reused_on_the_next_refresh(stack):
    stack.add("a.png")
    stack.controller.refresh()
    settle(stack.controller, stack.view, 1)
    before = sorted(p.name for p in stack.thumbs.cache_dir.iterdir())
    stack.view.thumbs.clear()
    stack.controller.refresh()
    settle(stack.controller, stack.view, 1)
    assert sorted(p.name for p in stack.thumbs.cache_dir.iterdir()) == before


def test_cache_is_trimmed_to_history_but_keeps_missing_entries(stack):
    a = stack.add("a.png")
    b = stack.add("b.png", seed=1)
    stack.controller.refresh()
    settle(stack.controller, stack.view, 2)
    extra = png(stack.tmp / "src" / "fuera.png", seed=5)
    stack.thumbs.get(extra)  # miniatura de un archivo que no está en el historial
    b.unlink()  # ausente pero registrado: su miniatura se conserva
    stack.view.thumbs.clear()
    stack.controller.refresh()
    pump(stack.controller, lambda: stack.view.lists and len(stack.view.lists) >= 2)
    names = {p.name.split("_")[0] for p in stack.thumbs.cache_dir.glob("*.jpg")}
    assert stack.thumbs.cache_key(a) in names and stack.thumbs.cache_key(b) in names
    assert stack.thumbs.cache_key(extra) not in names
    assert extra.exists()


# ---------------------------------------------------------------- hilos
def test_view_is_only_touched_from_the_calling_thread_and_disk_work_is_not(stack):
    seen = {}
    real_get = stack.thumbs.get
    real_entries = stack.recent.entries

    def get(path):
        seen["get"] = threading.get_ident()
        return real_get(path)

    def entries(**kw):
        seen["entries"] = threading.get_ident()
        return real_entries(**kw)

    stack.thumbs.get = get  # type: ignore[method-assign]
    stack.recent.entries = entries  # type: ignore[method-assign]
    stack.add("a.png")
    stack.controller.refresh()
    settle(stack.controller, stack.view, 1)
    assert stack.view.threads == {MAIN_THREAD}  # la vista solo se toca desde quien llama a process_pending
    assert seen["get"] != MAIN_THREAD and seen["entries"] != MAIN_THREAD  # el disco, fuera del hilo de la GUI


# ---------------------------------------------------------------- generaciones
def test_stale_generation_results_are_discarded(stack):
    stack.add("a.png")
    gate = threading.Event()
    real = stack.recent.entries
    calls = []

    def entries(**kw):
        calls.append(1)
        if len(calls) == 1:
            gate.wait(5)  # el primer refresco se queda esperando
        return real(**kw)

    stack.recent.entries = entries  # type: ignore[method-assign]
    stack.controller.refresh()
    stack.add("b.png", seed=1)
    stack.controller.refresh()  # más nuevo
    pump(stack.controller, lambda: stack.view.lists)
    first_lists = len(stack.view.lists)
    gate.set()
    time.sleep(0.2)
    stack.controller.process_pending()
    assert len(stack.view.lists) == first_lists  # el resultado viejo no se pintó
    assert len(stack.view.lists[0]) == 2


def test_refresh_twice_ends_with_one_consistent_list(stack):
    for i in range(3):
        stack.add(f"{i}.png", seed=i)
    stack.controller.refresh()
    stack.controller.refresh()
    pump(stack.controller, lambda: stack.view.lists)
    settle(stack.controller, stack.view, 3)
    time.sleep(0.1)
    stack.controller.process_pending()
    assert len(stack.view.lists) == 1 and len(stack.view.lists[0]) == 3
    assert len(stack.view.thumbs) == 3  # sin duplicados de la generación vieja


# ---------------------------------------------------------------- abrir / actualizar
def test_open_item_uses_the_injected_open_flow(stack):
    path = stack.add("a.png")
    stack.controller.refresh()
    pump(stack.controller, lambda: stack.view.lists)
    assert stack.controller.open_item(stack.view.lists[0][0]) is True
    assert stack.opened == [path]


def test_open_item_ignores_unavailable_files(stack):
    path = stack.add("a.png")
    path.unlink()
    stack.controller.refresh()
    pump(stack.controller, lambda: stack.view.lists)
    assert stack.controller.open_item(stack.view.lists[0][0]) is False
    assert stack.opened == []


def test_open_dialog_delegates(stack):
    stack.controller.open_dialog()
    assert stack.dialogs == 1


def test_notify_opened_refreshes_the_list(stack):
    stack.add("a.png")
    stack.controller.refresh()
    settle(stack.controller, stack.view, 1)
    new = stack.add("b.png", seed=1)
    stack.controller.notify_opened(new)
    pump(stack.controller, lambda: len(stack.view.lists) >= 2)
    assert stack.view.lists[-1][0].path == new and len(stack.view.lists[-1]) == 2


def test_view_failure_does_not_propagate(stack):
    class Broken:
        def show_items(self, items):
            raise RuntimeError("widget roto")

        def set_thumbnail(self, key, image):
            raise RuntimeError("widget roto")

    stack.controller.attach_view(Broken())
    stack.add("a.png")
    stack.controller.refresh()
    pump(stack.controller, lambda: True)
    time.sleep(0.2)
    stack.controller.process_pending()  # no lanza


def test_history_read_failure_shows_empty_list(tmp_path):
    class Boom(RecentFiles):
        def entries(self, **kw):
            raise OSError("disco caído")

    controller = StartController(
        Boom(tmp_path / FILE_NAME), ThumbnailService(tmp_path / "c"), open_path=lambda p: None, open_dialog=lambda: None
    )
    view = RecordingView()
    controller.attach_view(view)
    controller.refresh()
    pump(controller, lambda: view.lists)
    assert view.lists == [[]]


def test_close_stops_deliveries(stack):
    stack.add("a.png")
    stack.controller.refresh()
    stack.controller.close()
    time.sleep(0.2)
    stack.controller.process_pending()
    stack.controller.refresh()  # tras cerrar no hace nada
    time.sleep(0.1)
    stack.controller.process_pending()
    assert stack.view.lists == [] and stack.view.thumbs == []


def test_without_view_it_is_harmless(tmp_path):
    recent = RecentFiles(tmp_path / FILE_NAME)
    recent.record(png(tmp_path / "a.png"))
    controller = StartController(recent, ThumbnailService(tmp_path / "c"), open_path=lambda p: None, open_dialog=lambda: None)
    controller.refresh()
    deadline = time.time() + 0.5
    while time.time() < deadline:
        controller.process_pending()  # sin vista: no falla
        time.sleep(0.01)
    assert len(controller.items) == 1  # el controlador sí conserva la lista


# ---------------------------------------------------------------- independencia
def test_controller_module_has_no_tkinter():
    code = (
        "import sys\n"
        "sys.modules['tkinter'] = None\nsys.modules['customtkinter'] = None\n"
        f"sys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
        "import app.controllers.start_controller as m\n"
        "bad = [n for n in sys.modules if n.split('.')[0] in ('tkinter', 'customtkinter', 'gui', '_tkinter')"
        " and sys.modules[n] is not None]\n"
        "assert not bad, bad\nprint('ok')\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd=PROJECT_ROOT)
    assert out.returncode == 0, out.stderr


def test_services_remain_independent_of_the_start_screen():
    for module in ("app/services/recent_files.py", "app/services/thumbnails.py"):
        text = (PROJECT_ROOT / module).read_text(encoding="utf-8")
        assert "start_controller" not in text and "StartView" not in text


# ---------------------------------------------------------------- integración con la aplicación real
class QuietView:
    open_answer = None

    def ask_open_path(self):
        return self.open_answer

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def wait_design(design):
    deadline = time.time() + 5
    while time.time() < deadline:
        design.process_pending()
        if not design.is_busy:
            return
        time.sleep(0.005)
    raise AssertionError("timeout esperando la tarea")


@pytest.fixture
def app(tmp_path):
    settings = Settings(data_dir=tmp_path / "datos", output_dir=tmp_path / "out", app_title="Lumine Creative")
    design, files = build_controllers(settings)
    view = QuietView()
    design.attach_view(view)
    files.attach_view(view)
    start = build_start_controller(settings, files)
    sview = RecordingView()
    start.attach_view(sview)
    return type("App", (), {"settings": settings, "design": design, "files": files, "start": start, "view": sview, "tmp": tmp_path})


def test_build_start_controller_reuses_the_file_controller_history(app):
    assert app.start._recent is app.files.recent_files
    assert app.start._thumbnails.cache_dir == app.settings.thumbnails_dir


def test_build_start_controller_without_history_returns_none(tmp_path):
    from app.controllers.file_controller import FileController

    settings = Settings(data_dir=tmp_path / "d")
    design, _ = build_controllers(settings)
    plain = FileController(design, _service_stub(), "x")
    assert build_start_controller(settings, plain) is None


def _service_stub():
    class S:
        pass

    return S()


def test_opening_a_file_updates_the_start_list_and_creates_its_thumbnail(app):
    src = png(app.tmp / "src" / "nueva.png")
    app.start.refresh()
    pump(app.start, lambda: app.view.lists)
    assert app.view.lists[-1] == []
    app.files.open_path(src)
    wait_design(app.design)
    pump(app.start, lambda: len(app.view.lists) >= 2 and app.view.thumbs)
    assert [i.path for i in app.view.lists[-1]] == [src]
    assert (app.settings.thumbnails_dir).is_dir() and list(app.settings.thumbnails_dir.glob("*.jpg"))


def test_reopening_from_the_start_screen_goes_through_file_controller(app):
    src = png(app.tmp / "src" / "a.png")
    app.files.open_path(src)
    wait_design(app.design)
    app.start.refresh()
    pump(app.start, lambda: app.view.lists)
    app.start.open_item(app.view.lists[-1][0])
    wait_design(app.design)
    assert app.files.document is not None and app.files.document.origin_path == src


def test_history_persists_across_instances_for_the_start_screen(app):
    src = png(app.tmp / "src" / "a.png")
    app.files.open_path(src)
    wait_design(app.design)
    design2, files2 = build_controllers(app.settings)
    start2 = build_start_controller(app.settings, files2)
    view2 = RecordingView()
    start2.attach_view(view2)
    start2.refresh()
    pump(start2, lambda: view2.lists)
    assert [i.path for i in view2.lists[0]] == [src]


def test_file_controller_listener_is_called_only_after_a_good_open(app):
    called = []
    app.files.set_opened_listener(called.append)
    bad = app.tmp / "src" / "rota.png"
    bad.parent.mkdir(parents=True, exist_ok=True)
    bad.write_bytes(b"x")
    app.files.open_path(bad)
    wait_design(app.design)
    assert called == []
    good = png(app.tmp / "src" / "ok.png")
    app.files.open_path(good)
    wait_design(app.design)
    assert called == [good]


def test_listener_failure_does_not_break_open(app):
    def boom(path):
        raise RuntimeError("oyente roto")

    app.files.set_opened_listener(boom)
    src = png(app.tmp / "src" / "a.png")
    app.files.open_path(src)
    wait_design(app.design)
    assert app.files.document is not None
    assert [e.path for e in app.files.recent_files.entries()] == [src]
