"""tests/test_viewport_invalidation.py

Responsabilidad:
    - Pruebas (D1) del contrato de invalidación de ``ViewportRenderer``: cuando los píxeles de la
      imagen mostrada cambian EN SITIO (misma instancia de Pillow), ``invalidate`` hace que el
      siguiente ``render`` presente los píxeles nuevos, también a zoom reducido, donde se dibuja
      desde niveles reducidos.
    - Se comprueban los PÍXELES presentados (``RenderedView.image``) y los niveles derivados, no que
      se haya llamado a una función: contra un renderizador nuevo alimentado con una copia de la
      imagen y contra la cadena de reducciones esperada (``reduce`` encadenado, bit a bit).

No conoce:
    - Ventanas ni widgets; no requiere display (solo Pillow y NumPy). Las pruebas del panel (que
      necesitan Tk) están en ``tests/test_image_panel_invalidation.py``.

Notas:
    - ``test_without_invalidation_...`` CARACTERIZA el comportamiento que ya existía (la misma
      instancia no invalida nada): no es un defecto del renderizador, es el motivo del contrato.
"""
import numpy as np
import pytest
from PIL import Image

from gui.viewport import ViewportModel
from gui.viewport_renderer import ViewportRenderer

RED, BLUE, GREEN = (255, 0, 0, 255), (0, 0, 255, 255), (0, 255, 0, 255)


def noise(size, mode="RGBA", seed=1):
    rng = np.random.default_rng(seed)
    w, h = size
    channels = {"RGBA": 4, "RGB": 3, "L": 1}[mode]
    data = rng.integers(0, 256, (h, w, channels), dtype=np.uint8)
    return Image.fromarray(data if channels > 1 else data[..., 0], mode)


def arr(image):
    return np.asarray(image)


def make(image, zoom, viewport=(300, 200), checker=False):
    renderer = ViewportRenderer()
    renderer.set_checkerboard(checker)
    renderer.set_image(image)
    model = ViewportModel(image.size, viewport)
    model.set_zoom(zoom)
    return renderer, model


def reference_view(image, model, checker=False):
    """Lo que debe verse: un renderizador NUEVO con una copia de la imagen actual."""
    renderer = ViewportRenderer()
    renderer.set_checkerboard(checker)
    renderer.set_image(image.copy())
    return renderer.render(model)


def same_pixels(a, b):
    return (a.x, a.y) == (b.x, b.y) and a.image.size == b.image.size and np.array_equal(arr(a.image), arr(b.image))


def center_pixel(view, model, point=(500, 350)):
    vx, vy = model.image_to_viewport(*point)
    x = min(max(int(vx - view.x), 0), view.image.width - 1)
    y = min(max(int(vy - view.y), 0), view.image.height - 1)
    return view.image.getpixel((x, y))


def solid(size=(1000, 700), color=RED):
    return Image.new("RGBA", size, color)


EDIT_BOX = (400, 250, 600, 450)


# ------------------------------------------------------------------ 1 y 2. misma instancia, zoom 100 % y 40 %
@pytest.mark.parametrize("zoom, viewport", [(1.0, (500, 350)), (0.4, (300, 200))])
def test_without_invalidation_an_in_place_edit_keeps_showing_the_old_pixels(zoom, viewport):
    image = solid()
    renderer, model = make(image, zoom, viewport)
    before = renderer.render(model)
    image.paste(BLUE, EDIT_BOX)
    renderer.set_image(image)  # la misma instancia: no invalida nada
    assert renderer.render(model) is before and center_pixel(before, model) == RED


@pytest.mark.parametrize("zoom, viewport", [(1.0, (500, 350)), (0.4, (300, 200)), (0.1, (100, 70))])
@pytest.mark.parametrize("region", [EDIT_BOX, None])
def test_invalidate_makes_the_next_render_show_the_edited_pixels(zoom, viewport, region):
    image = solid()
    renderer, model = make(image, zoom, viewport)
    before = renderer.render(model)
    assert center_pixel(before, model) == RED
    image.paste(BLUE, EDIT_BOX)
    assert renderer.invalidate(region, image=image) is True
    after = renderer.render(model)
    assert after is not before
    assert center_pixel(after, model) == BLUE  # el pixel presentado es el nuevo, no el viejo
    assert same_pixels(after, reference_view(image, model))


