"""app/services/thumbnails.py

Responsabilidad:
    - Generar miniaturas proporcionales (sin deformar, sin ampliar) de imágenes en disco y
      guardarlas en una caché dentro de la carpeta de datos del usuario
      (``<data_dir>/thumbnails``; ver ``config.settings.Settings.thumbnails_dir``).
    - Reutilizar la miniatura mientras el original no cambie y regenerarla cuando cambie.
    - Mantener la caché acotada (límite de bytes configurable) con una limpieza sencilla.

No conoce:
    - Tkinter, ventanas ni controladores. Devuelve rutas de archivo (``Thumbnail.path``) o una
      imagen PIL (``Thumbnail.load_image()``); convertirla a un widget es cosa de la interfaz.
    - ``RecentFiles``: recibe rutas como argumento. La futura pantalla de inicio coordina ambos
      servicios (``thumbnails.get(entry.path)``; ``thumbnails.retain(...)`` para depurar).

Caché:
    - Nombre: ``{hash}_{tamaño}_{mtime_ns}_{ancho}x{alto}_q{calidad}_v{versión}.{png|jpg}``.
      ``hash`` = SHA-256 (32 hex) de la ruta normalizada (``normcase(abspath)``: en Windows no distingue
      mayúsculas ni ``/`` frente a ``\\``). ``tamaño`` y ``mtime_ns`` son los del ORIGINAL: si cambia
      cualquiera de los dos, el nombre esperado cambia y la miniatura vieja deja de servir. La caja
      máxima, la calidad y la versión del formato también van en el nombre: cambiar un ajuste regenera.
    - PNG si la miniatura tiene transparencia real (algún píxel no opaco); JPEG si no. Nunca se aplana
      una imagen transparente sobre un fondo inventado.
    - Escritura atómica: archivo temporal en la misma carpeta + ``os.replace``.
    - Solo se tocan archivos con este patrón de nombre y los temporales ``.tmp-*`` propios. Nunca se
      borra un original ni ningún otro archivo de la carpeta.

Invalidación:
    - Al generar una miniatura nueva se borran las anteriores del mismo original (otra fecha, tamaño,
      caja o calidad).
    - Una miniatura ilegible o con dimensiones imposibles se descarta y se regenera.
    - Un original ausente devuelve ``None`` y no toca la caché (puede ser una unidad desconectada);
      ``remove``/``retain`` la depuran cuando quien coordina lo decide.

Limpieza:
    - Tras cada escritura, si la caché supera ``max_cache_bytes`` se borran las miniaturas menos
      usadas (por fecha de último uso: leer una miniatura la «toca») hasta bajar del límite. La
      recién escrita no se borra.

Notas:
    - Es un extra: ``get`` no lanza excepciones por archivos dañados, formatos no admitidos, discos
      llenos o carpetas sin permiso; se registran en el log y devuelve ``None``.
    - Se lee solo el primer fotograma/página (GIF, WebP animado, TIFF multipágina).
    - Se aplica la orientación EXIF. El perfil ICC no se conserva (la miniatura es solo una vista previa).
    - Generar es trabajo de CPU y disco: la interfaz debe llamarlo fuera del hilo principal.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageOps

from tools.image_loader import _to_8_bit, has_transparency

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1
DEFAULT_MAX_SIZE = (256, 256)
DEFAULT_MAX_CACHE_BYTES = 50 * 1024 * 1024
DEFAULT_JPEG_QUALITY = 85
FOLDER_NAME = "thumbnails"

#: Formatos de Pillow que se aceptan como original (los que Lumine abre; MPO es un JPEG de varias imágenes).
SUPPORTED_FORMATS = frozenset({"JPEG", "MPO", "PNG", "WEBP", "BMP", "GIF", "TIFF"})
_HIGH_DEPTH_MODES = ("I;16", "I;16L", "I;16B", "I;16N", "I", "F")
_TMP_PREFIX = ".tmp-"
_NAME_RE = re.compile(r"^(?P<key>[0-9a-f]{32})_\d+_\d+_\d+x\d+_q\d+_v\d+\.(?:png|jpg)$")

__all__ = [
    "DEFAULT_JPEG_QUALITY",
    "DEFAULT_MAX_CACHE_BYTES",
    "DEFAULT_MAX_SIZE",
    "FOLDER_NAME",
    "FORMAT_VERSION",
    "SUPPORTED_FORMATS",
    "Thumbnail",
    "ThumbnailService",
]


@dataclass(frozen=True)
class Thumbnail:
    """Una miniatura lista en la caché."""

    path: Path  # archivo PNG/JPEG de la caché
    size: tuple[int, int]  # (ancho, alto) reales de la miniatura
    has_alpha: bool  # True si es PNG con transparencia
    from_cache: bool  # True si se reutilizó; False si se acaba de generar

    def load_image(self) -> Image.Image:
        """Imagen PIL independiente del archivo (ya cargada; el archivo queda libre)."""
        with Image.open(self.path) as img:
            img.load()
            return img.copy()


def _text_key(path: str | os.PathLike[str]) -> str:
    """Hash estable de la ruta normalizada (misma comparación léxica que ``RecentFiles``)."""
    normalized = os.path.normcase(os.path.abspath(os.fspath(path)))
    return hashlib.sha256(normalized.encode("utf-8", "surrogatepass")).hexdigest()[:32]


class ThumbnailService:
    """Genera y recupera miniaturas con caché en disco. Seguro entre hilos."""

    def __init__(
        self,
        cache_dir: str | os.PathLike[str],
        *,
        max_size: tuple[int, int] = DEFAULT_MAX_SIZE,
        max_cache_bytes: int = DEFAULT_MAX_CACHE_BYTES,
        jpeg_quality: int = DEFAULT_JPEG_QUALITY,
    ) -> None:
        width, height = max_size
        if width < 1 or height < 1:
            raise ValueError("max_size debe ser al menos 1x1")
        if max_cache_bytes < 0:
            raise ValueError("max_cache_bytes no puede ser negativo")
        if not 1 <= jpeg_quality <= 95:
            raise ValueError("jpeg_quality debe estar entre 1 y 95")
        self._dir = Path(cache_dir)
        self._box = (int(width), int(height))
        self._max_bytes = int(max_cache_bytes)
        self._quality = int(jpeg_quality)
        self._lock = threading.RLock()

    # ---- propiedades ----
    @property
    def cache_dir(self) -> Path:
        return self._dir

    @property
    def max_size(self) -> tuple[int, int]:
        return self._box

    @property
    def max_cache_bytes(self) -> int:
        return self._max_bytes

    @property
    def jpeg_quality(self) -> int:
        return self._quality

    # ---- API principal ----
    def get(self, path: str | os.PathLike[str]) -> Thumbnail | None:
        """Miniatura de ``path`` (de la caché si sigue vigente; si no, se genera). Nunca lanza.

        ``None`` si el original no existe, está dañado, no es un formato admitido o no se pudo
        escribir la caché.
        """
        try:
            source = Path(os.fspath(path))
            if "\x00" in str(source):
                return None
            stat = source.stat()
            if not source.is_file():
                return None
            stem = self._stem(source, stat.st_size, stat.st_mtime_ns)
            with self._lock:
                cached = self._lookup(stem)
                if cached is not None:
                    return cached
                return self._generate(source, stem, stat.st_size, stat.st_mtime_ns)
        except (OSError, ValueError, TypeError) as exc:
            logger.debug("Miniatura no disponible para %r: %s", path, exc)
            return None
        except Exception:  # noqa: BLE001 - las miniaturas nunca deben tumbar a quien las pide
            logger.warning("Error inesperado al obtener la miniatura de %r", path, exc_info=True)
            return None

    def cache_key(self, path: str | os.PathLike[str]) -> str:
        """Identificador estable (hash) de ``path`` dentro de la caché."""
        return _text_key(path)

    def remove(self, path: str | os.PathLike[str]) -> int:
        """Borra las miniaturas de ``path`` (nunca el original). Devuelve cuántas borró."""
        with self._lock:
            return self._delete(lambda key: key == _text_key(path))

    def retain(self, paths: Iterable[str | os.PathLike[str]]) -> int:
        """Borra las miniaturas de cualquier archivo que NO esté en ``paths``. Devuelve cuántas.

        Pensado para que quien coordina el historial depure la caché con las rutas que conserva
        (incluidas las ausentes, que pueden volver).
        """
        keep = set()
        for item in paths:
            try:
                keep.add(_text_key(item))
            except (TypeError, ValueError):
                continue
        with self._lock:
            return self._delete(lambda key: key not in keep)

    def clear(self) -> int:
        """Vacía la caché de miniaturas. Devuelve cuántas borró."""
        with self._lock:
            removed = self._delete(lambda key: True)
            self._sweep_temporaries()
            return removed

    def cache_size(self) -> int:
        """Bytes que ocupan las miniaturas de la caché."""
        with self._lock:
            return sum(size for _, size, _ in self._entries())

    def prune(self) -> int:
        """Aplica el límite de almacenamiento: borra las menos usadas. Devuelve cuántas borró."""
        with self._lock:
            return self._prune(protect=None)

    # ---- nombres ----
    def _stem(self, source: Path, size: int, mtime_ns: int) -> str:
        width, height = self._box
        return (
            f"{_text_key(source)}_{size}_{mtime_ns}_{width}x{height}"
            f"_q{self._quality}_v{FORMAT_VERSION}"
        )

    # ---- lectura ----
    def _lookup(self, stem: str) -> Thumbnail | None:
        for ext, alpha in (("png", True), ("jpg", False)):
            candidate = self._dir / f"{stem}.{ext}"
            if not candidate.is_file():
                continue
            size = self._validate(candidate)
            if size is None:
                logger.warning("Miniatura corrupta descartada: %s", candidate.name)
                self._unlink(candidate)
                continue
            self._touch(candidate)
            return Thumbnail(candidate, size, alpha, True)
        return None

    def _validate(self, candidate: Path) -> tuple[int, int] | None:
        """Tamaño de la miniatura si el archivo es una imagen íntegra dentro de la caja; si no, None."""
        try:
            with Image.open(candidate) as img:
                img.load()  # decodifica entera: detecta archivos truncados
                width, height = img.size
            if width < 1 or height < 1 or width > self._box[0] or height > self._box[1]:
                return None
            return (width, height)
        except Exception:  # noqa: BLE001 - cualquier fallo = caché inservible
            return None

    # ---- generación ----
    def _generate(self, source: Path, stem: str, size: int, mtime_ns: int) -> Thumbnail | None:
        try:
            image = self._render(source)
        except Exception as exc:  # noqa: BLE001 - dañada, no admitida, demasiado grande...
            logger.info("No se pudo generar la miniatura de %s: %s", source, exc)
            return None
        has_alpha = image.mode == "RGBA"
        ext = "png" if has_alpha else "jpg"
        target = self._dir / f"{stem}.{ext}"
        try:
            self._write(image, target, has_alpha)
        except OSError as exc:
            logger.warning("No se pudo guardar la miniatura en %s: %s", self._dir, exc)
            return None
        finally:
            image.close()
        # Invalida las versiones anteriores del mismo original.
        key = stem.split("_", 1)[0]
        for name, _, path in self._entries():
            if path != target and self._key_of(name) == key:
                self._unlink(path)
        self._prune(protect=target)
        final = self._validate(target)
        if final is None:
            self._unlink(target)
            return None
        return Thumbnail(target, final, has_alpha, False)

    def _render(self, source: Path) -> Image.Image:
        """Miniatura en memoria: RGBA con transparencia real, RGB en otro caso."""
        with Image.open(source) as img:
            if img.format not in SUPPORTED_FORMATS:
                raise ValueError(f"formato no admitido: {img.format}")
            if img.format in ("JPEG", "MPO"):
                img.draft("RGB", self._box)  # decodificación reducida: mucho más rápido en fotos grandes
            img.seek(0)  # primer fotograma/página
            work = ImageOps.exif_transpose(img)
            if work.mode in _HIGH_DEPTH_MODES:
                work = _to_8_bit(work)
            if work.mode == "CMYK":
                work = work.convert("RGB")
            transparent = work.mode in ("RGBA", "LA", "PA", "La", "RGBa") or "transparency" in work.info
            work = work.convert("RGBA" if transparent else "RGB")
            work.thumbnail(self._box, Image.Resampling.LANCZOS, reducing_gap=2.0)
            if work.width < 1 or work.height < 1:
                raise ValueError("miniatura vacía")
            if work.mode == "RGBA" and not has_transparency(work):
                work = work.convert("RGB")  # alfa totalmente opaco: JPEG sin perder nada
            return work.copy()

    def _write(self, image: Image.Image, target: Path, has_alpha: bool) -> None:
        self._dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=_TMP_PREFIX, suffix=".part", dir=self._dir)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as handle:
                if has_alpha:
                    image.save(handle, "PNG", optimize=True)
                else:
                    image.save(handle, "JPEG", quality=self._quality, optimize=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, target)
        except BaseException:
            self._unlink(tmp)
            raise

    # ---- caché: listado y limpieza ----
    @staticmethod
    def _key_of(name: str) -> str | None:
        match = _NAME_RE.match(name)
        return match.group("key") if match else None

    def _entries(self) -> list[tuple[str, int, Path]]:
        """Miniaturas de la caché como (nombre, bytes, ruta); solo archivos con nuestro patrón."""
        found = []
        try:
            with os.scandir(self._dir) as scan:
                for item in scan:
                    if self._key_of(item.name) is None:
                        continue
                    try:
                        if item.is_file(follow_symlinks=False):
                            found.append((item.name, item.stat().st_size, Path(item.path)))
                    except OSError:
                        continue
        except OSError:
            return []
        return found

    def _delete(self, selector) -> int:
        removed = 0
        for name, _, path in self._entries():
            if selector(self._key_of(name)) and self._unlink(path):
                removed += 1
        return removed

    def _prune(self, protect: Path | None) -> int:
        entries = self._entries()
        total = sum(size for _, size, _ in entries)
        if total <= self._max_bytes:
            return 0
        dated = []
        for name, size, path in entries:
            try:
                dated.append((path.stat().st_mtime, name, size, path))
            except OSError:
                continue
        removed = 0
        for _, _, size, path in sorted(dated):  # las menos usadas primero
            if total <= self._max_bytes:
                break
            if protect is not None and path == protect:
                continue
            if self._unlink(path):
                total -= size
                removed += 1
        return removed

    def _sweep_temporaries(self) -> None:
        """Retira temporales ``.tmp-*`` huérfanos (un cierre brusco durante una escritura)."""
        try:
            with os.scandir(self._dir) as scan:
                for item in scan:
                    if item.name.startswith(_TMP_PREFIX) and item.name.endswith(".part"):
                        self._unlink(Path(item.path))
        except OSError:
            return

    @staticmethod
    def _touch(path: Path) -> None:
        try:
            os.utime(path, None)  # «último uso» para la limpieza
        except OSError:
            pass

    @staticmethod
    def _unlink(path: Path) -> bool:
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            logger.debug("No se pudo borrar %s: %s", path, exc)
            return False
