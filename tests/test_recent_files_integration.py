"""tests/test_recent_files_integration.py

Responsabilidad:
    - Integración de ``RecentFiles`` con ``FileController`` sobre la pila real
      (``build_controllers``) y una vista falsa: se registra SOLO tras abrir bien una imagen.
      No se registra si la apertura falla, si se cancela, si el archivo no existe, al guardar ni
      al aplicar herramientas.

No conoce:
    - Widgets ni diálogos reales (no requiere display). Los datos van a carpetas temporales.
"""
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from app.application import build_controllers
from app.controllers.file_controller import FileController
from app.services.recent_files import FILE_NAME, RecentFiles
from config.settings import Settings


class FakeView:
    """Implementa DesignView + FileView con respuestas programables."""

    def __init__(self):
        self.statuses, self.snapshots, self.titles = [], [], []
        self.open_answer: str | None = None
        self.save_answers: list[str | None] = []
        self.unsaved_answer = "cancel"

    def show_snapshot(self, snapshot):
        self.snapshots.append(snapshot)

    def show_status(self, message, level):
        self.statuses.append((message, level))

    def set_busy(self, busy):
        pass

    def ask_open_path(self):
        return self.open_answer

    def ask_save_path(self, suggestion):
        return self.save_answers.pop(0) if self.save_answers else None

    def ask_unsaved_changes(self, name):
        return self.unsaved_answer

    def ask_flatten_to_jpg(self):
        return True

    def ask_exit_while_processing(self, has_unsaved_changes):
        return False

    def set_window_title(self, title):
        self.titles.append(title)

    def exit_application(self):
        pass


def wait(design):
    deadline = time.time() + 5
    while time.time() < deadline:
        design.process_pending()
        if not design.is_busy:
            return
        time.sleep(0.005)
    raise AssertionError("timeout esperando la tarea")


def make_png(folder: Path, name="foto.png") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (40, 20), "teal")
    for x in range(20, 40):
        for y in range(20):
            img.putpixel((x, y), (255, 140, 0))  # borde nítido: Nitidez sí cambia la imagen
    path = folder / name
    img.save(path)
    return path


def attach(design, files):
    view = FakeView()
    design.attach_view(view)
    files.attach_view(view)
    return view


@pytest.fixture
def app(tmp_path):
    settings = Settings(output_dir=tmp_path / "descargas", data_dir=tmp_path / "datos", app_title="Lumine Creative")
    design, files = build_controllers(settings)
    view = attach(design, files)
    return SimpleNamespace(design=design, files=files, view=view, settings=settings, src=tmp_path / "origen", tmp=tmp_path)


def history(app, **kwargs) -> list[Path]:
    """Lo que ve otra instancia del servicio leyendo el mismo JSON (lo que sobrevive a la sesión)."""
    return [e.path for e in RecentFiles(app.settings.data_dir / FILE_NAME).entries(**kwargs)]


def open_ok(app, path):
    app.files.open_path(path)
    wait(app.design)


# ---------------- registro tras abrir bien ----------------

def test_the_history_lives_in_the_configured_data_folder(app):
    path = make_png(app.src)
    open_ok(app, path)
    assert (app.settings.data_dir / FILE_NAME).is_file()
    assert not (app.src / FILE_NAME).exists()  # no junto a las imágenes
    assert history(app) == [path]


def test_a_successful_open_registers_the_file(app):
    path = make_png(app.src)
    assert history(app) == []
    open_ok(app, path)
    assert history(app) == [path]


def test_a_successful_open_through_the_dialog_registers_the_file(app):
    path = make_png(app.src)
    app.view.open_answer = str(path)
    app.files.open_dialog()
    wait(app.design)
    assert history(app) == [path]


def test_the_history_survives_a_new_application_instance(app):
    path = make_png(app.src)
    open_ok(app, path)
    _, files2 = build_controllers(app.settings)  # "otra sesión" con la misma carpeta de datos
    assert [e.path for e in files2._recent_files.entries()] == [path]


def test_reopening_a_known_file_moves_it_to_the_top_and_updates_the_date(app):
    a, b = make_png(app.src, "a.png"), make_png(app.src, "b.png")
    open_ok(app, a)
    time.sleep(1.1)  # las fechas se guardan al segundo
    open_ok(app, b)
    assert history(app) == [b, a]
    date_before = RecentFiles(app.settings.data_dir / FILE_NAME).entries()[1].last_opened
    time.sleep(1.1)
    open_ok(app, a)
    entries = RecentFiles(app.settings.data_dir / FILE_NAME).entries()
    assert [e.path for e in entries] == [a, b]
    assert entries[0].last_opened > date_before


def test_the_path_is_recorded_not_a_copy(app):
    path = make_png(app.src)
    open_ok(app, path)
    (entry,) = RecentFiles(app.settings.data_dir / FILE_NAME).entries()
    assert entry.path == path
    assert sorted(p.name for p in app.src.iterdir()) == [path.name]  # no se duplicó el archivo