@pytest.mark.parametrize("zoom, viewport", [(1.0, (500, 350)), (0.4, (300, 200))])
def test_the_edit_survives_panning_and_zooming_after_invalidation(zoom, viewport):
    image = solid()
    renderer, model = make(image, zoom, viewport)
    renderer.render(model)
    image.paste(BLUE, EDIT_BOX)
    renderer.invalidate(EDIT_BOX)
    model.pan_by(10.0, 6.0)
    assert same_pixels(renderer.render(model), reference_view(image, model))
    model.set_zoom(zoom * 1.25)
    assert same_pixels(renderer.render(model), reference_view(image, model))


# --------------------------------------------------------------------------- 3. niveles reducidos al día
@pytest.mark.parametrize("mode", ["RGBA", "RGB", "L"])
@pytest.mark.parametrize("size", [(1000, 700), (1001, 703), (997, 641), (64, 64)])
def test_reduced_levels_equal_the_chain_of_reductions_after_a_partial_update(mode, size):
    image = noise(size, mode)
    renderer = ViewportRenderer()
    renderer.set_image(image)
    model = ViewportModel(image.size, (300, 200))
    for zoom in (0.45, 0.2, 0.1):  # construye 1/2, 1/4 (desde 1/2) y 1/8 (desde 1/4): niveles encadenados
        model.set_zoom(max(zoom, model.min_zoom))
        renderer.render(model)
    built = renderer.level_factors
    assert len(built) >= 3
    w, h = size
    box = (w // 3, h // 4, min(w, w // 3 + 37), min(h, h // 4 + 29))
    image.paste(noise((box[2] - box[0], box[3] - box[1]), mode, seed=9), box[:2])
    assert renderer.invalidate(box)
    for factor in built:  # cada nivel, pedido a su zoom, debe estar al día
        model.set_zoom(max(0.9 / factor, model.min_zoom))
        renderer.render(model)
    expected = {1: image}
    for factor, parent in sorted(renderer._level_parent.items()):
        expected[factor] = expected[parent].reduce(factor // parent)
    for factor in built:
        assert np.array_equal(arr(renderer._levels[factor]), arr(expected[factor])), f"nivel 1/{factor} obsoleto"


# --------------------------------------------------- 4 y 5. región pequeña / bordes / redondeo de coordenadas
def test_a_small_region_does_not_change_the_pixels_of_unrelated_areas():
    image = noise((1200, 900))
    renderer, model = make(image, 0.25, (300, 225))  # la imagen entera: nivel 1/4
    before = renderer.render(model)
    snapshot = {f: arr(level).copy() for f, level in renderer._levels.items() if f > 1}
    box = (100, 100, 140, 130)
    image.paste(noise((40, 30), seed=4), box[:2])
    renderer.invalidate(box)
    after = renderer.render(model)
    assert same_pixels(after, reference_view(image, model))
    diff = (arr(before.image) != arr(after.image)).any(axis=2)
    assert diff.any()  # la edición se ve...
    ys, xs = np.nonzero(diff)
    # ...y solo cerca de la región (1/4 de escala + margen del filtro de remuestreo), no en el resto
    assert xs.min() >= 100 / 4 - 12 and xs.max() <= 140 / 4 + 12 and ys.min() >= 100 / 4 - 12 and ys.max() <= 130 / 4 + 12
    for factor, old in snapshot.items():
        new = arr(renderer._levels[factor])
        changed = (new != old).any(axis=2)
        cy, cx = np.nonzero(changed)
        assert changed.any() and cx.max() <= 140 // factor + 1 and cy.max() <= 130 // factor + 1


@pytest.mark.parametrize("size", [(1000, 700), (1001, 703), (999, 701)])
@pytest.mark.parametrize("zoom", [0.4, 0.2, 0.1])
def test_regions_touching_every_edge_and_corner_stay_consistent(size, zoom):
    w, h = size
    boxes = [(0, 0, 9, 9), (w - 9, 0, w, 9), (0, h - 9, 9, h), (w - 9, h - 9, w, h), (0, 300, 5, 320), (w - 3, 300, w, 320),
             (300, 0, 330, 2), (300, h - 1, 330, h), (w - 1, h - 1, w, h)]
    image = noise(size)
    renderer, model = make(image, zoom)
    renderer.render(model)
    for i, box in enumerate(boxes):
        image.paste(noise((box[2] - box[0], box[3] - box[1]), seed=20 + i), box[:2])
        assert renderer.invalidate(box)
        for position in ((0.0, 0.0), (-1e6, -1e6)):  # las esquinas opuestas del viewport
            model.pan_by(*position)
            assert same_pixels(renderer.render(model), reference_view(image, model)), (size, zoom, box, position)


def test_regions_are_clipped_and_fractional_coordinates_round_outwards():
    image = noise((500, 400))
    renderer, model = make(image, 0.25, (125, 100))
    renderer.render(model)
    image.paste(BLUE, (490, 390, 500, 400))
    assert renderer.invalidate((489.2, 389.9, 900, 900))  # sobresale de la imagen: se acota
    assert same_pixels(renderer.render(model), reference_view(image, model))
    image.paste(GREEN, (10, 10, 12, 12))
    assert renderer.invalidate((10.4, 10.4, 11.2, 11.2))  # decimales: se redondean HACIA FUERA (10..12 cubre el cambio)
    assert same_pixels(renderer.render(model), reference_view(image, model))


@pytest.mark.parametrize(
    "edited, region",
    [((10, 10, 11, 11), (10.6, 10.6, 11.0, 11.0)),  # el límite inferior se redondea hacia abajo (10.6 -> 10)
     ((11, 11, 12, 12), (10.0, 10.0, 11.4, 11.4)),  # el superior hacia arriba (11.4 -> 12)
     ((12, 12, 13, 13), (10.0, 10.0, 12.4, 12.4)),  # ...y cruzando un límite de bloque de 4 (12.4 -> 13 cubre el píxel 12)
     ((10, 10, 12, 12), (10.6, 10.6, 11.4, 11.4))],
)
def test_fractional_regions_cover_every_edited_pixel(edited, region):
    image = noise((500, 400))
    renderer, model = make(image, 0.25, (125, 100))
    renderer.render(model)
    image.paste(noise((edited[2] - edited[0], edited[3] - edited[1]), seed=11), edited[:2])
    assert renderer.invalidate(region)
    expected = image.reduce(4)
    renderer.render(model)
    assert np.array_equal(arr(renderer._levels[4]), arr(expected))


def test_the_content_revision_rises_on_every_effective_change_and_only_then():
    image = noise((400, 300))
    renderer, model = make(image, 0.25, (100, 75))
    renderer.render(model)
    r0 = renderer.content_revision
    assert renderer.invalidate((5, 5, 20, 20)) and renderer.content_revision == r0 + 1  # parcial
    assert renderer.invalidate() and renderer.content_revision == r0 + 2  # global
    assert not renderer.invalidate((0, 0, 0, 0)) and renderer.content_revision == r0 + 2  # sin efecto
    renderer.set_image(image)  # misma instancia
    assert renderer.content_revision == r0 + 2
    renderer.set_image(noise((400, 300), seed=2))  # otra instancia
    assert renderer.content_revision == r0 + 3


@pytest.mark.parametrize("fraction_side", [0.8, 0.95, 1.0])
def test_a_region_larger_than_half_the_image_is_invalidated_entirely(fraction_side):
    image = noise((800, 600))
    renderer, model = make(image, 0.25, (200, 150))
    renderer.render(model)
    w, h = image.size
    box = (0, 0, int(w * fraction_side), int(h * fraction_side))
    image.paste(noise((box[2], box[3]), seed=5), (0, 0))
    assert renderer.invalidate(box)
    assert renderer.level_factors == (1,)  # se descartaron los niveles: se rehacen al dibujar
    assert same_pixels(renderer.render(model), reference_view(image, model))


# ----------------------------------------------------------------------------------------- 6. global
def test_global_invalidation_drops_every_derived_level_and_rebuilds_from_the_new_pixels():
    image = noise((900, 600))
    renderer, model = make(image, 0.1, (90, 60))
    renderer.render(model)
    assert len(renderer.level_factors) > 1
    revision = renderer.content_revision
    image.paste(noise((900, 600), seed=7), (0, 0))  # cambia TODO
    assert renderer.invalidate() is True
    assert renderer.level_factors == (1,) and renderer.content_revision == revision + 1
    assert same_pixels(renderer.render(model), reference_view(image, model))


# ------------------------------------------------------------------------------ 7. varias antes del render
def test_several_invalidations_before_the_next_render_cost_one_update_per_level(monkeypatch):
    image = noise((2000, 1500))
    renderer, model = make(image, 0.25, (500, 375))
    renderer.render(model)
    patches, refreshes = [], []
    real_reduce, real_refresh = Image.Image.reduce, ViewportRenderer._refresh_level
    monkeypatch.setattr(Image.Image, "reduce", lambda self, *a, **k: (patches.append(self.size), real_reduce(self, *a, **k))[1])
    monkeypatch.setattr(
        ViewportRenderer, "_refresh_level", lambda self, f, lv: (refreshes.append(f), real_refresh(self, f, lv))[1]
    )
    boxes = [(100 + 40 * i, 200 + 25 * i, 140 + 40 * i, 230 + 25 * i) for i in range(8)]
    for i, box in enumerate(boxes):
        image.paste(noise((box[2] - box[0], box[3] - box[1]), seed=30 + i), box[:2])
        assert renderer.invalidate(box)
    assert patches == [] and refreshes == []  # invalidar no calcula nada: solo anota
    view = renderer.render(model)
    assert refreshes == [4]  # UNA actualización del nivel 1/4, no ocho
    assert max(w * h for w, h in patches) < 0.1 * 2000 * 1500  # y solo del parche que reúne las ocho regiones
    assert same_pixels(view, reference_view(image, model))
    assert renderer.render(model) is view  # y el resultado vuelve a cachearse


def test_invalidations_accumulate_for_levels_that_are_not_drawn_right_now():
    image = noise((1000, 700))
    renderer, model = make(image, 0.45, (300, 200))  # nivel 1/2
    renderer.render(model)
    model.set_zoom(0.2)
    renderer.render(model)  # nivel 1/4 (desde 1/2)
    model.set_zoom(0.45)
    renderer.render(model)
    box = (300, 300, 340, 330)
    image.paste(noise((40, 30), seed=2), box[:2])
    renderer.invalidate(box)
    renderer.render(model)  # solo se actualiza 1/2; 1/4 queda pendiente
    box2 = (700, 500, 730, 520)
    image.paste(noise((30, 20), seed=3), box2[:2])
    renderer.invalidate(box2)
    model.set_zoom(0.2)  # ahora se necesita 1/4: debe incluir AMBAS regiones
    view = renderer.render(model)
    chain = image.reduce(2).reduce(2)  # 1/4 se derivó de 1/2 (nivel más cercano ya construido), no de la imagen
    assert np.array_equal(arr(renderer._levels[4]), arr(chain))
    ref, ref_model = make(image.copy(), 0.45, (300, 200))
    ref.render(ref_model)  # misma cadena que el renderizador probado: primero 1/2, luego 1/4
    ref_model.set_zoom(0.2)
    assert same_pixels(view, ref.render(ref_model))


# ------------------------------------------------------------------------- 8. sin cambios efectivos
def test_invalidations_without_effect_do_nothing_and_keep_the_cached_result(monkeypatch):
    image = noise((800, 600))
    other = noise((800, 600), seed=2)
    renderer, model = make(image, 0.25, (200, 150))
    view = renderer.render(model)
    revision = renderer.content_revision
    reduce_calls = []
    real = Image.Image.reduce
    monkeypatch.setattr(Image.Image, "reduce", lambda self, *a, **k: (reduce_calls.append(1), real(self, *a, **k))[1])
    for region, target in (
        ((10, 10, 10, 50), None),  # sin ancho
        ((10, 10, 50, 10), None),  # sin alto
        ((-50, -50, 0, 0), None),  # fuera por arriba/izquierda
        ((800, 600, 900, 700), None),  # fuera por abajo/derecha
        ((0.2, 0.2, 0.2, 0.2), None),  # un punto
        ((10, 10, 50, 50), other),  # aviso de OTRA imagen
    ):
        assert renderer.invalidate(region, image=target) is False, region
    assert renderer.content_revision == revision
    assert renderer.render(model) is view and reduce_calls == []  # ni se invalidó la caché ni se recalculó nada


def test_invalidating_without_an_image_does_nothing():
    renderer = ViewportRenderer()
    assert renderer.invalidate() is False and renderer.invalidate((0, 0, 5, 5)) is False
    assert renderer.content_revision == 0


@pytest.mark.parametrize(
    "region", [(1, 2, 3), (1, 2, 3, 4, 5), "abcd", 7, (0, 0, float("nan"), 5), (0, 0, float("inf"), 5), (0, 0, True, 5),
              (0, 0, "9", 5), (30, 0, 10, 5), (0, 30, 5, 10)]
)
def test_a_malformed_region_is_an_error_not_a_silent_no_op(region):
    renderer, _ = make(noise((100, 100)), 0.5)
    with pytest.raises(ValueError):
        renderer.invalidate(region)
    with pytest.raises(ValueError):
        ViewportRenderer().invalidate(region)  # también sin imagen: un error de quien llama


# ---------------------------------------------------------------- 9. compatibilidad con la API existente
def test_set_image_with_the_same_instance_still_keeps_levels_and_cache():
    image = noise((800, 600))
    renderer, model = make(image, 0.25, (200, 150))
    view = renderer.render(model)
    levels, revision = renderer.level_factors, renderer.content_revision
    renderer.set_image(image)
    assert renderer.level_factors == levels and renderer.content_revision == revision and renderer.render(model) is view


def test_set_image_with_another_instance_still_resets_everything_including_pending_regions():
    image = noise((800, 600))
    renderer, model = make(image, 0.25, (200, 150))
    renderer.render(model)
    renderer.invalidate((10, 10, 40, 40))  # queda una región pendiente
    other = noise((800, 600), seed=2)
    renderer.set_image(other)
    assert renderer.level_factors == (1,) and renderer._dirty == {} and renderer._level_parent == {}
    assert same_pixels(renderer.render(model), reference_view(other, model))
    assert renderer.invalidate((0, 0, 5, 5), image=image) is False  # aviso tardío de la imagen anterior


@pytest.mark.parametrize("checker", [False, True])
def test_invalidation_composes_with_the_checkerboard_and_with_zooming(checker):
    image = Image.new("RGBA", (1000, 700), (0, 0, 0, 0))
    renderer, model = make(image, 0.4, (300, 200), checker=checker)
    renderer.render(model)
    image.paste((10, 200, 30, 255), (200, 200, 700, 500))
    assert renderer.invalidate((200, 200, 700, 500)) is True  # 35 % del área: actualización parcial
    assert same_pixels(renderer.render(model), reference_view(image, model, checker))
    renderer.set_checkerboard(not checker)
    assert same_pixels(renderer.render(model), reference_view(image, model, not checker))


def test_the_renderer_never_modifies_the_source_image_when_invalidating():
    image = noise((700, 500))
    renderer, model = make(image, 0.2, (140, 100))
    renderer.render(model)
    snapshot = arr(image).copy()
    renderer.invalidate((5, 5, 60, 60))
    renderer.invalidate()
    renderer.render(model)
    assert np.array_equal(arr(image), snapshot)


# -------------------------------------------------- memoria: la actualización parcial solo toca parches pequeños
def test_a_partial_update_only_handles_small_images(monkeypatch):
    image = noise((3000, 2000))
    renderer, model = make(image, 0.125, (375, 250))  # nivel 1/8
    renderer.render(model)
    touched = []
    for name in ("reduce", "crop", "convert", "copy", "resize"):
        real = getattr(Image.Image, name)
        monkeypatch.setattr(
            Image.Image, name, (lambda real: lambda self, *a, **k: (touched.append(self.size[0] * self.size[1]), real(self, *a, **k))[1])(real)
        )
    box = (900, 700, 964, 764)
    image.paste(noise((64, 64), seed=3), box[:2])
    touched.clear()
    renderer.invalidate(box)
    renderer.render(model)
    parent_pixels = (3000 * 2000)
    # solo se leen/recortan imágenes grandes para recortar el parche (crop sobre el padre), nunca se convierten ni copian enteras
    assert max((t for t in touched), default=0) <= parent_pixels
    assert touched, "el render debe haber trabajado"


def test_random_edits_always_match_a_fresh_renderer():
    rng = np.random.default_rng(2024)
    for case in range(40):
        w, h = int(rng.integers(40, 700)), int(rng.integers(40, 500))
        mode = ("RGBA", "RGB", "L")[case % 3]
        image = noise((w, h), mode, seed=case)
        zoom = float(rng.choice([0.45, 0.3, 0.2, 0.12, 0.07]))
        renderer, model = make(image, zoom, (int(rng.integers(40, 200)), int(rng.integers(30, 150))))
        renderer.render(model)
        for step in range(4):
            x0, y0 = int(rng.integers(0, w)), int(rng.integers(0, h))
            x1, y1 = int(rng.integers(x0 + 1, w + 1)), int(rng.integers(y0 + 1, h + 1))
            image.paste(noise((x1 - x0, y1 - y0), mode, seed=case * 10 + step), (x0, y0))
            renderer.invalidate((x0, y0, x1, y1))
            if step % 2:
                model.pan_by(float(rng.integers(-30, 30)), float(rng.integers(-30, 30)))
            assert same_pixels(renderer.render(model), reference_view(image, model)), (case, step, w, h, mode, zoom)
