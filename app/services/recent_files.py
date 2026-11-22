"""app/services/recent_files.py

Responsabilidad:
    - Recordar entre sesiones los archivos que Lumine abrió correctamente: más reciente
      primero, sin duplicados, con un máximo (20 por defecto).
    - Guardar ese historial en un JSON dentro de la carpeta de datos del usuario (la
      ubicación la decide quien lo construye; ver ``config.settings.default_user_data_dir``),
      con escritura atómica (archivo temporal + ``os.replace``).
    - Consultar, retirar una entrada, limpiar y depurar los archivos que ya no existen.

No conoce:
    - Tkinter, ventanas ni controladores: solo administra datos. Quién decide cuándo se
      registra una apertura es ``FileController``.
    - Imágenes: no abre los archivos; solo comprueba que sigan existiendo.

Formato del JSON (``FORMAT_VERSION`` = 1)::

    {"version": 1,
     "files": [{"path": "C:\\\\Fotos\\\\gato.png", "last_opened": "2026-11-19T20:04:00+00:00"}, ...]}

    - ``files`` va ordenada: la primera entrada es la última abierta.
    - Cada entrada es un objeto: se pueden añadir campos (p. ej. una miniatura) sin cambiar el
      formato. Los campos que este servicio no conoce se conservan al reescribir la entrada.

Notas:
    - Las rutas se comparan de forma léxica con ``os.path``: ``abspath`` (resuelve ``.``/``..`` y
      rutas relativas), ``normpath`` y ``normcase`` (en Windows: mayúsculas/minúsculas y ``/`` frente a
      ``\\``). No se resuelven enlaces simbólicos ni nombres cortos 8.3, y no se toca el disco
      para comparar. La ruta guardada conserva la escritura de la última apertura.
    - Un archivo ausente NO se borra solo al consultar: puede ser una unidad desconectada. Se
      oculta de ``entries()``; ``prune_missing()`` lo retira de verdad.
    - Comprobar la existencia es una llamada al sistema de archivos: con unidades de red caídas
      puede tardar. La futura interfaz debería consultar fuera del hilo principal.
    - El historial es un extra: ninguna operación lanza excepciones por fallos de disco o de
      formato (se registran en el log y se devuelve ``False``/lista vacía). Un JSON ilegible se
      aparta como ``<nombre>.corrupt`` y se empieza de cero.
    - Cada operación lee el archivo de nuevo, así dos instancias de Lumine no se pisan el historial
      con datos viejos (gana la última escritura).
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1
DEFAULT_MAX_ENTRIES = 20
FILE_NAME = "recent_files.json"

_EPOCH = datetime.fromtimestamp(0, tz=timezone.utc)

__all__ = [
    "DEFAULT_MAX_ENTRIES",
    "FILE_NAME",
    "FORMAT_VERSION",
    "RecentEntry",
    "RecentFiles",
    "path_key",
]


@dataclass(frozen=True)
class RecentEntry:
    """Un archivo del historial. ``available`` es False si ya no existe en disco."""

    path: Path
    last_opened: datetime  # con zona horaria (UTC)
    available: bool


def _path_key(path: str | os.PathLike[str], pathmod: ModuleType) -> str:
    return pathmod.normcase(pathmod.abspath(os.fspath(path)))


def path_key(path: str | os.PathLike[str]) -> str:
    """Clave para comparar rutas: dos rutas equivalentes dan la misma clave."""
    return _path_key(path, os.path)


def _to_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class RecentFiles:
    """Historial persistente de archivos abiertos. Seguro entre hilos."""

    def __init__(
        self,
        storage_path: str | os.PathLike[str],
        *,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries debe ser al menos 1")
        self._storage = Path(storage_path)
        self._max = max_entries
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()

    @property
    def storage_path(self) -> Path:
        return self._storage

    @property
    def max_entries(self) -> int:
        return self._max

    # ---- consulta ----
    def entries(self, *, include_missing: bool = False) -> list[RecentEntry]:
        """El historial, el más reciente primero. Por defecto solo lo que sigue existiendo."""
        with self._lock:
            records = self._load()
        result = []
        for record in records:
            path = Path(record["path"])
            available = _is_file(path)
            if available or include_missing:
                result.append(RecentEntry(path, _parse_date(record.get("last_opened")), available))
        return result

    def __contains__(self, path: object) -> bool:
        if not isinstance(path, (str, os.PathLike)):
            return False
        try:
            key = path_key(path)
        except (ValueError, TypeError):
            return False
        with self._lock:
            return any(path_key(r["path"]) == key for r in self._load())

    # ---- modificación ----
    def record(self, path: str | os.PathLike[str]) -> bool:
        """Registra ``path`` como el último archivo abierto. True si quedó guardado.

        Si ya estaba, sube al primer puesto con la fecha nueva (sin duplicar). Recorta al máximo.
        """
        try:
            text = os.fspath(path)
            if not str(text).strip() or "\x00" in str(text):
                raise ValueError("ruta vacía o con caracteres nulos")
            absolute = os.path.abspath(text)
            key = _path_key(absolute, os.path)
        except (ValueError, TypeError, OSError):
            logger.warning("No se registró en recientes una ruta no válida: %r", path)
            return False
        stamp = _to_utc(self._clock()).isoformat(timespec="seconds")
        with self._lock:
            records = self._load()
            previous = next((r for r in records if path_key(r["path"]) == key), {})
            fresh = {**previous, "path": absolute, "last_opened": stamp}  # conserva campos ajenos
            others = [r for r in records if path_key(r["path"]) != key]
            return self._save([fresh, *others][: self._max])

    def remove(self, path: str | os.PathLike[str]) -> bool:
        """Retira una entrada. True si estaba y se guardó el cambio."""
        try:
            key = path_key(path)
        except (ValueError, TypeError):
            return False
        with self._lock:
            records = self._load()
            kept = [r for r in records if path_key(r["path"]) != key]
            return len(kept) != len(records) and self._save(kept)

    def clear(self) -> bool:
        """Vacía el historial. True si quedó guardado."""
        with self._lock:
            return self._save([])

    def prune_missing(self) -> int:
        """Retira de verdad las entradas cuyo archivo ya no existe. Devuelve cuántas quitó."""
        with self._lock:
            records = self._load()
            kept = [r for r in records if _is_file(Path(r["path"]))]
            removed = len(records) - len(kept)
            if removed and not self._save(kept):
                return 0
            return removed

    # ---- persistencia ----
    def _load(self) -> list[dict[str, Any]]:
        try:
            raw = self._storage.read_bytes()
        except FileNotFoundError:
            return []
        except OSError:
            logger.warning("No se pudo leer el historial de recientes (%s).", self._storage, exc_info=True)
            return []
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:  # JSON inválido o bytes que no son UTF-8
            self._quarantine("no es un JSON válido")
            return []
        files = data.get("files") if isinstance(data, dict) else None
        if not isinstance(files, list):
            self._quarantine("no tiene la estructura esperada")
            return []
        records: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in files:
            record = _clean_record(item)
            if record is None:
                continue
            key = path_key(record["path"])
            if key not in seen:
                seen.add(key)
                records.append(record)
        return records[: self._max]

    def _quarantine(self, reason: str) -> None:
        """Aparta un historial ilegible para no perderlo en silencio y empezar de cero."""
        target = self._storage.with_name(self._storage.name + ".corrupt")
        logger.warning("Historial de recientes ilegible (%s): se aparta en %s.", reason, target)
        try:
            os.replace(self._storage, target)
        except OSError:
            logger.warning("No se pudo apartar el historial ilegible.", exc_info=True)

    def _save(self, records: list[dict[str, Any]]) -> bool:
        """Escribe el JSON de forma atómica: temporal en la misma carpeta + ``os.replace``."""
        payload = {"version": FORMAT_VERSION, "files": records}
        temp_name: str | None = None
        try:
            self._storage.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(
                dir=self._storage.parent, prefix=self._storage.name + ".", suffix=".tmp"
            )
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self._storage)
            temp_name = None
            return True
        except (OSError, TypeError, ValueError):
            logger.warning("No se pudo guardar el historial de recientes (%s).", self._storage, exc_info=True)
            return False
        finally:
            if temp_name is not None:
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass


def _clean_record(item: object) -> dict[str, Any] | None:
    """Una entrada válida, o ``None`` si hay que descartarla. Conserva los campos desconocidos."""
    if not isinstance(item, dict):
        return None
    path = item.get("path")
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        return None
    try:
        path_key(path)
    except (ValueError, TypeError, OSError):
        return None
    record = dict(item)
    record["last_opened"] = _parse_date(item.get("last_opened")).isoformat(timespec="seconds")
    return record


def _parse_date(value: object) -> datetime:
    """Fecha de la entrada; si falta o es ilegible, la época (queda al final de cualquier orden)."""
    if isinstance(value, str):
        try:
            return _to_utc(datetime.fromisoformat(value))
        except ValueError:
            pass
    return _EPOCH


def _is_file(path: Path) -> bool:
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False
