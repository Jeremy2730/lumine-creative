"""tests/test_layer_thumbnails.py

Responsabilidad:
    - ``core/layer_thumbnails``: tamaño con proporción, tablero tras la transparencia, caché por
      ``(id, version)``, ``retain`` y límite. No necesita Tk.
"""
import pytest
from PIL import Image

from core.layer_thumbnails import THUMB_SIZE, LayerThumbnails, fit_inside
from core.layers import LayerStack


def make(size=(400, 200), color=(255, 0, 0, 255)):
    return LayerStack.from_image(Image.new("RGBA", size, color))


def test_fit_inside_keeps_ratio_and_never_enlarges():
    assert fit_inside((400, 200), (40, 40)) == (40, 20)
    assert fit_inside((200, 400), (40, 40)) == (20, 40)
    assert fit_inside((10, 10), (40, 40)) == (10, 10)
    assert fit_inside((1000, 1), (40, 40)) == (40, 1)
    assert fit_inside((0, 5), (40, 40)) == (1, 1)


def test_thumbnail_is_rgb_fitted_and_opaque_layer_shows_its_color():
    s = make()
    thumb = LayerThumbnails().get(s.active)
    assert thumb.mode == "RGB" and thumb.size == (THUMB_SIZE, THUMB_SIZE // 2)
    assert thumb.getpixel((5, 5)) == (255, 0, 0)


def test_transparent_layer_shows_checkerboard_with_two_tones():
    s = make()
    layer = s.add_layer()
    thumb = LayerThumbnails().get(layer)
    colors = {thumb.getpixel((x, y)) for x in range(thumb.width) for y in range(thumb.height)}
    assert len(colors) == 2 and all(c[0] == c[1] == c[2] for c in colors)


def test_cache_hit_returns_same_object_without_regenerating():
    s = make()
    cache = LayerThumbnails()
    first = cache.get(s.active)
    s.rename(s.active_id, "Otro")
    s.set_visible(s.active_id, False)
    s.set_active(s.active_id)
    assert cache.get(s.active) is first
    assert cache.generated == 1


def test_changed_pixels_regenerate_and_drop_the_stale_entry():
    s = make()
    cache = LayerThumbnails()
    first = cache.get(s.active)
    s.replace_pixels(s.active_id, Image.new("RGBA", (400, 200), (0, 255, 0, 255)))
    second = cache.get(s.active)
    assert second is not first and second.getpixel((5, 5)) == (0, 255, 0)
    assert cache.generated == 2 and len(cache) == 1


def test_duplicate_has_its_own_thumbnail():
    s = make()
    cache = LayerThumbnails()
    cache.get(s.active)
    copy = s.duplicate()
    cache.get(copy)
    assert cache.generated == 2 and len(cache) == 2


def test_retain_drops_removed_layers():
    s = make()
    other = s.add_layer()
    cache = LayerThumbnails()
    cache.get(s.layers[0])
    cache.get(other)
    cache.retain([s.layers[0].id])
    assert len(cache) == 1
    cache.clear()
    assert len(cache) == 0


def test_max_entries_discards_oldest():
    s = LayerStack((20, 20), max_layers=8)
    layers = [s.add_layer() for _ in range(5)]
    cache = LayerThumbnails(max_entries=3)
    for layer in layers:
        cache.get(layer)
    assert len(cache) == 3
    cache.get(layers[0])  # fue descartada: se regenera
    assert cache.generated == 6


def test_does_not_modify_the_layer_image():
    s = make()
    before = s.active.image.tobytes()
    LayerThumbnails().get(s.active)
    assert s.active.image.tobytes() == before


def test_invalid_arguments():
    for bad in (2, True, "40"):
        with pytest.raises(ValueError):
            LayerThumbnails(bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        LayerThumbnails(max_entries=0)
