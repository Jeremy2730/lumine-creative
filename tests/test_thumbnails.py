"""tests/test_thumbnails.py

Responsabilidad:
    - ``ThumbnailService``: generación proporcional, formatos, EXIF, transparencia, caché
      (reutilización, invalidación, corrupción, escritura atómica, límite y limpieza), rutas
      especiales, independencia de Tkinter y compatibilidad con ``LUMINE_DATA_DIR``.

No conoce:
    - Widgets. Todo va a carpetas temporales (``tmp_path``); nunca a la caché real del usuario.
"""
import os
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from app.application import build_thumbnail_service
from app.services import thumbnails as thumbs
from app.services.thumbnails import Thumbnail, ThumbnailService
from config.settings import THUMBNAILS_FOLDER, Settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def make_service(tmp_path: Path, **kwargs) -> ThumbnailService:
    return ThumbnailService(tmp_path / "cache", **kwargs)


def noisy(size, mode="RGB", seed=0):
    rng = np.random.default_rng(seed)
    channels = len(mode)
    data = rng.integers(0, 256, (size[1], size[0], channels), dtype=np.uint8)
    return Image.fromarray(data if channels > 1 else data[:, :, 0], mode)


def cache_files(service: ThumbnailService) -> list[Path]:
    return sorted(p for p in service.cache_dir.glob("*") if p.is_file()) if service.cache_dir.exists() else []


# 1. Generación -------------------------------------------------------------------------------
def test_generates_thumbnail_file_in_cache(tmp_path):
    src = tmp_path / "foto.jpg"
    noisy((800, 600)).save(src)
    service = make_service(tmp_path)
    result = service.get(src)
    assert isinstance(result, Thumbnail)
    assert result.path.is_file() and result.path.parent == service.cache_dir
    assert result.from_cache is False and result.has_alpha is False
    assert result.size == (256, 192)
    with Image.open(result.path) as img:
        assert img.size == result.size and img.format == "JPEG"
    assert result.load_image().size == result.size


def test_load_image_is_independent_of_file(tmp_path):
    src = tmp_path / "a.png"
    noisy((50, 50)).save(src)
    result = make_service(tmp_path).get(src)
    image = result.load_image()
    result.path.unlink()
    assert image.getpixel((0, 0)) is not None  # ya cargada


# 2. Proporción -------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1000, 400), (400, 1000), (999, 777), (301, 300), (5000, 7)])
def test_keeps_aspect_ratio(tmp_path, size):
    src = tmp_path / "p.png"
    Image.new("RGB", size, "teal").save(src)
    result = make_service(tmp_path).get(src)
    w, h = result.size
    assert w >= 1 and h >= 1
    # La dimensión menor solo puede diferir del valor exacto por el redondeo a píxel entero.
    if w >= h:
        assert abs(h - w * size[1] / size[0]) <= 1
    else:
        assert abs(w - h * size[0] / size[1]) <= 1


def test_extreme_ratio_never_zero_pixels(tmp_path):
    src = tmp_path / "x.png"
    Image.new("RGB", (10000, 3), "red").save(src)
    result = make_service(tmp_path).get(src)
    assert result is not None and result.size[1] >= 1


# 3. Límites máximos --------------------------------------------------------------------------
def test_never_exceeds_max_size_and_does_not_upscale(tmp_path):
    big, small = tmp_path / "big.png", tmp_path / "small.png"
    Image.new("RGB", (3000, 2000), "red").save(big)
    Image.new("RGB", (40, 30), "red").save(small)
    service = make_service(tmp_path, max_size=(100, 80))
    assert service.get(big).size == (100, 67)
    assert service.get(small).size == (40, 30)  # sin ampliar


def test_max_size_is_configurable_and_changes_cache_entry(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (400, 400), "red").save(src)
    a = make_service(tmp_path, max_size=(64, 64))
    b = make_service(tmp_path, max_size=(128, 128))
    assert a.get(src).size == (64, 64)
    assert b.get(src).size == (128, 128)
    assert b.get(src).from_cache is True
    assert len(cache_files(a)) == 1  # la de 64 px se retiró al generar la de 128 px


def test_invalid_configuration_rejected(tmp_path):
    with pytest.raises(ValueError):
        ThumbnailService(tmp_path, max_size=(0, 10))
    with pytest.raises(ValueError):
        ThumbnailService(tmp_path, max_cache_bytes=-1)
    with pytest.raises(ValueError):
        ThumbnailService(tmp_path, jpeg_quality=0)


