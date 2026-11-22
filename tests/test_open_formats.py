"""tests/test_open_formats.py

Responsabilidad:
    - Abrir TODOS los formatos admitidos (JPG, JPEG, JPE, JFIF, PNG, WebP, BMP, TIF, TIFF, GIF) a
      lo largo del flujo real: ``ImageLoader`` → ``FileService`` → motor → herramienta → guardado
      → reapertura, y las particularidades de la carga: 16 bits, TIFF sin resolución, animaciones,
      varias páginas, transparencia y perfiles ICC.
    - Que el guardado siga limitado a PNG y JPG.

No necesita pantalla.
"""
from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageCms, TiffImagePlugin

from app.application import build_controllers
from app.controllers.design_controller import StatusLevel
from config.settings import Settings
from core.exceptions import UnsupportedFormatError
from tools.image_loader import OPEN_NOTES_KEY, ImageLoader, open_notes

ALL_EXTENSIONS = (".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".webp", ".bmp", ".tif", ".tiff", ".gif")
RED, BLUE = (220, 30, 30), (30, 30, 220)


@pytest.fixture
def loader():
    return ImageLoader(Settings().allowed_extensions)


def srgb_profile() -> bytes:
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def two_colour(size=(40, 24), mode="RGB") -> Image.Image:
    """Mitad izquierda roja, mitad derecha azul (colores que sobreviven al JPG con holgura)."""
    img = Image.new("RGB", size, RED)
    img.paste(BLUE, (size[0] // 2, 0, size[0], size[1]))
    return img.convert(mode)


def write(path: Path, img: Image.Image, **kwargs) -> Path:
    fmt = {
        ".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG", ".png": "PNG",
        ".webp": "WEBP", ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF", ".gif": "GIF",
    }[path.suffix.lower()]
    img.save(path, format=fmt, **kwargs)
    return path


def close(a, b, tol=12):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


# ------------------------------------------------------------------ configuración
def test_every_requested_format_is_allowed_by_default():
    assert set(ALL_EXTENSIONS) <= Settings().allowed_extensions
    assert Settings().allowed_extensions == set(ALL_EXTENSIONS)


def test_saving_stays_limited_to_png_and_jpg(loader):
    from tools.image_loader import SAVE_FORMATS

    assert set(SAVE_FORMATS) == {".png", ".jpg", ".jpeg"}
    for name in ("a.gif", "a.webp", "a.bmp", "a.tif", "a.tiff", "a.jpe", "a.jfif"):
        with pytest.raises(UnsupportedFormatError):
            loader.format_for_path(Path(name))


# ------------------------------------------------------------------ cada formato
@pytest.mark.parametrize("ext", ALL_EXTENSIONS)
def test_each_format_opens_as_rgba_with_the_right_size_and_colours(loader, tmp_path, ext):
    img = two_colour()
    if ext == ".gif":
        img = img.quantize(16)  # GIF es de paleta; los colores planos se conservan exactos
    path = write(tmp_path / f"foto{ext}", img)
    result = loader.load(path)
    assert result.mode == "RGBA" and result.size == (40, 24)
    assert close(result.getpixel((5, 5)), RED + (255,)) and close(result.getpixel((35, 5)), BLUE + (255,))
    assert open_notes(result) == ()  # una imagen normal no genera avisos


@pytest.mark.parametrize("ext", ALL_EXTENSIONS)
def test_extension_check_is_case_insensitive(loader, ext):
    assert loader.is_supported(Path(f"A{ext.upper()}"))


# ------------------------------------------------------------------ flujo completo
@pytest.fixture
def app(tmp_path):
    design, files = build_controllers(Settings(output_dir=tmp_path / "out"))
    view = SimpleNamespace(statuses=[], snapshots=[])
    view.show_snapshot = view.snapshots.append
    view.show_status = lambda message, level: view.statuses.append((message, level))
    view.set_busy = lambda busy: None
    view.set_window_title = lambda title: None
    design.attach_view(view)
    files.attach_view(view)
    return SimpleNamespace(design=design, files=files, view=view, tmp=tmp_path)


def wait(design):
    end = time.time() + 5
    while time.time() < end:
        design.process_pending()
        if not design.is_busy:
            return
        time.sleep(0.005)
    raise AssertionError("timeout")


@pytest.mark.parametrize("ext", ALL_EXTENSIONS)
def test_full_flow_open_process_save_and_reopen(app, tmp_path, ext):
    img = two_colour()
    if ext == ".gif":
        img = img.quantize(16)
    source = write(tmp_path / f"origen{ext}", img)
    app.files.open_path(source)
    wait(app.design)
    snap = app.view.snapshots[-1]
    assert snap.size == (40, 24) and app.files.document.origin_path == source
    # Procesamiento: una herramienta real sobre la imagen abierta.
    before = snap.image.copy()
    app.design.sharpen()
    wait(app.design)
    after = app.view.snapshots[-1]
    assert after.size == (40, 24) and [op.name for op in after.operations] == ["sharpen"]
    assert after.image.tobytes() != before.tobytes()  # el enfoque sí actuó sobre la imagen abierta
    # Guardado: PNG y JPG funcionan para cualquier origen.
    for target_ext, expected in ((".png", "PNG"), (".jpg", "JPEG")):
        target = tmp_path / "salida" / f"copia{target_ext}"
        app.files._write(target, None)
        wait(app.design)
        with Image.open(target) as saved:
            assert saved.format == expected and saved.size == (40, 24)
        app.files.open_path(target)  # reapertura del resultado
        wait(app.design)
        assert app.view.snapshots[-1].size == (40, 24)
        app.files.open_path(source)
        wait(app.design)


@pytest.mark.parametrize("ext,expected", [(".jpe", "JPEG"), (".jfif", "JPEG"), (".jpg", "JPEG"), (".gif", "PNG"), (".tif", "PNG"), (".bmp", "PNG"), (".webp", "PNG")])
def test_suggested_save_format_follows_the_origin(app, tmp_path, ext, expected):
    img = two_colour()
    if ext == ".gif":
        img = img.quantize(16)
    app.files.open_path(write(tmp_path / f"o{ext}", img))
    wait(app.design)
    suggestion = app.files._service.suggest_save_target(app.files.document, app.view.snapshots[-1])
    assert suggestion.format == expected
    assert suggestion.filename.endswith(".jpg" if expected == "JPEG" else ".png")  # nunca la extensión de origen


# ------------------------------------------------------------------ 16 bits
def gradient16(size=(64, 48)) -> np.ndarray:
    return np.linspace(0, 65535, size[0] * size[1]).reshape(size[1], size[0]).astype("uint16")


@pytest.mark.parametrize("ext", [".png", ".tif"])
def test_16_bit_grayscale_is_normalised_instead_of_saturating(loader, tmp_path, ext):
    path = write(tmp_path / f"g16{ext}", Image.fromarray(gradient16()))
    with Image.open(path) as probe:
        assert probe.mode.startswith("I;16")  # el caso que antes se saturaba
    result = loader.load(path)
    gray = np.asarray(result.convert("L")).astype(int)
    assert result.mode == "RGBA" and result.getpixel((0, 0))[:3] == (0, 0, 0)
    assert result.getpixel((63, 47))[:3] == (255, 255, 255)
    # Una rampa de 0 a 65535 debe verse como rampa: la mitad de la imagen no puede ser blanca.
    assert (gray < 250).mean() > 0.95
    assert abs(gray[24, 32] - 128) <= 3 and gray.std() > 60
    assert result.getchannel("A").getextrema() == (255, 255)
    assert any("8 bits" in note for note in open_notes(result))


def test_16_bit_values_keep_their_relative_brightness(loader, tmp_path):
    data = np.zeros((4, 4), dtype="uint16")
    data[:, 2:] = 32896  # 128 * 257
    result = loader.load(write(tmp_path / "x.png", Image.fromarray(data)))
    assert result.getpixel((0, 0))[0] == 0 and result.getpixel((3, 0))[0] == 128


def test_flat_and_float_images_do_not_break(loader, tmp_path):
    flat = write(tmp_path / "flat.tif", Image.fromarray(np.full((8, 8), 40000, dtype="uint16")))
    assert loader.load(flat).getpixel((0, 0))[0] == round(40000 / 257)
    floats = write(tmp_path / "f.tif", Image.fromarray(np.linspace(0, 1, 64, dtype="float32").reshape(8, 8)))
    result = loader.load(floats)
    assert result.getpixel((0, 0))[0] == 0 and result.getpixel((7, 7))[0] == 255


def test_loading_does_not_modify_the_original_file(loader, tmp_path):
    path = write(tmp_path / "g16.png", Image.fromarray(gradient16()))
    before = path.read_bytes()
    loader.load(path)
    assert path.read_bytes() == before


def test_8_bit_images_are_untouched_by_the_16_bit_path(loader, tmp_path):
    gray = Image.fromarray(np.arange(0, 64, dtype="uint8").reshape(8, 8) * 4)
    result = loader.load(write(tmp_path / "g8.png", gray))
    assert result.getpixel((1, 0))[0] == 4 and open_notes(result) == ()


# ------------------------------------------------------------------ TIFF y resolución
def test_tiff_without_resolution_tags_has_unknown_dpi_not_one(loader, tmp_path):
    path = write(tmp_path / "sin_dpi.tif", two_colour())
    with Image.open(path) as probe:
        assert probe.info.get("dpi") == (1, 1)  # el valor por omisión de Pillow que NO es real
    result = loader.load(path)
    assert "dpi" not in result.info and "resolution" not in result.info


def test_tiff_with_declared_resolution_keeps_it(loader, tmp_path):
    result = loader.load(write(tmp_path / "con_dpi.tif", two_colour(), dpi=(300, 300)))
    assert result.info["dpi"] == pytest.approx((300, 300))


def test_tiff_with_only_one_axis_declared_is_unknown(loader, tmp_path):
    ifd = TiffImagePlugin.ImageFileDirectory_v2()
    ifd[282] = 300.0
    result = loader.load(write(tmp_path / "x.tif", two_colour(), tiffinfo=ifd))
    assert "dpi" not in result.info


def test_tiff_with_unit_none_has_no_physical_resolution(loader, tmp_path):
    ifd = TiffImagePlugin.ImageFileDirectory_v2()
    ifd[282], ifd[283], ifd[296] = 72.0, 72.0, 1
    result = loader.load(write(tmp_path / "x.tif", two_colour(), tiffinfo=ifd))
    assert "dpi" not in result.info


def test_unknown_dpi_reaches_the_snapshot_as_none(app, tmp_path):
    app.files.open_path(write(tmp_path / "x.tif", two_colour()))
    wait(app.design)
    assert app.view.snapshots[-1].dpi is None


def test_other_formats_keep_their_real_dpi(loader, tmp_path):
    for ext in (".jpg", ".bmp"):
        result = loader.load(write(tmp_path / f"d{ext}", two_colour(), dpi=(150, 150)))
        assert result.info["dpi"] == pytest.approx((150, 150), abs=0.1)


# ------------------------------------------------------------------ animaciones y páginas
def frames(n=3):
    return [Image.new("RGB", (30, 20), c).quantize(16) for c in ("red", "green", "blue")[:n]]


def test_animated_gif_opens_first_frame_and_warns(loader, tmp_path):
    first, *rest = frames()
    first.save(tmp_path / "anim.gif", save_all=True, append_images=rest, duration=80, loop=0)
    result = loader.load(tmp_path / "anim.gif")
    assert result.size == (30, 20) and result.getpixel((3, 3))[:3] == (255, 0, 0)
    (note,) = open_notes(result)
    assert "animación" in note and "3 fotogramas" in note and "primer fotograma" in note


def test_animated_webp_opens_first_frame_and_warns(loader, tmp_path):
    first, *rest = [Image.new("RGBA", (30, 20), c) for c in ("red", "green")]
    first.save(tmp_path / "anim.webp", save_all=True, append_images=rest, duration=80)
    result = loader.load(tmp_path / "anim.webp")
    assert close(result.getpixel((3, 3)), (255, 0, 0, 255))  # WebP con pérdida: tolerancia
    assert "animación" in open_notes(result)[0]


def test_single_frame_gif_and_webp_do_not_warn(loader, tmp_path):
    assert open_notes(loader.load(write(tmp_path / "s.gif", frames(1)[0]))) == ()
    assert open_notes(loader.load(write(tmp_path / "s.webp", two_colour()))) == ()


def test_multipage_tiff_opens_first_page_and_warns(loader, tmp_path):
    pages = [Image.new("RGB", (30, 20), c) for c in ("red", "green")]
    pages[0].save(tmp_path / "multi.tif", save_all=True, append_images=pages[1:])
    result = loader.load(tmp_path / "multi.tif")
    assert result.getpixel((3, 3))[:3] == (255, 0, 0)
    (note,) = open_notes(result)
    assert "2 páginas" in note and "primera" in note and "animación" not in note


# ------------------------------------------------------------------ transparencia
def half_transparent(mode="RGBA") -> Image.Image:
    img = Image.new("RGBA", (40, 24), BLUE + (255,))
    img.paste((0, 0, 0, 0), (0, 0, 20, 24))
    return img.convert(mode) if mode != "RGBA" else img


@pytest.mark.parametrize("ext", [".png", ".webp", ".tif"])
def test_alpha_is_preserved_in_formats_that_support_it(loader, tmp_path, ext):
    kwargs = {"lossless": True} if ext == ".webp" else {}
    result = loader.load(write(tmp_path / f"a{ext}", half_transparent(), **kwargs))
    assert result.getpixel((3, 3))[3] == 0 and result.getpixel((30, 3)) == BLUE + (255,)


def test_png_palette_with_transparency_keeps_its_alpha(loader, tmp_path):
    img = Image.new("P", (8, 8), 0)
    img.putpalette([255, 0, 0, 0, 255, 0] + [0] * 762)
    img.paste(1, (4, 0, 8, 8))
    result = loader.load(write(tmp_path / "p.png", img, transparency=0))
    assert result.getpixel((1, 1))[3] == 0 and result.getpixel((6, 1)) == (0, 255, 0, 255)


def test_png_colour_key_transparency_keeps_its_alpha(loader, tmp_path):
    img = Image.new("RGB", (8, 8), (10, 20, 30))
    img.paste((200, 100, 50), (4, 0, 8, 8))
    result = loader.load(write(tmp_path / "k.png", img, transparency=(10, 20, 30)))
    assert result.getpixel((1, 1))[3] == 0 and result.getpixel((6, 1))[3] == 255


def test_gif_transparency_is_preserved(loader, tmp_path):
    img = Image.new("P", (8, 8), 0)
    img.putpalette([255, 0, 0, 0, 255, 0] + [0] * 762)
    img.paste(1, (4, 0, 8, 8))
    result = loader.load(write(tmp_path / "t.gif", img, transparency=0))
    assert result.getpixel((1, 1))[3] == 0 and result.getpixel((6, 1)) == (0, 255, 0, 255)


def test_transparent_formats_still_ask_to_flatten_when_saved_as_jpg(app, tmp_path):
    img = Image.new("P", (8, 8), 0)
    img.putpalette([255, 0, 0, 0, 255, 0] + [0] * 762)
    img.paste(1, (4, 0, 8, 8))
    app.files.open_path(write(tmp_path / "t.gif", img, transparency=0))
    wait(app.design)
    snap = app.view.snapshots[-1]
    assert app.files._service.needs_flatten(snap, "JPEG") and not app.files._service.needs_flatten(snap, "PNG")


# ------------------------------------------------------------------ perfiles ICC
@pytest.mark.parametrize("ext,kwargs", [(".png", {}), (".jpg", {}), (".webp", {}), (".tif", {})])
def test_rgb_icc_profile_is_kept_on_open(loader, tmp_path, ext, kwargs):
    profile = srgb_profile()
    result = loader.load(write(tmp_path / f"p{ext}", two_colour(), icc_profile=profile, **kwargs))
    assert result.info.get("icc_profile")


def test_rgb_icc_profile_survives_open_process_and_save(app, tmp_path):
    profile = srgb_profile()
    app.files.open_path(write(tmp_path / "p.tif", two_colour(), icc_profile=profile))
    wait(app.design)
    target = tmp_path / "salida.png"
    app.files._write(target, None)
    wait(app.design)
    with Image.open(target) as saved:
        assert saved.info.get("icc_profile")


def test_grayscale_icc_profile_is_dropped_because_it_no_longer_describes_the_pixels(loader, tmp_path):
    gray_profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()  # no RGB
    path = write(tmp_path / "g.png", Image.new("L", (8, 8), 90), icc_profile=gray_profile)
    assert "icc_profile" not in loader.load(path).info


def test_cmyk_is_converted_with_a_warning_about_colour_management(loader, tmp_path):
    result = loader.load(write(tmp_path / "c.jpg", two_colour().convert("CMYK")))
    assert result.mode == "RGBA" and result.size == (40, 24)
    assert any("CMYK" in note for note in open_notes(result))


# ------------------------------------------------------------------ avisos hasta el usuario
def test_open_notes_become_a_visible_warning_and_do_not_stay_on_the_image(app, tmp_path):
    first, *rest = frames()
    first.save(tmp_path / "anim.gif", save_all=True, append_images=rest, duration=80, loop=0)
    app.files.open_path(tmp_path / "anim.gif")
    wait(app.design)
    warnings = [m for m, level in app.view.statuses if level is StatusLevel.WARNING]
    assert len(warnings) == 1 and "primer fotograma" in warnings[0] and warnings[0].startswith("⚠️")
    assert OPEN_NOTES_KEY not in app.view.snapshots[-1].image.info


def test_a_normal_image_gives_no_warning(app, tmp_path):
    app.files.open_path(write(tmp_path / "n.png", two_colour()))
    wait(app.design)
    assert [m for m, level in app.view.statuses if level is StatusLevel.WARNING] == []


def test_exif_orientation_is_still_applied_for_the_new_formats(loader, tmp_path):
    img = two_colour((40, 20))
    exif = Image.Exif()
    exif[0x0112] = 6  # girar 90°
    result = loader.load(write(tmp_path / "r.webp", img, exif=exif))
    assert result.size == (20, 40)
