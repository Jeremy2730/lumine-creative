"""tests/test_document_replacement.py

Responsabilidad:
    - Reemplazo del documento abierto con la pantalla de inicio de por medio: la protección de
      cambios pendientes se ejecuta UNA vez por intento de apertura y vale para todas las vías
      (``open_path``, selector de «Abrir…»/«Abrir imagen…», recientes), elegir el mismo archivo no
      reabre ni pregunta, y los errores no dejan la aplicación en un estado inconsistente.

No conoce:
    - Widgets. Pila real (``build_controllers`` + ``StartController``) con una vista falsa.
"""
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from app.application import build_controllers, build_start_controller
from app.controllers.design_controller import StatusLevel
from config.settings import Settings

TITLE = "Lumine Creative"


class FakeView:
    def __init__(self):
        self.snapshots, self.statuses, self.revealed = [], [], 0
        self.asked = {"open": 0, "unsaved": 0, "save": 0}
        self.open_answer = None
        self.unsaved_answer = "cancel"
        self.save_answers = []
        self.on_snapshot = None

    def show_snapshot(self, snapshot):
        self.snapshots.append(snapshot)
        if self.on_snapshot:
            self.on_snapshot(snapshot)

    def show_status(self, message, level):
        self.statuses.append((message, level))

    def set_busy(self, busy):
        pass

    def ask_open_path(self):
        self.asked["open"] += 1
        return self.open_answer

    def ask_save_path(self, suggestion):
        self.asked["save"] += 1
        return self.save_answers.pop(0) if self.save_answers else None

    def ask_unsaved_changes(self, name):
        self.asked["unsaved"] += 1
        return self.unsaved_answer

    def ask_flatten_to_jpg(self):
        return True

    def ask_exit_while_processing(self, has_unsaved_changes):
        return False

    def set_window_title(self, title):
        pass

    def exit_application(self):
        pass

    def show_document(self):  # lo que ofrece MainWindow
        self.revealed += 1


def wait(design):
    deadline = time.time() + 5
    while time.time() < deadline:
        design.process_pending()
        if not design.is_busy:
            return
        time.sleep(0.005)
    raise AssertionError("timeout")


def make(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (40, 20), "teal")
    for x in range(20, 40):
        for y in range(20):
            img.putpixel((x, y), (255, 140, 0))
    path = folder / name
    img.save(path)
    return path


@pytest.fixture
def app(tmp_path):
    settings = Settings(data_dir=tmp_path / "datos", output_dir=tmp_path / "out", app_title=TITLE)
    design, files = build_controllers(settings)
    view = FakeView()
    design.attach_view(view)
    files.attach_view(view)
    view.on_snapshot = files.on_snapshot
    start = build_start_controller(settings, files)
    opened_events = []
    files.set_opened_listener(lambda p: (opened_events.append(p), start.notify_opened(p)))
    return SimpleNamespace(design=design, files=files, view=view, start=start, events=opened_events,
                           src=tmp_path / "src", out=tmp_path / "out", tmp=tmp_path)


def open_ok(app, path):
    app.files.open_path(path)
    wait(app.design)


def edit(app):
    app.design.sharpen()
    wait(app.design)


def dirty_document(app):
    first = make(app.src, "a.png")
    open_ok(app, first)
    edit(app)
    assert app.files.has_unsaved_changes()
    return first


# ---------------------------------------------------------------- mismo archivo
def test_same_file_with_pending_changes_does_not_reopen_nor_ask(app):
    first = dirty_document(app)
    before = len(app.view.snapshots)
    ops = app.files._service.current_snapshot().operations
    app.files.open_path(first)
    wait(app.design)
    assert app.view.asked["unsaved"] == 0
    assert len(app.view.snapshots) == before  # no se recargó
    assert app.view.revealed == 1  # solo se vuelve a mostrar el editor
    assert app.files.has_unsaved_changes()  # los cambios siguen ahí
    assert app.files._service.current_snapshot().operations == ops  # el motor no se tocó


def test_same_file_written_differently_is_still_the_same_file(app):
    first = dirty_document(app)
    roundabout = Path(str(first.parent) + "/../" + first.parent.name + "/./" + first.name)
    app.files.open_path(roundabout)  # misma ruta escrita de otra forma
    wait(app.design)
    assert app.view.revealed == 1 and app.view.asked["unsaved"] == 0


def test_the_saved_destination_also_counts_as_the_open_file(app):
    first = dirty_document(app)
    target = app.out / "editada.png"
    app.out.mkdir(exist_ok=True)
    app.view.save_answers = [str(target)]
    app.files.save()
    wait(app.design)
    edit(app)  # otra vez con cambios
    before = len(app.view.snapshots)
    app.files.open_path(target)
    wait(app.design)
    assert app.view.revealed == 1 and len(app.view.snapshots) == before and app.view.asked["unsaved"] == 0
    assert first.exists()


def test_same_file_without_a_document_opens_normally(app):
    first = make(app.src, "a.png")
    app.files.open_path(first)
    wait(app.design)
    assert app.view.revealed == 0 and len(app.view.snapshots) == 1


# ---------------------------------------------------------------- otro archivo
def test_other_file_without_changes_opens_directly_without_dialog(app):
    open_ok(app, make(app.src, "a.png"))
    open_ok(app, make(app.src, "b.png"))
    assert app.view.asked["unsaved"] == 0 and app.files.document.origin_path.name == "b.png"
    assert app.view.revealed == 0


