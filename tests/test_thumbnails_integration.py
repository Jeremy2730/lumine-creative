"""tests/test_thumbnails_integration.py

Responsabilidad:
    - Comprobar que ``RecentFiles`` y ``ThumbnailService`` trabajan juntos SIN acoplarse: quien
      coordina (aquí, la prueba; en el futuro, la pantalla de inicio) les pasa rutas.
    - La carpeta de datos es una sola (``LUMINE_DATA_DIR``/``Settings.data_dir``) y cada servicio
      usa su propio archivo/subcarpeta; el JSON de recientes no cambia de formato.
    - Abrir una imagen con ``FileController`` no genera miniaturas (no hay interfaz que las pida).

No conoce:
    - Widgets. Todo va a carpetas temporales.
"""
import json
import time
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.application import build_controllers, build_thumbnail_service
from app.services.recent_files import FILE_NAME, RecentFiles, path_key
from app.services.thumbnails import ThumbnailService
from config.settings import Settings


class QuietView:
    """Vista falsa mínima: ignora todo salvo el diálogo de abrir."""

    open_answer = None

    def ask_open_path(self):
        return self.open_answer

    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def noisy_png(path: Path, size=(400, 300), seed=0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.random.default_rng(seed).integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
    Image.fromarray(data, "RGB").save(path)
    return path


@pytest.fixture
def stack(tmp_path):
    settings = Settings(data_dir=tmp_path / "datos", output_dir=tmp_path / "out")
    recents = RecentFiles(settings.data_dir / FILE_NAME, max_entries=settings.recent_files_limit)
    thumbs = build_thumbnail_service(settings)
    return settings, recents, thumbs


def test_thumbnails_for_every_recent_entry(stack, tmp_path):
    settings, recents, thumbs = stack
    paths = [noisy_png(tmp_path / "src" / f"{i}.png", seed=i) for i in range(3)]
    for p in paths:
        recents.record(p)
    got = {e.path: thumbs.get(e.path) for e in recents.entries()}
    assert set(got) == set(paths) and all(t is not None for t in got.values())
    assert all(t.path.parent == settings.data_dir / "thumbnails" for t in got.values())


def test_services_share_data_folder_but_not_files(stack, tmp_path):
    settings, recents, thumbs = stack
    p = noisy_png(tmp_path / "src" / "a.png")
    recents.record(p)
    thumbs.get(p)
    children = sorted(c.name for c in settings.data_dir.iterdir())
    assert children == [FILE_NAME, "thumbnails"]


def test_recent_json_is_untouched_by_thumbnails(stack, tmp_path):
    settings, recents, thumbs = stack
    p = noisy_png(tmp_path / "src" / "a.png")
    recents.record(p)
    before = (settings.data_dir / FILE_NAME).read_bytes()
    thumbs.get(p)
    thumbs.retain([p])
    thumbs.clear()
    after = (settings.data_dir / FILE_NAME).read_bytes()
    assert before == after
    data = json.loads(after)
    assert data["version"] == 1 and set(data["files"][0]) == {"path", "last_opened"}  # formato v12 intacto


def test_recents_do_not_depend_on_thumbnails(stack, tmp_path):
    settings, recents, thumbs = stack
    p = noisy_png(tmp_path / "src" / "a.png")
    recents.record(p)
    thumbs.get(p)
    thumbs.clear()
    assert [e.path for e in recents.entries()] == [p]
    recents.clear()
    assert thumbs.get(p) is not None  # el historial vacío no afecta a las miniaturas


def test_same_path_equivalence_in_both_services(stack, tmp_path):
    _, recents, thumbs = stack
    p = noisy_png(tmp_path / "src" / "a.png")
    variants = [p, str(p), tmp_path / "src" / ".." / "src" / "a.png"]
    assert len({path_key(v) for v in variants}) == 1
    assert len({thumbs.cache_key(v) for v in variants}) == 1


def test_retain_with_recent_entries_cleans_removed_ones(stack, tmp_path):
    _, recents, thumbs = stack
    a, b = (noisy_png(tmp_path / "src" / n, seed=i) for i, n in enumerate(("a.png", "b.png")))
    recents.record(a)
    recents.record(b)
    for e in recents.entries():
        thumbs.get(e.path)
    recents.remove(a)
    assert thumbs.retain(e.path for e in recents.entries(include_missing=True)) == 1
    assert thumbs.get(b).from_cache is True
    assert a.exists()


def test_missing_original_is_hidden_by_recents_and_not_thumbnailed(stack, tmp_path):
    _, recents, thumbs = stack
    p = noisy_png(tmp_path / "src" / "a.png")
    recents.record(p)
    cached = thumbs.get(p)
    p.unlink()
    assert recents.entries() == []  # oculto, no borrado
    assert [e.available for e in recents.entries(include_missing=True)] == [False]
    assert thumbs.get(p) is None
    assert cached.path.exists()
    noisy_png(p)  # la unidad «vuelve»
    assert thumbs.get(p) is not None


def test_modified_file_gets_new_thumbnail_while_history_keeps_one_entry(stack, tmp_path):
    _, recents, thumbs = stack
    p = noisy_png(tmp_path / "src" / "a.png", size=(300, 300))
    recents.record(p)
    old = thumbs.get(p)
    time.sleep(0.01)
    noisy_png(p, size=(300, 300), seed=9)
    recents.record(p)
    new = thumbs.get(p)
    assert new.from_cache is False and new.path != old.path
    assert len(recents.entries()) == 1
    assert len(list(thumbs.cache_dir.glob("*.jpg"))) == 1


def test_opening_through_file_controller_registers_recent_without_creating_thumbnails(tmp_path):
    settings = Settings(data_dir=tmp_path / "datos", output_dir=tmp_path / "out", app_title="Lumine Creative")
    design, files = build_controllers(settings)
    view = QuietView()
    design.attach_view(view)
    files.attach_view(view)
    src = noisy_png(tmp_path / "src" / "a.png")
    files.open_path(src)
    deadline = time.time() + 5
    while time.time() < deadline:
        design.process_pending()
        if not design.is_busy:
            break
        time.sleep(0.005)
    assert [e.path for e in RecentFiles(settings.data_dir / FILE_NAME).entries()] == [src]
    assert not (settings.data_dir / "thumbnails").exists()  # esta etapa no conecta ambos servicios


def test_thumbnail_service_is_usable_for_any_path_without_recents(tmp_path):
    p = noisy_png(tmp_path / "x.png")
    service = ThumbnailService(tmp_path / "cache")
    assert service.get(p) is not None
    assert not (tmp_path / FILE_NAME).exists()
