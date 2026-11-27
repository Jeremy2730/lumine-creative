"""tests/test_layer_compositor.py

Responsabilidad:
    - ``core/layer_compositor.compose``: orden, visibilidad, transparencia, atajo sin copia,
      opacidad, desplazamiento y que no se modifica nada. No necesita Tk.
"""
from PIL import Image

from core.layer_compositor import compose
from core.layers import LayerStack

SIZE = (8, 6)
RED = (255, 0, 0, 255)
GREEN = (0, 255, 0, 255)
BLUE = (0, 0, 255, 255)
CLEAR = (0, 0, 0, 0)


def solid(color, size=SIZE):
    return Image.new("RGBA", size, color)


def half_transparent():
    """Mitad izquierda opaca azul, mitad derecha transparente."""
    image = Image.new("RGBA", SIZE, CLEAR)
    image.paste(Image.new("RGBA", (SIZE[0] // 2, SIZE[1]), BLUE), (0, 0))
    return image


def test_no_visible_layers_gives_transparent_canvas():
    s = LayerStack.from_image(solid(RED))
    s.set_visible(s.active_id, False)
    out = compose(s)
    assert out.size == SIZE and out.mode == "RGBA"
    assert out.getextrema()[3] == (0, 0)


def test_single_visible_layer_is_returned_without_copy():
    s = LayerStack.from_image(solid(RED))
    assert compose(s) is s.layers[0].image


def test_upper_opaque_layer_covers_lower():
    s = LayerStack.from_image(solid(RED))
    s.add_layer(solid(GREEN))
    assert compose(s).getpixel((0, 0)) == GREEN


def test_hidden_upper_layer_shows_lower():
    s = LayerStack.from_image(solid(RED))
    top = s.add_layer(solid(GREEN))
    s.set_visible(top.id, False)
    assert compose(s).getpixel((0, 0)) == RED


def test_transparency_lets_lower_layer_through_and_is_preserved_when_alone():
    s = LayerStack.from_image(solid(RED))
    s.add_layer(half_transparent())
    out = compose(s)
    assert out.getpixel((0, 0)) == BLUE
    assert out.getpixel((SIZE[0] - 1, 0)) == RED
    alone = LayerStack.from_image(half_transparent())
    assert compose(alone).getpixel((SIZE[0] - 1, 0))[3] == 0  # sin fondo añadido


def test_order_follows_the_stack_and_moving_changes_result():
    s = LayerStack.from_image(solid(RED))
    green = s.add_layer(solid(GREEN))
    s.add_layer(solid(BLUE))
    assert compose(s).getpixel((1, 1)) == BLUE
    s.move(green.id, +1)
    assert compose(s).getpixel((1, 1)) == GREEN


def test_original_hidden_and_result_layer_like_remove_background():
    original = solid(RED)
    s = LayerStack.from_image(original)
    s.add_layer(half_transparent(), "Sin fondo", above=s.base_id)
    s.set_visible(s.base_id, False)
    out = compose(s)
    assert out.getpixel((0, 0)) == BLUE
    assert out.getpixel((SIZE[0] - 1, 0))[3] == 0  # el original no se ve a través


def test_opacity_scales_alpha_without_touching_the_layer():
    s = LayerStack.from_image(solid(RED))
    top = s.add_layer(solid(GREEN))
    s.set_opacity(top.id, 0.5)
    out = compose(s)
    r, g, b, a = out.getpixel((0, 0))
    assert a == 255 and 120 <= r <= 135 and 120 <= g <= 135 and b == 0
    assert s.get(top.id).image.getpixel((0, 0)) == GREEN


def test_zero_opacity_contributes_nothing():
    s = LayerStack.from_image(solid(RED))
    top = s.add_layer(solid(GREEN))
    s.set_opacity(top.id, 0)
    assert compose(s) is s.layers[0].image


def test_offset_moves_and_clips():
    s = LayerStack.from_image(solid(RED))
    top = s.add_layer(solid(GREEN))
    s.set_offset(top.id, (SIZE[0] - 2, 0))
    out = compose(s)
    assert out.size == SIZE
    assert out.getpixel((SIZE[0] - 1, 0)) == GREEN
    assert out.getpixel((SIZE[0] - 3, 0)) == RED
    s.set_offset(top.id, (-SIZE[0] + 1, 0))
    assert compose(s).getpixel((0, 0)) == GREEN
    assert compose(s).getpixel((1, 0)) == RED


def test_compose_does_not_modify_layers_or_stack():
    s = LayerStack.from_image(solid(RED))
    s.add_layer(half_transparent())
    before = [(l.image.tobytes(), l.version, l.visible) for l in s.layers]
    key = s.render_key()
    compose(s)
    assert [(l.image.tobytes(), l.version, l.visible) for l in s.layers] == before
    assert s.render_key() == key


def test_matches_manual_alpha_composite():
    s = LayerStack.from_image(solid(RED))
    s.add_layer(half_transparent())
    s.add_layer(solid((0, 255, 0, 100)))
    manual = Image.alpha_composite(
        Image.alpha_composite(s.layers[0].image, s.layers[1].image), s.layers[2].image
    )
    assert compose(s).tobytes() == manual.tobytes()