def test_the_configured_limit_applies_through_the_controller(tmp_path):
    settings = Settings(output_dir=tmp_path / "d", data_dir=tmp_path / "datos", recent_files_limit=3)
    design, files = build_controllers(settings)
    attach(design, files)
    photos = [make_png(tmp_path / "o", f"{i}.png") for i in range(5)]
    for photo in photos:
        files.open_path(photo)
        wait(design)
    kept = [e.path for e in RecentFiles(settings.data_dir / FILE_NAME).entries()]
    assert kept == [photos[4], photos[3], photos[2]]


# ---------------- lo que NO se registra ----------------

def test_a_failed_open_is_not_registered(app):
    good = make_png(app.src, "buena.png")
    open_ok(app, good)
    bad = app.src / "rota.png"
    bad.write_bytes(b"esto no es una imagen")
    open_ok(app, bad)
    assert history(app, include_missing=True) == [good]


def test_a_missing_file_is_not_registered(app):
    open_ok(app, app.src / "no_existe.png")
    assert history(app, include_missing=True) == []
    assert not (app.settings.data_dir / FILE_NAME).exists()  # ni siquiera se crea el JSON
    assert any("No se pudo abrir" in m for m, _ in app.view.statuses)


def test_an_unsupported_extension_is_not_registered(app):
    app.src.mkdir()
    txt = app.src / "notas.txt"
    txt.write_text("hola")
    open_ok(app, txt)
    assert history(app, include_missing=True) == []


def test_cancelling_the_file_dialog_registers_nothing(app):
    app.view.open_answer = None
    app.files.open_dialog()
    wait(app.design)
    assert history(app, include_missing=True) == [] and app.files.document is None


def test_cancelling_the_unsaved_changes_question_registers_nothing(app):
    a, b = make_png(app.src, "a.png"), make_png(app.src, "b.png")
    open_ok(app, a)
    app.design.sharpen()
    wait(app.design)
    assert app.files.has_unsaved_changes()
    app.view.unsaved_answer = "cancel"
    open_ok(app, b)  # el usuario cancela al preguntar por los cambios pendientes
    assert history(app) == [a] and app.files.document.origin_path == a


def test_saving_and_editing_do_not_register_anything(app):
    a = make_png(app.src, "a.png")
    open_ok(app, a)
    app.design.sharpen()
    wait(app.design)
    target = app.tmp / "salida" / "resultado.png"
    app.view.save_answers = [str(target)]
    app.files.save()
    wait(app.design)
    assert target.is_file()
    assert history(app, include_missing=True) == [a]  # el archivo guardado no es una "apertura"


def test_accepting_discard_when_opening_another_file_registers_the_new_one(app):
    a, b = make_png(app.src, "a.png"), make_png(app.src, "b.png")
    open_ok(app, a)
    app.design.sharpen()
    wait(app.design)
    app.view.unsaved_answer = "discard"
    open_ok(app, b)
    assert history(app) == [b, a]


# ---------------- robustez ----------------

def test_without_a_history_service_opening_still_works(tmp_path):
    settings = Settings(output_dir=tmp_path / "d", data_dir=tmp_path / "datos")
    design, _ = build_controllers(settings)
    from app.services.file_service import FileService
    from app.application import build_image_loader, build_processing_service

    loader = build_image_loader(settings)
    service = build_processing_service(settings, loader)
    files = FileController(design, FileService(loader, service), "Lumine Creative")  # sin recent_files
    view = attach(design, files)
    open_ok(SimpleNamespace(files=files, design=design), make_png(tmp_path / "o"))
    assert files.document is not None and view.snapshots
    assert not (settings.data_dir / FILE_NAME).exists()


def test_a_failing_history_never_breaks_opening(tmp_path):
    class Broken:
        def record(self, path):
            raise RuntimeError("error inesperado del historial")

    settings = Settings(output_dir=tmp_path / "d", data_dir=tmp_path / "datos")
    design, files = build_controllers(settings)
    files._recent_files = Broken()
    view = attach(design, files)
    open_ok(SimpleNamespace(files=files, design=design), make_png(tmp_path / "o"))
    assert files.document is not None and view.snapshots
    assert "Imagen cargada" in view.statuses[-1][0]


def test_an_unwritable_data_folder_never_breaks_opening(tmp_path):
    blocker = tmp_path / "bloqueo"
    blocker.write_bytes(b"x")  # la "carpeta de datos" cuelga de un archivo: no se puede crear
    settings = Settings(output_dir=tmp_path / "d", data_dir=blocker / "datos")
    design, files = build_controllers(settings)
    view = attach(design, files)
    open_ok(SimpleNamespace(files=files, design=design), make_png(tmp_path / "o"))
    assert files.document is not None and view.snapshots


def test_a_corrupt_history_file_does_not_block_opening_and_is_rebuilt(app):
    app.settings.data_dir.mkdir(parents=True)
    (app.settings.data_dir / FILE_NAME).write_text("{ roto", encoding="utf-8")
    path = make_png(app.src)
    open_ok(app, path)
    assert app.files.document is not None and history(app) == [path]