def test_jpeg_quality_changes_file_size(tmp_path):
    src = tmp_path / "n.png"
    noisy((600, 600)).save(src)
    low = make_service(tmp_path / "l", jpeg_quality=20).get(src)
    high = make_service(tmp_path / "h", jpeg_quality=95).get(src)
    assert low.path.stat().st_size < high.path.stat().st_size


# 4. Transparencia ----------------------------------------------------------------------------
def test_png_with_transparency_stays_png_with_alpha(tmp_path):
    src = tmp_path / "t.png"
    img = Image.new("RGBA", (400, 400), (255, 0, 0, 0))
    img.paste((0, 255, 0, 255), (100, 100, 300, 300))
    img.save(src)
    result = make_service(tmp_path).get(src)
    assert result.has_alpha is True and result.path.suffix == ".png"
    with Image.open(result.path) as out:
        assert out.mode == "RGBA"
        assert out.getchannel("A").getextrema()[0] == 0  # sigue habiendo píxeles transparentes
        assert out.getpixel((0, 0))[3] == 0


def test_opaque_rgba_becomes_jpeg(tmp_path):
    src = tmp_path / "o.png"
    Image.new("RGBA", (100, 100), (10, 20, 30, 255)).save(src)
    result = make_service(tmp_path).get(src)
    assert result.has_alpha is False and result.path.suffix == ".jpg"


def test_transparent_palette_gif_keeps_transparency(tmp_path):
    src = tmp_path / "t.gif"
    pal = Image.new("P", (60, 60), 0)
    pal.putpalette([255, 0, 0, 0, 255, 0] + [0] * 250 * 3)
    pal.paste(1, (20, 20, 40, 40))
    pal.save(src, transparency=0)
    result = make_service(tmp_path).get(src)
    assert result.has_alpha is True
    assert result.load_image().getchannel("A").getextrema()[0] == 0


# 5. Formatos ---------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name",
    ["a.jpg", "a.jpeg", "a.jpe", "a.jfif", "a.png", "a.webp", "a.bmp", "a.gif", "a.tif", "a.tiff"],
)
def test_supported_formats(tmp_path, name):
    src = tmp_path / name
    fmt = {".jpe": "JPEG", ".jfif": "JPEG", ".jpeg": "JPEG", ".jpg": "JPEG", ".tif": "TIFF"}.get(
        src.suffix, src.suffix[1:].upper()
    )
    noisy((500, 300)).save(src, format=fmt)
    result = make_service(tmp_path).get(src)
    assert result is not None, name
    assert result.size == (256, 154)


def test_extension_is_not_what_decides(tmp_path):
    src = tmp_path / "disfrazada.png"
    noisy((100, 100)).save(src, format="JPEG")
    assert make_service(tmp_path).get(src) is not None


def test_unsupported_formats_return_none(tmp_path):
    txt = tmp_path / "nota.txt"
    txt.write_text("hola", encoding="utf-8")
    ico = tmp_path / "i.ico"
    Image.new("RGBA", (32, 32), "red").save(ico)
    service = make_service(tmp_path)
    assert service.get(txt) is None
    assert service.get(ico) is None
    assert cache_files(service) == []


def test_animated_gif_uses_first_frame(tmp_path):
    src = tmp_path / "a.gif"
    frames = [Image.new("RGB", (80, 40), c) for c in ("red", "blue", "green")]
    frames[0].save(src, save_all=True, append_images=frames[1:], duration=50)
    result = make_service(tmp_path).get(src)
    r, g, b = result.load_image().convert("RGB").getpixel((5, 5))
    assert r > 200 and b < 60


def test_animated_webp_uses_first_frame(tmp_path):
    src = tmp_path / "a.webp"
    frames = [Image.new("RGB", (80, 40), c) for c in ("red", "blue")]
    frames[0].save(src, save_all=True, append_images=frames[1:], duration=50, lossless=True)
    result = make_service(tmp_path).get(src)
    r, g, b = result.load_image().convert("RGB").getpixel((5, 5))
    assert r > 200 and b < 60


