"""tests/test_recent_files.py

Responsabilidad:
    - Pruebas del servicio ``RecentFiles`` (historial de archivos recientes) aislado: orden,
      duplicados, límite, persistencia entre instancias, retirar/limpiar, archivos ausentes,
      JSON corrupto, escritura atómica, normalización de rutas y ubicación de los datos.

No conoce:
    - Ventanas, controladores ni imágenes. Todo usa carpetas temporales (``tmp_path``).
"""
import json
import ntpath
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import app.services.recent_files as recent_module
from app.services.recent_files import DEFAULT_MAX_ENTRIES, FILE_NAME, RecentFiles, _path_key, path_key
from config.settings import DATA_DIR_ENV, Settings, default_user_data_dir


class Clock:
    """Reloj falso: cada llamada avanza un minuto (fechas distintas y predecibles)."""

    def __init__(self):
        self.now = datetime(2026, 11, 19, 20, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.now += timedelta(minutes=1)
        return self.now


def make_files(folder: Path, count: int, prefix="img") -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(count):
        path = folder / f"{prefix}{i}.png"
        path.write_bytes(b"x")
        paths.append(path)
    return paths


@pytest.fixture
def store(tmp_path):
    return tmp_path / "datos" / FILE_NAME


@pytest.fixture
def recents(store):
    return RecentFiles(store, clock=Clock())


def shown(service, **kwargs) -> list[Path]:
    return [e.path for e in service.entries(**kwargs)]


# ---------------- registrar y consultar ----------------

def test_a_new_service_has_no_entries_and_creates_nothing(recents, store):
    assert recents.entries() == []
    assert not store.exists() and not store.parent.exists()


def test_recording_a_file_saves_it_with_absolute_path_and_date(recents, store, tmp_path):
    (photo,) = make_files(tmp_path / "fotos", 1)
    assert recents.record(photo) is True
    (entry,) = recents.entries()
    assert entry.path == photo and entry.path.is_absolute() and entry.available
    assert entry.last_opened.tzinfo is not None
    data = json.loads(store.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["files"] == [{"path": str(photo), "last_opened": entry.last_opened.isoformat(timespec="seconds")}]


def test_the_history_survives_a_new_instance(store, tmp_path):
    photos = make_files(tmp_path / "fotos", 3)
    first = RecentFiles(store, clock=Clock())
    for photo in photos:
        first.record(photo)
    second = RecentFiles(store)  # otra "sesión"
    assert shown(second) == [photos[2], photos[1], photos[0]]


def test_most_recent_comes_first_and_dates_follow_the_order(recents, tmp_path):
    a, b, c = make_files(tmp_path / "fotos", 3)
    for photo in (a, b, c):
        recents.record(photo)
    entries = recents.entries()
    assert [e.path for e in entries] == [c, b, a]
    assert entries[0].last_opened > entries[1].last_opened > entries[2].last_opened


def test_reopening_a_file_moves_it_to_the_top_without_duplicating(recents, tmp_path):
    a, b, c = make_files(tmp_path / "fotos", 3)
    for photo in (a, b, c):
        recents.record(photo)
    old_date = recents.entries()[2].last_opened
    recents.record(a)
    entries = recents.entries()
    assert [e.path for e in entries] == [a, c, b]
    assert entries[0].last_opened > old_date


def test_the_history_is_limited_to_20_entries_by_default(recents, tmp_path):
    photos = make_files(tmp_path / "fotos", 25)
    for photo in photos:
        recents.record(photo)
    kept = shown(recents)
    assert DEFAULT_MAX_ENTRIES == 20 and len(kept) == 20
    assert kept == list(reversed(photos[5:]))  # se van las más antiguas
    assert len(json.loads(recents.storage_path.read_text(encoding="utf-8"))["files"]) == 20


def test_the_limit_can_be_changed(store, tmp_path):
    service = RecentFiles(store, max_entries=3)
    for photo in make_files(tmp_path / "fotos", 5):
        service.record(photo)
    assert len(service.entries()) == 3
    with pytest.raises(ValueError):
        RecentFiles(store, max_entries=0)


def test_contains(recents, tmp_path):
    a, b = make_files(tmp_path / "fotos", 2)
    recents.record(a)
    assert a in recents and str(a) in recents and b not in recents and None not in recents


# ---------------- retirar y limpiar ----------------

def test_remove_drops_one_entry_and_reports_whether_it_existed(recents, tmp_path):
    a, b, c = make_files(tmp_path / "fotos", 3)
    for photo in (a, b, c):
        recents.record(photo)
    assert recents.remove(b) is True
    assert shown(recents) == [c, a]
    assert recents.remove(b) is False  # ya no estaba
    assert shown(RecentFiles(recents.storage_path)) == [c, a]  # y quedó guardado


def test_clear_empties_the_history_and_persists(recents, tmp_path):
    for photo in make_files(tmp_path / "fotos", 3):
        recents.record(photo)
    assert recents.clear() is True
    assert recents.entries() == [] and RecentFiles(recents.storage_path).entries() == []


# ---------------- archivos que ya no existen ----------------

def test_missing_files_are_not_presented_as_available(recents, tmp_path):
    a, b = make_files(tmp_path / "fotos", 2)
    recents.record(a)
    recents.record(b)
    a.unlink()
    assert shown(recents) == [b]
    everything = recents.entries(include_missing=True)
    assert [(e.path, e.available) for e in everything] == [(b, True), (a, False)]


def test_querying_does_not_delete_missing_entries_they_may_be_an_unplugged_drive(recents, tmp_path):
    (a,) = make_files(tmp_path / "fotos", 1)
    recents.record(a)
    a.unlink()
    assert shown(recents) == []
    a.write_bytes(b"x")  # la unidad "vuelve"
    assert shown(recents) == [a]


def test_prune_missing_removes_them_for_real(recents, tmp_path):
    a, b, c = make_files(tmp_path / "fotos", 3)
    for photo in (a, b, c):
        recents.record(photo)
    a.unlink()
    c.unlink()
    assert recents.prune_missing() == 2
    assert shown(recents, include_missing=True) == [b]
    assert recents.prune_missing() == 0


def test_a_folder_is_not_an_available_file(recents, tmp_path):
    folder = tmp_path / "carpeta"
    folder.mkdir()
    recents.record(folder)
    assert recents.entries() == [] and len(recents.entries(include_missing=True)) == 1


# ---------------- JSON corrupto o ajeno ----------------

@pytest.mark.parametrize("content", [b"{ esto no es json", b"", b"\xff\xfe\x00 binario", b"[1, 2, 3]", b'{"files": "no es lista"}', b"null"])
def test_a_corrupt_file_does_not_block_and_is_set_aside(store, content, tmp_path):
    store.parent.mkdir(parents=True)
    store.write_bytes(content)
    service = RecentFiles(store, clock=Clock())
    assert service.entries() == []  # no lanza
    (a,) = make_files(tmp_path / "fotos", 1)
    assert service.record(a) is True  # y sigue funcionando
    assert shown(RecentFiles(store)) == [a]
    assert store.with_name(store.name + ".corrupt").read_bytes() == content  # no se perdió en silencio


def test_invalid_entries_are_skipped_and_valid_ones_kept(store, tmp_path):
    good = make_files(tmp_path / "fotos", 2)
    store.parent.mkdir(parents=True)
    store.write_text(json.dumps({"version": 1, "files": [
        {"path": str(good[0]), "last_opened": "2026-01-01T00:00:00+00:00"},
        "texto suelto", 42, {"sin_ruta": True}, {"path": ""}, {"path": 5}, {"path": "a\x00b"},
        {"path": str(good[0]), "last_opened": "2020-01-01T00:00:00+00:00"},  # duplicado
        {"path": str(good[1]), "last_opened": "fecha rota"},
    ]}), encoding="utf-8")
    entries = RecentFiles(store).entries()
    assert [e.path for e in entries] == good
    assert entries[1].last_opened == datetime.fromtimestamp(0, tz=timezone.utc)  # fecha ilegible: época


def test_a_file_longer_than_the_limit_is_cut_on_read(store, tmp_path):
    photos = make_files(tmp_path / "fotos", 30)
    store.parent.mkdir(parents=True)
    store.write_text(json.dumps({"version": 1, "files": [{"path": str(p)} for p in photos]}), encoding="utf-8")
    assert len(RecentFiles(store).entries()) == 20


def test_unknown_fields_are_preserved_when_an_entry_is_updated(store, tmp_path):
    """Para añadir después una miniatura sin cambiar el formato."""
    a, b = make_files(tmp_path / "fotos", 2)
    store.parent.mkdir(parents=True)
    store.write_text(json.dumps({"version": 1, "files": [
        {"path": str(a), "last_opened": "2026-01-01T00:00:00+00:00", "thumbnail": "miniaturas/a.png"},
        {"path": str(b), "last_opened": "2026-01-02T00:00:00+00:00"},
    ]}), encoding="utf-8")
    service = RecentFiles(store, clock=Clock())
    service.record(a)  # sube al primer puesto
    files = json.loads(store.read_text(encoding="utf-8"))["files"]
    assert files[0]["path"] == str(a) and files[0]["thumbnail"] == "miniaturas/a.png"
    assert files[0]["last_opened"] != "2026-01-01T00:00:00+00:00"


# ---------------- escritura atómica ----------------

def test_a_failed_replace_leaves_the_previous_history_intact_and_no_temp_files(store, tmp_path, monkeypatch):
    a, b = make_files(tmp_path / "fotos", 2)
    service = RecentFiles(store, clock=Clock())
    service.record(a)
    before = store.read_bytes()

    def boom(*_args, **_kwargs):
        raise OSError("disco lleno / antivirus")

    monkeypatch.setattr(recent_module.os, "replace", boom)
    assert service.record(b) is False  # no lanza: el historial es un extra
    monkeypatch.undo()
    assert store.read_bytes() == before
    assert shown(RecentFiles(store)) == [a]
    assert [p.name for p in store.parent.iterdir()] == [store.name]  # sin temporales sueltos


def test_the_json_is_written_through_a_temporary_file_then_replaced(store, tmp_path, monkeypatch):
    (a,) = make_files(tmp_path / "fotos", 1)
    calls = []
    real_replace = os.replace

    def spy(src, dst):
        calls.append((Path(src).parent, Path(dst)))
        assert Path(src).exists() and Path(src) != Path(dst)
        return real_replace(src, dst)

    monkeypatch.setattr(recent_module.os, "replace", spy)
    RecentFiles(store).record(a)
    assert calls == [(store.parent, store)]  # el temporal está en la misma carpeta (reemplazo atómico)


def test_a_storage_folder_that_cannot_be_created_does_not_raise(tmp_path):
    blocker = tmp_path / "es_un_archivo"
    blocker.write_bytes(b"x")
    service = RecentFiles(blocker / "datos" / FILE_NAME)
    (a,) = make_files(tmp_path / "fotos", 1)
    assert service.record(a) is False
    assert service.entries() == []


@pytest.mark.parametrize("bad", ["", "   ", "a\x00b"])
def test_invalid_paths_are_ignored(recents, bad):
    assert recents.record(bad) is False and recents.entries(include_missing=True) == []


# ---------------- normalización de rutas ----------------

def test_equivalent_paths_do_not_create_duplicates(recents, tmp_path):
    (a,) = make_files(tmp_path / "fotos", 1)
    spellings = [a, str(a), tmp_path / "fotos" / "." / "img0.png", tmp_path / "fotos" / "otra" / ".." / "img0.png", str(a) + ""]
    for spelling in spellings:
        recents.record(spelling)
    assert len(recents.entries(include_missing=True)) == 1


def test_a_relative_path_is_stored_as_absolute(recents, tmp_path, monkeypatch):
    make_files(tmp_path / "fotos", 1)
    monkeypatch.chdir(tmp_path)
    recents.record(Path("fotos") / "img0.png")
    (entry,) = recents.entries()
    assert entry.path.is_absolute() and entry.path == tmp_path / "fotos" / "img0.png"


def test_windows_equivalences_use_one_key():
    """Reglas de Windows evaluadas con ``ntpath`` (corre en cualquier sistema)."""
    keys = {_path_key(p, ntpath) for p in (
        r"C:\Fotos\Gato.PNG", "c:/fotos/gato.png", r"C:\Fotos\.\Gato.png", r"C:\Fotos\Otra\..\gato.png", "C:\\FOTOS\\gato.PNG",
    )}
    assert len(keys) == 1
    assert _path_key(r"C:\Fotos\gato.png", ntpath) != _path_key(r"C:\Fotos\perro.png", ntpath)
    assert _path_key(r"C:\Fotos\gato.png", ntpath) != _path_key(r"D:\Fotos\gato.png", ntpath)


@pytest.mark.skipif(sys.platform != "win32", reason="mayúsculas/minúsculas y separadores: solo Windows")
def test_on_windows_case_and_separators_do_not_duplicate(recents, tmp_path):
    (a,) = make_files(tmp_path / "Fotos", 1)
    recents.record(a)
    recents.record(str(a).upper())
    recents.record(str(a).lower().replace("\\", "/"))
    assert len(recents.entries(include_missing=True)) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="en sistemas sensibles a mayúsculas son archivos distintos")
def test_on_case_sensitive_systems_different_case_is_a_different_file():
    assert path_key("/fotos/Gato.png") != path_key("/fotos/gato.png")


# ---------------- ubicación de los datos del usuario ----------------

def test_tests_never_use_the_real_user_data_folder(tmp_path):
    assert os.environ[DATA_DIR_ENV]
    assert Settings().data_dir == Path(os.environ[DATA_DIR_ENV])
    assert str(Settings().data_dir).startswith(str(Path(os.environ[DATA_DIR_ENV]).parent))


def test_the_data_dir_override_wins(monkeypatch, tmp_path):
    monkeypatch.setenv(DATA_DIR_ENV, str(tmp_path / "portable"))
    assert default_user_data_dir() == tmp_path / "portable"


def test_data_dir_on_windows_uses_appdata(monkeypatch):
    monkeypatch.delenv(DATA_DIR_ENV)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(Path("/appdata/Roaming")))
    assert default_user_data_dir() == Path("/appdata/Roaming") / "LumineCreative"


