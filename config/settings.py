"""config/settings.py

Responsabilidad:
    - Reunir todos los valores configurables en un único lugar: rutas de
      E/S, DPI, nitidez, parámetros del modo semitono y opciones de GUI.
    - Resolver la carpeta de Descargas del sistema (default_downloads_dir)
      para que el resultado se guarde ahí y no en una carpeta del proyecto.

No conoce:
    - GUI, procesamiento de imágenes ni herramientas concretas.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

#: Carpeta de la aplicación dentro de la carpeta de datos del usuario.
APP_DATA_FOLDER = "LumineCreative"
#: Variable de entorno que fuerza la carpeta de datos (instalaciones portátiles y pruebas).
DATA_DIR_ENV = "LUMINE_DATA_DIR"
#: Subcarpeta de la carpeta de datos donde vive la caché de miniaturas.
THUMBNAILS_FOLDER = "thumbnails"


def default_downloads_dir() -> Path:
    """Carpeta de Descargas del sistema del usuario.

    Comprueba las variantes de nombre más comunes ("Downloads", "Descargas");
    si ninguna existe, crea "Downloads" en el home del usuario.
    """
    home = Path.home()
    for name in ("Downloads", "Descargas"):
        candidate = home / name
        if candidate.is_dir():
            return candidate
    fallback = home / "Downloads"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def default_user_data_dir() -> Path:
    """Carpeta de datos del usuario para la aplicación (historial de recientes, etc.).

    No se crea aquí: quien escriba la crea al guardar. Fuera del proyecto y de las imágenes.

    - ``LUMINE_DATA_DIR``, si está definida, manda sobre todo lo demás.
    - Windows: ``%APPDATA%\\LumineCreative`` (sin ``APPDATA``: ``~\\AppData\\Roaming``).
    - macOS: ``~/Library/Application Support/LumineCreative``.
    - Otros sistemas: ``$XDG_DATA_HOME/LumineCreative`` (si es una ruta absoluta) o
      ``~/.local/share/LumineCreative``.
    """
    override = os.environ.get(DATA_DIR_ENV, "").strip()
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_DATA_HOME", "")
        base = Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".local" / "share"
    return base / APP_DATA_FOLDER


@dataclass(frozen=True)
class Settings:
    """Configuración inmutable. Se inyecta; nadie la lee como global."""

    # Identidad
    app_title: str = "Lumine Creative"
    author: str = "by Gerson Moncada"

    # Entrada / salida
    # Formatos que se pueden ABRIR. Guardar sigue limitado a PNG y JPG (``tools.image_loader.SAVE_FORMATS``).
    allowed_extensions: frozenset[str] = frozenset(
        {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
    )
    output_dir: Path = field(default_factory=default_downloads_dir)
    # Datos del usuario (historial de archivos recientes; después, miniaturas)
    data_dir: Path = field(default_factory=default_user_data_dir)
    recent_files_limit: int = 20
    # Miniaturas: caja máxima (ancho, alto) en píxeles, calidad JPEG y tamaño máximo de la caché.
    thumbnail_max_size: tuple[int, int] = (256, 256)
    thumbnail_jpeg_quality: int = 85
    thumbnail_cache_max_bytes: int = 50 * 1024 * 1024
    output_suffix: str = "_editada"
    jpg_quality: int = 95  # calidad JPG explícita (el valor por defecto de Pillow es 75)

    # Tamaño y resolución (herramienta aparte, ancho+alto+PPI independientes)
    resolution_default_ppi: int = 300
    resolution_dpi_fallback: int = 72  # solo para cálculos si la imagen no trae DPI
    resolution_max_recommended_px: int = 20_000  # advertencia, no bloquea

    # Nitidez (mismos valores del script original)
    sharpen_radius: float = 2
    sharpen_percent: int = 150
    sharpen_threshold: int = 3

    # Fondo semitono (mismos valores del script original)
    comic_black_threshold: int = 22
    comic_pattern_contrast: float = 3.0
    comic_blend_alpha: float = 0.18

    # Logging (esto es un registro técnico interno, no una descarga del usuario)
    log_dir: Path = BASE_DIR / "logs"

    # GUI
    window_size: str = "1000x760"
    appearance_mode: str = "dark"  # "dark" | "light" | "system"
    color_theme: str = "blue"

    @property
    def thumbnails_dir(self) -> Path:
        """Caché de miniaturas: ``<data_dir>/thumbnails`` (respeta ``LUMINE_DATA_DIR``)."""
        return self.data_dir / THUMBNAILS_FOLDER


def get_settings() -> Settings:
    """Devuelve la configuración por defecto."""
    return Settings()