def test_other_file_with_changes_asks_exactly_once_for_each_attempt(app):
    dirty_document(app)
    second = make(app.src, "b.png")
    app.view.unsaved_answer = "cancel"
    app.files.open_path(second)
    app.files.open_path(second)
    assert app.view.asked["unsaved"] == 2  # una por intento, no por capas


def test_cancel_keeps_the_document_and_its_changes(app):
    first = dirty_document(app)
    snapshots = len(app.view.snapshots)
    app.view.unsaved_answer = "cancel"
    app.files.open_path(make(app.src, "b.png"))
    wait(app.design)
    assert app.files.document.origin_path == first and app.files.has_unsaved_changes()
    assert len(app.view.snapshots) == snapshots and app.events == [first]
    assert app.view.revealed == 0


def test_discard_opens_the_new_image_and_notifies_once(app):
    dirty_document(app)
    second = make(app.src, "b.png")
    app.view.unsaved_answer = "discard"
    app.files.open_path(second)
    wait(app.design)
    assert app.files.document.origin_path == second and not app.files.has_unsaved_changes()
    assert app.view.asked["unsaved"] == 1
    assert app.events.count(second) == 1  # una sola notificación por apertura


def test_save_then_opens_the_new_image(app):
    dirty_document(app)
    second = make(app.src, "b.png")
    target = app.out / "guardada.png"
    app.out.mkdir(exist_ok=True)
    app.view.unsaved_answer = "save"
    app.view.save_answers = [str(target)]
    app.files.open_path(second)
    wait(app.design)
    wait(app.design)
    assert target.exists() and app.files.document.origin_path == second
    assert app.view.asked["unsaved"] == 1 and app.view.asked["save"] == 1


def test_cancelling_the_save_dialog_keeps_everything(app):
    first = dirty_document(app)
    app.view.unsaved_answer = "save"
    app.view.save_answers = [None]  # el usuario cancela «Guardar como»
    app.files.open_path(make(app.src, "b.png"))
    wait(app.design)
    assert app.files.document.origin_path == first and app.files.has_unsaved_changes()
    assert app.events == [first]


def test_save_failure_keeps_the_document_and_does_not_open(app, monkeypatch):
    first = dirty_document(app)
    app.view.unsaved_answer = "save"
    app.out.mkdir(exist_ok=True)
    app.view.save_answers = [str(app.out / "x.png")]

    def boom(*a, **k):
        raise OSError("disco lleno")

    monkeypatch.setattr(app.files._service, "write", boom)
    app.files.open_path(make(app.src, "b.png"))
    wait(app.design)
    assert app.files.document.origin_path == first and app.files.has_unsaved_changes()
    assert app.events == [first]


def test_error_opening_the_new_image_keeps_the_document_consistent(app):
    first = dirty_document(app)
    bad = app.src / "rota.png"
    bad.write_bytes(b"no es una imagen")
    app.view.unsaved_answer = "discard"
    shown = len(app.view.snapshots)
    app.files.open_path(bad)
    wait(app.design)
    assert app.files.document.origin_path == first  # sigue el documento anterior
    assert len(app.view.snapshots) == shown  # la vista no recibió otra imagen
    assert any(level is StatusLevel.ERROR for _, level in app.view.statuses)
    assert app.events == [first]
    edit(app)  # y la aplicación sigue operativa
    assert app.files.has_unsaved_changes()


# ---------------------------------------------------------------- todas las vías convergen
def test_start_screen_open_dialog_goes_through_the_same_protection(app):
    dirty_document(app)
    second = make(app.src, "b.png")
    app.view.open_answer = str(second)
    app.view.unsaved_answer = "cancel"
    app.start.open_dialog()  # «Abrir imagen…» de la pantalla de inicio
    assert app.view.asked["open"] == 1 and app.view.asked["unsaved"] == 1


def test_recent_selection_goes_through_the_same_protection(app):
    first = dirty_document(app)
    second = make(app.src, "b.png")
    app.files.recent_files.record(second)
    app.start.refresh()
    deadline = time.time() + 5
    while time.time() < deadline and not app.start.items:
        app.start.process_pending()
        time.sleep(0.005)
    item = next(i for i in app.start.items if i.path == second)
    app.view.unsaved_answer = "cancel"
    app.start.open_item(item)
    assert app.view.asked["unsaved"] == 1
    assert app.files.document.origin_path == first
    app.view.unsaved_answer = "discard"
    app.start.open_item(item)
    wait(app.design)
    assert app.files.document.origin_path == second and app.view.asked["unsaved"] == 2


def test_selecting_the_open_file_from_recents_just_shows_the_editor(app):
    first = dirty_document(app)
    deadline = time.time() + 5
    app.start.refresh()
    while time.time() < deadline and not app.start.items:
        app.start.process_pending()
        time.sleep(0.005)
    app.start.open_item(next(i for i in app.start.items if i.path == first))
    assert app.view.revealed == 1 and app.view.asked["unsaved"] == 0
    assert app.files.has_unsaved_changes()


def test_unsaved_dialog_text_asks_the_expected_question(monkeypatch):
    pytest.importorskip("tkinter")
    from gui.components import dialogs

    seen = {}
    monkeypatch.setattr(dialogs.messagebox, "askyesnocancel", lambda **kw: seen.update(kw))
    dialogs.ask_unsaved_changes("foto.png")
    assert "¿Deseas guardar los cambios antes de continuar?" in seen["message"]