def test_data_dir_on_windows_without_appdata_falls_back_to_the_user_profile(monkeypatch):
    monkeypatch.delenv(DATA_DIR_ENV)
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    assert default_user_data_dir() == Path.home() / "AppData" / "Roaming" / "LumineCreative"


def test_data_dir_on_macos(monkeypatch):
    monkeypatch.delenv(DATA_DIR_ENV)
    monkeypatch.setattr(sys, "platform", "darwin")
    assert default_user_data_dir() == Path.home() / "Library" / "Application Support" / "LumineCreative"


def test_data_dir_on_linux_follows_xdg_when_it_is_absolute(monkeypatch, tmp_path):
    monkeypatch.delenv(DATA_DIR_ENV)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert default_user_data_dir() == tmp_path / "xdg" / "LumineCreative"
    monkeypatch.setenv("XDG_DATA_HOME", "relativa")  # la especificación XDG la ignora
    assert default_user_data_dir() == Path.home() / ".local" / "share" / "LumineCreative"
    monkeypatch.delenv("XDG_DATA_HOME")
    assert default_user_data_dir() == Path.home() / ".local" / "share" / "LumineCreative"


def test_the_data_folder_is_outside_the_project():
    project = Path(__file__).resolve().parent.parent
    assert project not in default_user_data_dir().parents