def test_multipage_tiff_uses_first_page(tmp_path):
    src = tmp_path / "m.tif"
    pages = [Image.new("RGB", (60, 60), "red"), Image.new("RGB", (30, 30), "blue")]
    pages[0].save(src, save_all=True, append_images=pages[1:])
    result = make_service(tmp_path).get(src)
    assert result.size == (60, 60)
    r, _, b = result.load_image().getpixel((5, 5))
    assert r > 200 and b < 60


@pytest.mark.parametrize("mode", ["L", "1", "CMYK", "LA", "P"])
def test_other_modes(tmp_path, mode):
    src = tmp_path / f"{mode}.tif"
    Image.new(mode, (200, 100)).save(src)
    assert make_service(tmp_path).get(src) is not None


def test_sixteen_bit_image_is_normalized_not_saturated(tmp_path):
    src = tmp_path / "g16.tif"
    ramp = np.tile(np.linspace(0, 65535, 512, dtype=np.uint16), (64, 1))
    Image.fromarray(ramp).save(src)
    result = make_service(tmp_path).get(src)
    assert result is not None
    gray = np.asarray(result.load_image().convert("L"), dtype=float)
    assert gray[:, 0].mean() < 20 and gray[:, -1].mean() > 235
    assert 80 < gray[:, gray.shape[1] // 2].mean() < 175  # no saturada


def test_high_resolution_image(tmp_path):
    src = tmp_path / "grande.png"
    Image.new("RGB", (9000, 6000), "navy").save(src, compress_level=1)
    result = make_service(tmp_path).get(src)
    assert result.size == (256, 171)


def test_decompression_bomb_is_handled(tmp_path, monkeypatch):
    src = tmp_path / "b.png"
    Image.new("RGB", (400, 400), "red").save(src)
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)  # >2x el límite: DecompressionBombError
    assert make_service(tmp_path).get(src) is None


# 6. EXIF -------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "orientation,expected",
    [(1, (200, 100)), (3, (200, 100)), (6, (100, 200)), (8, (100, 200)), (5, (100, 200))],
)
def test_exif_orientation_applied(tmp_path, orientation, expected):
    src = tmp_path / f"o{orientation}.jpg"
    exif = Image.Exif()
    exif[274] = orientation
    Image.new("RGB", (200, 100), "red").save(src, exif=exif)
    assert make_service(tmp_path).get(src).size == expected


def test_exif_rotation_moves_content(tmp_path):
    src = tmp_path / "r.jpg"
    base = Image.new("RGB", (200, 100), "white")
    base.paste((255, 0, 0), (0, 0, 100, 100))  # mitad izquierda roja
    exif = Image.Exif()
    exif[274] = 6  # girar 90° horario para mostrar: la izquierda pasa a ser la parte superior
    base.save(src, exif=exif, quality=95)
    out = make_service(tmp_path).get(src).load_image()
    assert out.size == (100, 200)
    top, bottom = out.getpixel((50, 20)), out.getpixel((50, 180))
    assert top[0] > 200 and top[1] < 80
    assert bottom[1] > 200


def test_exif_does_not_modify_original(tmp_path):
    src = tmp_path / "o.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (200, 100), "red").save(src, exif=exif)
    before = src.read_bytes()
    make_service(tmp_path).get(src)
    assert src.read_bytes() == before


# 7-9. Reutilización e invalidación -----------------------------------------------------------
def test_reuses_valid_thumbnail(tmp_path, monkeypatch):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    service = make_service(tmp_path)
    first = service.get(src)
    monkeypatch.setattr(ThumbnailService, "_render", lambda *a, **k: pytest.fail("no debía regenerar"))
    second = service.get(src)
    assert second.from_cache is True and second.path == first.path
    assert first.path.read_bytes() == second.path.read_bytes()


def test_reuse_across_service_instances(tmp_path):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    make_service(tmp_path).get(src)
    assert make_service(tmp_path).get(src).from_cache is True


def test_regenerates_when_mtime_changes(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (300, 300), "red").save(src)
    service = make_service(tmp_path)
    first = service.get(src)
    stat = src.stat()
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))  # mismo tamaño, otra fecha
    second = service.get(src)
    assert second.from_cache is False and second.path != first.path
    assert not first.path.exists()  # la vieja se retira
    assert len(cache_files(service)) == 1


def test_regenerates_when_size_changes_even_with_same_mtime(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (300, 300), "red").save(src)
    service = make_service(tmp_path)
    first = service.get(src)
    mtime = src.stat().st_mtime_ns
    noisy((300, 300), seed=3).save(src)  # contenido y tamaño distintos
    os.utime(src, ns=(mtime, mtime))  # misma fecha que antes
    second = service.get(src)
    assert second.from_cache is False
    assert second.path != first.path
    assert not first.path.exists()


def test_new_content_is_reflected(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (100, 100), "red").save(src)
    service = make_service(tmp_path)
    service.get(src)
    Image.new("RGB", (100, 100), "blue").save(src)
    stat = src.stat()
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10_000_000_000))
    r, g, b = service.get(src).load_image().getpixel((5, 5))
    assert b > 200 and r < 60


def test_changing_quality_regenerates(tmp_path):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    cache = tmp_path / "cache"
    ThumbnailService(cache, jpeg_quality=50).get(src)
    result = ThumbnailService(cache, jpeg_quality=90).get(src)
    assert result.from_cache is False
    assert len(list(cache.glob("*.jpg"))) == 1


# 10. Original inexistente --------------------------------------------------------------------
def test_missing_original_returns_none_and_keeps_cache(tmp_path):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    service = make_service(tmp_path)
    cached = service.get(src)
    src.unlink()
    assert service.get(src) is None
    assert cached.path.exists()  # puede ser una unidad desconectada: no se borra sola


def test_missing_original_never_creates_cache_dir(tmp_path):
    service = make_service(tmp_path)
    assert service.get(tmp_path / "no_existe.png") is None
    assert not service.cache_dir.exists()


def test_directory_and_invalid_paths_return_none(tmp_path):
    service = make_service(tmp_path)
    assert service.get(tmp_path) is None
    assert service.get("") is None
    assert service.get("bad\x00name.png") is None
    assert service.get(None) is None  # type: ignore[arg-type]
    assert service.get(123) is None  # type: ignore[arg-type]


# 11. Imagen dañada ---------------------------------------------------------------------------
def test_damaged_images_return_none(tmp_path):
    service = make_service(tmp_path)
    garbage = tmp_path / "basura.png"
    garbage.write_bytes(os.urandom(2048))
    empty = tmp_path / "vacia.jpg"
    empty.write_bytes(b"")
    good = tmp_path / "ok.png"
    noisy((300, 300)).save(good)
    truncated = tmp_path / "cortada.png"
    truncated.write_bytes(good.read_bytes()[: good.stat().st_size // 2])
    for bad in (garbage, empty, truncated):
        assert service.get(bad) is None, bad.name
    assert cache_files(service) == []  # no queda nada a medias


def test_damaged_original_does_not_disturb_others(tmp_path):
    service = make_service(tmp_path)
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    good = tmp_path / "good.png"
    noisy((50, 50)).save(good)
    assert service.get(bad) is None
    assert service.get(good) is not None


# 12. Caché corrupta --------------------------------------------------------------------------
@pytest.mark.parametrize("damage", ["garbage", "truncated", "empty"])
def test_corrupt_cache_entry_is_regenerated(tmp_path, damage):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    service = make_service(tmp_path)
    first = service.get(src)
    data = first.path.read_bytes()
    first.path.write_bytes({"garbage": b"xx" * 50, "truncated": data[: len(data) // 2], "empty": b""}[damage])
    second = service.get(src)
    assert second is not None and second.from_cache is False
    assert second.load_image().size == second.size
    assert service.get(src).from_cache is True


def test_oversized_cache_entry_is_rejected(tmp_path):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    service = make_service(tmp_path, max_size=(64, 64))
    first = service.get(src)
    noisy((300, 300)).save(first.path, format="JPEG")  # una imagen válida pero fuera de la caja
    second = service.get(src)
    assert second.from_cache is False and second.size == (64, 64)


def test_cache_path_that_is_a_file_does_not_raise(tmp_path):
    blocker = tmp_path / "cache"
    blocker.write_text("soy un archivo", encoding="utf-8")
    src = tmp_path / "a.png"
    noisy((50, 50)).save(src)
    assert ThumbnailService(blocker).get(src) is None  # no se puede crear la carpeta


# 13. Escritura atómica -----------------------------------------------------------------------
def test_failed_replace_leaves_no_partial_file(tmp_path, monkeypatch):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    service = make_service(tmp_path)

    def boom(*args, **kwargs):
        raise OSError("disco lleno")

    monkeypatch.setattr(thumbs.os, "replace", boom)
    assert service.get(src) is None
    assert cache_files(service) == []  # ni destino ni temporal


def test_failed_write_keeps_previous_thumbnail(tmp_path, monkeypatch):
    src = tmp_path / "a.png"
    Image.new("RGB", (300, 300), "red").save(src)
    service = make_service(tmp_path)
    first = service.get(src)
    stat = src.stat()
    os.utime(src, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    monkeypatch.setattr(thumbs.os, "replace", lambda *a, **k: (_ for _ in ()).throw(OSError("x")))
    assert service.get(src) is None
    assert first.path.exists()  # la anterior sigue ahí, intacta
    assert Image.open(first.path).size == first.size


def test_write_goes_through_temporary_file_in_same_folder(tmp_path, monkeypatch):
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    service = make_service(tmp_path)
    calls = []
    real_replace = os.replace

    def spy(a, b, *args, **kwargs):
        calls.append((Path(a), Path(b)))
        assert Path(a).exists() and not Path(b).exists()  # destino aún no existe: aparece de golpe
        return real_replace(a, b, *args, **kwargs)

    monkeypatch.setattr(thumbs.os, "replace", spy)
    result = service.get(src)
    assert len(calls) == 1
    tmp, target = calls[0]
    assert tmp.parent == target.parent == service.cache_dir
    assert tmp.name.startswith(".tmp-") and target == result.path
    assert not tmp.exists()


def test_clear_removes_orphan_temporaries(tmp_path):
    service = make_service(tmp_path)
    service.cache_dir.mkdir()
    orphan = service.cache_dir / ".tmp-abc.part"
    orphan.write_bytes(b"x")
    service.clear()
    assert not orphan.exists()


# 14. Limpieza --------------------------------------------------------------------------------
def make_images(tmp_path, count, size=(400, 400)):
    paths = []
    for i in range(count):
        p = tmp_path / f"img{i}.png"
        noisy(size, seed=i).save(p)
        paths.append(p)
    return paths


def test_remove_deletes_only_that_thumbnail_not_original(tmp_path):
    a, b = make_images(tmp_path, 2)
    service = make_service(tmp_path)
    ta, tb = service.get(a), service.get(b)
    assert service.remove(a) == 1
    assert not ta.path.exists() and tb.path.exists()
    assert a.exists() and b.exists()
    assert service.remove(a) == 0


def test_retain_drops_thumbnails_of_unlisted_files(tmp_path):
    a, b, c = make_images(tmp_path, 3)
    service = make_service(tmp_path)
    for p in (a, b, c):
        service.get(p)
    assert service.retain([a, str(c)]) == 1
    assert len(cache_files(service)) == 2
    assert all(p.exists() for p in (a, b, c))
    assert service.retain([]) == 2
    assert cache_files(service) == []


def test_retain_ignores_invalid_items(tmp_path):
    (a,) = make_images(tmp_path, 1)
    service = make_service(tmp_path)
    service.get(a)
    assert service.retain([a, None, "bad\x00"]) == 0  # type: ignore[list-item]


def test_clear_removes_only_thumbnails(tmp_path):
    a, b = make_images(tmp_path, 2)
    service = make_service(tmp_path)
    service.get(a)
    service.get(b)
    foreign = service.cache_dir / "mis_notas.txt"
    foreign.write_text("no tocar", encoding="utf-8")
    assert service.clear() == 2
    assert foreign.read_text(encoding="utf-8") == "no tocar"
    assert a.exists() and b.exists()
    assert service.cache_size() == 0


def test_foreign_files_are_never_deleted_by_prune(tmp_path):
    a, b = make_images(tmp_path, 2)
    service = make_service(tmp_path, max_cache_bytes=0)
    service.cache_dir.mkdir()
    foreign = service.cache_dir / "00000000000000000000000000000000.png"  # nombre casi igual, sin el patrón
    foreign.write_bytes(b"x" * 1000)
    service.get(a)
    service.get(b)
    assert foreign.exists()


# 15. Límite de almacenamiento ----------------------------------------------------------------
def test_cache_size_limit_is_enforced_least_recently_used_first(tmp_path):
    paths = make_images(tmp_path, 4)
    probe = make_service(tmp_path / "probe")
    one = probe.get(paths[0]).path.stat().st_size
    service = make_service(tmp_path, max_cache_bytes=int(one * 2.5))
    results = []
    for i, p in enumerate(paths[:3]):
        r = service.get(p)
        os.utime(r.path, (1_000_000 + i, 1_000_000 + i))  # orden de uso determinista
        results.append(r)
    # Al generar la tercera ya hubo recorte: la más antigua (la primera) se fue.
    assert service.cache_size() <= service.max_cache_bytes
    assert not results[0].path.exists()
    assert results[2].path.exists()


def test_reading_a_thumbnail_protects_it_from_cleanup(tmp_path):
    paths = make_images(tmp_path, 3)
    probe = make_service(tmp_path / "probe")
    one = probe.get(paths[0]).path.stat().st_size
    service = make_service(tmp_path, max_cache_bytes=int(one * 2.5))
    first = service.get(paths[0])
    second = service.get(paths[1])
    os.utime(first.path, (1_000_000, 1_000_000))
    os.utime(second.path, (1_000_100, 1_000_100))
    service.get(paths[0])  # la «toca»: pasa a ser la más reciente
    service.get(paths[2])
    assert first.path.exists() and not second.path.exists()


def test_limit_never_deletes_the_thumbnail_just_written(tmp_path):
    (a,) = make_images(tmp_path, 1)
    service = make_service(tmp_path, max_cache_bytes=1)  # imposible de cumplir
    result = service.get(a)
    assert result is not None and result.path.exists()


def test_prune_applies_limit_on_demand(tmp_path):
    paths = make_images(tmp_path, 3)
    big = make_service(tmp_path)
    for p in paths:
        big.get(p)
    total = big.cache_size()
    small = ThumbnailService(big.cache_dir, max_cache_bytes=total // 2)
    assert small.prune() >= 1
    assert small.cache_size() <= total // 2
    assert all(p.exists() for p in paths)


def test_zero_limit_keeps_cache_empty_between_calls(tmp_path):
    a, b = make_images(tmp_path, 2)
    service = make_service(tmp_path, max_cache_bytes=0)
    service.get(a)
    service.get(b)
    assert len(cache_files(service)) == 1  # solo la última (la recién escrita está protegida)


# 16. Rutas especiales ------------------------------------------------------------------------
@pytest.mark.parametrize(
    "folder,name",
    [
        ("niños y ñandú", "foto cámara ñ.png"),
        ("日本語フォルダ", "画像.png"),
        ("with space & (parens) [x]", "a'b;c#d%e.png"),
        ("emoji 😀", "😀.png"),
        ("Ünïcödé", "ÀÉÎÕÜ.JPG"),
    ],
)
def test_unicode_and_special_paths(tmp_path, folder, name):
    d = tmp_path / folder
    try:
        d.mkdir()
        src = d / name
        noisy((300, 200)).save(src, format="PNG" if name.lower().endswith("png") else "JPEG")
    except OSError:
        pytest.skip("el sistema de archivos no admite este nombre")
    service = make_service(tmp_path)
    first = service.get(src)
    assert first is not None and first.size == (256, 171)
    assert service.get(str(src)).from_cache is True  # str y Path dan la misma miniatura
    assert all(c in "0123456789abcdefjpgnv_x.q" for c in first.path.name)  # nombre de caché ASCII seguro


def test_same_name_in_different_folders_does_not_collide(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    pa, pb = tmp_path / "a" / "x.png", tmp_path / "b" / "x.png"
    Image.new("RGB", (100, 100), "red").save(pa)
    Image.new("RGB", (100, 100), "blue").save(pb)
    os.utime(pb, ns=(pa.stat().st_atime_ns, pa.stat().st_mtime_ns))
    service = make_service(tmp_path)
    ta, tb = service.get(pa), service.get(pb)
    assert ta.path != tb.path
    assert service.cache_key(pa) != service.cache_key(pb)
    assert ta.load_image().getpixel((5, 5))[0] > 200
    assert tb.load_image().getpixel((5, 5))[2] > 200


def test_equivalent_paths_share_the_same_key(tmp_path):
    src = tmp_path / "a.png"
    Image.new("RGB", (10, 10)).save(src)
    service = make_service(tmp_path)
    assert service.cache_key(src) == service.cache_key(tmp_path / "sub" / ".." / "a.png")
    assert service.cache_key(src) == service.cache_key(str(src))
    assert len(service.cache_key(src)) == 32


def test_cache_names_are_deterministic(tmp_path):
    src = tmp_path / "a.png"
    noisy((50, 50)).save(src)
    one = make_service(tmp_path / "x").get(src).path.name
    two = make_service(tmp_path / "y").get(src).path.name
    assert one == two
    assert one.startswith(make_service(tmp_path).cache_key(src) + "_")


@pytest.mark.skipif(os.name != "nt", reason="solo Windows distingue/normaliza mayúsculas y barras")
def test_windows_case_and_slash_insensitive(tmp_path):
    src = tmp_path / "Foto.png"
    Image.new("RGB", (10, 10)).save(src)
    service = make_service(tmp_path)
    assert service.cache_key(src) == service.cache_key(str(src).upper().replace("\\", "/"))


# 17. Independencia de Tkinter ----------------------------------------------------------------
def test_module_does_not_import_tkinter_or_gui():
    code = (
        "import sys\n"
        "sys.modules['tkinter'] = None\n"  # cualquier import de tkinter fallaría
        "sys.modules['customtkinter'] = None\n"
        f"sys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
        "import app.services.thumbnails as m\n"
        "bad = [n for n in sys.modules if n.split('.')[0] in ('tkinter', 'customtkinter', 'gui', '_tkinter')"
        " and sys.modules[n] is not None]\n"
        "assert not bad, bad\n"
        "print('ok')\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd=PROJECT_ROOT)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "ok"


def test_module_source_has_no_gui_or_recent_files_imports():
    import ast

    tree = ast.parse(Path(thumbs.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not [m for m in imported if m.split(".")[0] in ("tkinter", "customtkinter", "gui")]
    assert "app.services.recent_files" not in imported
    assert not any(m.startswith("app.controllers") for m in imported)


# 18. LUMINE_DATA_DIR -------------------------------------------------------------------------
def test_settings_thumbnails_dir_follows_lumine_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("LUMINE_DATA_DIR", str(tmp_path / "portable"))
    settings = Settings()
    assert settings.data_dir == tmp_path / "portable"
    assert settings.thumbnails_dir == tmp_path / "portable" / THUMBNAILS_FOLDER == tmp_path / "portable" / "thumbnails"


def test_factory_builds_service_from_settings_inside_data_dir(tmp_path, monkeypatch):
    data = tmp_path / "datos"
    monkeypatch.setenv("LUMINE_DATA_DIR", str(data))
    settings = Settings(thumbnail_max_size=(64, 48), thumbnail_jpeg_quality=70, thumbnail_cache_max_bytes=12345)
    service = build_thumbnail_service(settings)
    assert service.cache_dir == data / "thumbnails"
    assert service.max_size == (64, 48) and service.jpeg_quality == 70 and service.max_cache_bytes == 12345
    src = tmp_path / "a.png"
    noisy((300, 300)).save(src)
    result = service.get(src)
    assert result.path.parent == data / "thumbnails" and result.size == (48, 48)
    assert data in result.path.parents  # todo dentro de LUMINE_DATA_DIR, nada en la carpeta real del usuario


def test_default_settings_values_are_reasonable():
    s = Settings()
    assert s.thumbnail_max_size == (256, 256)
    assert 1 <= s.thumbnail_jpeg_quality <= 95
    assert s.thumbnail_cache_max_bytes >= 1024 * 1024


def test_building_the_service_does_not_touch_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("LUMINE_DATA_DIR", str(tmp_path / "datos"))
    build_thumbnail_service(Settings())
    assert not (tmp_path / "datos").exists()


def test_conftest_isolates_user_data_dir():
    assert os.environ["LUMINE_DATA_DIR"] and "lumine_user_data" in os.environ["LUMINE_DATA_DIR"]


# Concurrencia --------------------------------------------------------------------------------
def test_concurrent_requests_are_safe(tmp_path):
    paths = make_images(tmp_path, 4, size=(200, 200))
    service = make_service(tmp_path)
    errors, results = [], []

    def worker():
        try:
            for p in paths * 3:
                results.append(service.get(p))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and all(r is not None for r in results)
    assert len(cache_files(service)) == 4
    assert not list(service.cache_dir.glob(".tmp-*"))
