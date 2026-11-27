"""tests/test_layers_model.py

Responsabilidad:
    - ``core/layers.py``: alta, baja, orden, duplicado, visibilidad, nombres, capa activa, límite,
      eventos, copia de la pila y ``render_key``. No necesita Tk.
"""
import pytest
from PIL import Image

from core.layers import (
    BASE_LAYER_NAME,
    MAX_NAME_LENGTH,
    Layer,
    LayerError,
    LayerEventKind,
    LayerStack,
)

SIZE = (20, 10)


def img(color=(255, 0, 0, 255), size=SIZE, mode="RGBA"):
    return Image.new(mode, size, color if mode == "RGBA" else color[:3])


def stack3():
    s = LayerStack.from_image(img())
    a = s.add_layer(img((0, 255, 0, 255)), "A")
    b = s.add_layer(img((0, 0, 255, 255)), "B")
    return s, a, b


def events(stack):
    seen = []
    stack.subscribe(seen.append)
    return seen


def test_from_image_creates_active_original():
    s = LayerStack.from_image(img())
    assert len(s) == 1
    only = s.layers[0]
    assert only.name == BASE_LAYER_NAME
    assert s.active_id == only.id == s.base_id
    assert s.canvas_size == SIZE


def test_order_is_bottom_first_and_top_first_reverses():
    s, a, b = stack3()
    assert [l.name for l in s.layers] == [BASE_LAYER_NAME, "A", "B"]
    assert [l.name for l in s.top_first()] == ["B", "A", BASE_LAYER_NAME]


def test_add_goes_above_active_and_becomes_active():
    s, a, b = stack3()
    s.set_active(a.id)
    c = s.add_layer(img(), "C")
    assert [l.name for l in s.layers] == [BASE_LAYER_NAME, "A", "C", "B"]
    assert s.active_id == c.id


def test_add_above_explicit_and_without_activating():
    s, a, b = stack3()
    c = s.add_layer(img(), "C", above=s.base_id, activate=False)
    assert s.index_of(c.id) == 1
    assert s.active_id == b.id


def test_new_empty_layer_is_transparent_canvas_size_rgba():
    s = LayerStack.from_image(img())
    layer = s.add_layer()
    assert layer.image.mode == "RGBA" and layer.image.size == SIZE
    assert layer.image.getextrema()[3] == (0, 0)


def test_default_names_count_up_and_skip_taken_numbers():
    s = LayerStack.from_image(img())
    assert s.add_layer().name == "Capa 1"
    assert s.add_layer().name == "Capa 2"
    s.remove(s.active_id)
    assert s.add_layer().name == "Capa 2"  # el 2 quedó libre; el 1 sigue ocupado


def test_non_rgba_image_is_converted_and_rgba_is_shared():
    s = LayerStack(SIZE)
    rgb = img(mode="RGB")
    layer = s.add_layer(rgb)
    assert layer.image.mode == "RGBA"
    rgba = img()
    assert s.add_layer(rgba).image is rgba  # no se copian píxeles


def test_wrong_size_or_type_rejected_without_changes():
    s = LayerStack.from_image(img())
    seen = events(s)
    with pytest.raises(LayerError):
        s.add_layer(img(size=(5, 5)))
    with pytest.raises(LayerError):
        s.add_layer("no es una imagen")  # type: ignore[arg-type]
    assert len(s) == 1 and seen == []


def test_invalid_canvas_and_max_layers():
    for bad in ((0, 5), (5, -1), (1.5, 2)):
        with pytest.raises(LayerError):
            LayerStack(bad)  # type: ignore[arg-type]
    with pytest.raises(LayerError):
        LayerStack(SIZE, max_layers=0)


def test_limit_of_layers():
    s = LayerStack(SIZE, max_layers=3)
    for _ in range(3):
        s.add_layer()
    assert s.is_full
    with pytest.raises(LayerError):
        s.add_layer()
    with pytest.raises(LayerError):
        s.duplicate()
    assert len(s) == 3


def test_remove_moves_active_to_lower_neighbour():
    s, a, b = stack3()
    s.remove(b.id)
    assert s.active_id == a.id
    s.set_active(s.base_id)
    s.remove(s.base_id)  # era la inferior: pasa a la nueva inferior
    assert s.active_id == a.id and s.base_id is None


def test_remove_inactive_keeps_active():
    s, a, b = stack3()
    s.remove(a.id)
    assert s.active_id == b.id and len(s) == 2


def test_cannot_remove_last_layer_or_unknown_id():
    s = LayerStack.from_image(img())
    with pytest.raises(LayerError):
        s.remove()
    with pytest.raises(LayerError):
        s.remove(999)
    assert len(s) == 1


def test_remove_state_is_coherent_in_every_event():
    s, a, b = stack3()
    snapshots = []
    s.subscribe(lambda e: snapshots.append((e.kind, s.active_id in s)))
    s.remove(b.id)
    assert snapshots == [(LayerEventKind.REMOVED, True), (LayerEventKind.ACTIVE, True)]


def test_move_up_down_and_edges():
    s, a, b = stack3()
    assert s.move(b.id, +1) is False  # ya está arriba
    assert s.move(a.id, +1) is True
    assert [l.name for l in s.layers] == [BASE_LAYER_NAME, "B", "A"]
    assert s.move(a.id, -5) is True  # se detiene en el borde
    assert s.index_of(a.id) == 0
    assert s.move(a.id, -1) is False
    assert s.move(a.id, 0) is False
    with pytest.raises(LayerError):
        s.move(a.id, 1.5)  # type: ignore[arg-type]


def test_duplicate_shares_image_goes_above_and_is_active():
    s, a, b = stack3()
    s.set_active(a.id)
    copy = s.duplicate()
    assert copy.image is a.image and copy.id != a.id
    assert copy.name == "A copia"
    assert s.index_of(copy.id) == s.index_of(a.id) + 1
    assert s.active_id == copy.id
    assert s.duplicate(a.id).name == "A copia 2"  # el nombre libre más cercano
    assert s.duplicate().name == "A copia 2 copia"  # la activa es la última copia


def test_duplicate_keeps_visibility_and_resets_version():
    s = LayerStack.from_image(img())
    s.replace_pixels(s.active_id, img((1, 2, 3, 255)))
    s.set_visible(s.active_id, False)
    copy = s.duplicate()
    assert copy.visible is False and copy.version == 0


def test_visibility_returns_whether_it_changed():
    s = LayerStack.from_image(img())
    lid = s.active_id
    assert s.set_visible(lid, True) is False
    assert s.set_visible(lid, False) is True
    assert s.get(lid).visible is False


def test_rename_cleans_validates_and_reports_change():
    s = LayerStack.from_image(img())
    lid = s.active_id
    assert s.rename(lid, "  Mi   capa ") is True
    assert s.get(lid).name == "Mi capa"
    assert s.rename(lid, "Mi capa") is False
    for bad in ("", "   ", "x" * (MAX_NAME_LENGTH + 1), 5):
        with pytest.raises(LayerError):
            s.rename(lid, bad)  # type: ignore[arg-type]
    assert s.get(lid).name == "Mi capa"
    assert s.rename(lid, "x" * MAX_NAME_LENGTH)


def test_long_duplicate_name_fits_limit():
    s = LayerStack.from_image(img(), name="n" * MAX_NAME_LENGTH)
    assert len(s.duplicate().name) <= MAX_NAME_LENGTH


def test_set_active_unknown_and_same():
    s = LayerStack.from_image(img())
    assert s.set_active(s.active_id) is False
    with pytest.raises(LayerError):
        s.set_active(42)


def test_replace_pixels_bumps_version_and_keeps_old_image_untouched():
    s = LayerStack.from_image(img())
    before = s.active
    old = before.image
    new = img((9, 9, 9, 255))
    s.replace_pixels(before.id, new)
    after = s.get(before.id)
    assert after is not before  # Layer es inmutable: hay una instancia nueva
    assert after.version == 1 and after.image is new
    assert before.version == 0 and before.image is old  # la foto anterior no cambia
    assert old.getpixel((0, 0)) == (255, 0, 0, 255)
    with pytest.raises(LayerError):
        s.replace_pixels(before.id, img(size=(1, 1)))
    assert s.get(before.id).version == 1


def test_ids_are_never_reused():
    s = LayerStack.from_image(img())
    first = s.add_layer()
    s.remove(first.id)
    assert s.add_layer().id > first.id


def test_events_kinds_and_order():
    s = LayerStack.from_image(img())
    seen = events(s)
    layer = s.add_layer(img(), "X")
    s.rename(layer.id, "Y")
    s.set_visible(layer.id, False)
    s.move(layer.id, -1)
    s.replace_pixels(layer.id, img())
    kinds = [e.kind for e in seen]
    assert kinds == [
        LayerEventKind.ADDED,
        LayerEventKind.ACTIVE,
        LayerEventKind.RENAMED,
        LayerEventKind.VISIBILITY,
        LayerEventKind.MOVED,
        LayerEventKind.PIXELS,
    ]
    assert all(e.layer_id == layer.id for e in seen)


def test_failing_listener_does_not_break_stack_or_other_listeners():
    s = LayerStack.from_image(img())
    seen = []

    def bad(_event):
        raise RuntimeError("falla")

    s.subscribe(bad)
    s.subscribe(seen.append)
    s.add_layer()
    assert len(s) == 2 and len(seen) == 2


def test_unsubscribe():
    s = LayerStack.from_image(img())
    seen = []
    off = s.subscribe(seen.append)
    off()
    off()  # idempotente
    s.add_layer()
    assert seen == []


def test_render_key_changes_only_when_composition_can_change():
    s, a, b = stack3()
    key = s.render_key()
    s.rename(a.id, "Otro")
    s.set_active(a.id)
    assert s.render_key() == key
    s.set_visible(a.id, False)
    assert s.render_key() != key
    key = s.render_key()
    s.move(b.id, -1)
    assert s.render_key() != key
    key = s.render_key()
    s.replace_pixels(b.id, img())
    assert s.render_key() != key


def test_copy_is_independent_but_shares_images():
    s, a, b = stack3()
    clone = s.copy()
    assert [l.id for l in clone.layers] == [l.id for l in s.layers]
    assert clone.active_id == s.active_id and clone.base_id == s.base_id
    assert clone.get(a.id).image is s.get(a.id).image
    clone.set_visible(a.id, False)
    clone.rename(a.id, "Z")
    clone.add_layer()
    assert s.get(a.id).visible is True and s.get(a.id).name == "A" and len(s) == 3
    seen = events(clone)
    s.add_layer()
    assert seen == []  # sin suscriptores heredados


def test_layer_defaults_reserved_fields():
    layer = Layer(id=1, name="x", image=img())
    assert (layer.opacity, layer.offset, layer.locked, layer.version) == (1.0, (0, 0), False, 0)
    assert layer.kind.value == "image"


def test_membership_len_iter():
    s, a, b = stack3()
    assert a.id in s and 999 not in s
    assert [l.id for l in s] == [l.id for l in s.layers]


# ---------------------------------------------------------------- inmutabilidad de Layer
def test_layer_is_frozen_and_stack_exposes_only_frozen_layers():
    import dataclasses

    s, a, b = stack3()
    for layer in (*s.layers, s.get(a.id), s.active, a):
        for field in ("visible", "name", "image", "version", "opacity", "offset", "locked", "kind", "id"):
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(layer, field, None)


def test_changes_create_new_instances_and_old_snapshots_keep_their_values():
    s, a, b = stack3()
    old = s.get(a.id)
    s.set_visible(a.id, False)
    s.rename(a.id, "Nuevo")
    s.set_opacity(a.id, 0.5)
    s.set_offset(a.id, (1, 2))
    now = s.get(a.id)
    assert now is not old
    assert (old.visible, old.name, old.opacity, old.offset) == (True, "A", 1.0, (0, 0))
    assert (now.visible, now.name, now.opacity, now.offset) == (False, "Nuevo", 0.5, (1, 2))
    assert now.image is old.image  # las propiedades no tocan los píxeles


def test_move_set_active_and_others_keep_the_same_layer_instances():
    s, a, b = stack3()
    before = {l.id: l for l in s.layers}
    s.move(a.id, +1)
    s.set_active(a.id)
    assert all(before[l.id] is l for l in s.layers)


def test_layer_validates_reserved_fields_on_construction():
    for bad in (-0.1, 1.1, float("nan"), float("inf"), True, "1"):
        with pytest.raises(LayerError):
            Layer(id=1, name="x", image=img(), opacity=bad)  # type: ignore[arg-type]
    for bad in ((0,), (0, 0, 0), (1.5, 0), [0, 0], (True, 0)):
        with pytest.raises(LayerError):
            Layer(id=1, name="x", image=img(), offset=bad)  # type: ignore[arg-type]


def test_set_opacity_and_offset_validate_report_change_and_emit_events():
    s = LayerStack.from_image(img())
    lid = s.active_id
    seen = events(s)
    assert s.set_opacity(lid, 1.0) is False and s.set_offset(lid, (0, 0)) is False
    assert s.set_opacity(lid, 0) is True and s.set_offset(lid, (3, -2)) is True
    assert [e.kind for e in seen] == [LayerEventKind.OPACITY, LayerEventKind.OFFSET]
    for bad in (-1, 2, float("nan"), True, None):
        with pytest.raises(LayerError):
            s.set_opacity(lid, bad)  # type: ignore[arg-type]
    for bad in ((1,), (1.5, 2), "ab", None):
        with pytest.raises(LayerError):
            s.set_offset(lid, bad)  # type: ignore[arg-type]
    assert s.get(lid).opacity == 0 and s.get(lid).offset == (3, -2)
    with pytest.raises(LayerError):
        s.set_opacity(999, 0.5)


def test_opacity_and_offset_change_the_render_key():
    s = LayerStack.from_image(img())
    key = s.render_key()
    s.set_opacity(s.active_id, 0.5)
    assert s.render_key() != key
    key = s.render_key()
    s.set_offset(s.active_id, (1, 1))
    assert s.render_key() != key


# ---------------------------------------------------------------- copia superficial
def test_copy_is_shallow_shares_layer_values_and_pixels():
    s, a, b = stack3()
    clone = s.copy()
    assert all(x is y for x, y in zip(clone.layers, s.layers))  # mismas instancias inmutables
    assert all(x.image is y.image for x, y in zip(clone.layers, s.layers))


def test_copy_does_not_copy_pixels(monkeypatch):
    s, a, b = stack3()
    calls = []
    original = Image.Image.copy
    monkeypatch.setattr(Image.Image, "copy", lambda self: calls.append(1) or original(self))
    s.copy()
    s.duplicate()
    assert calls == []


def test_changes_in_the_clone_do_not_affect_the_original_and_vice_versa():
    s, a, b = stack3()
    clone = s.copy()
    clone.set_visible(a.id, False)
    clone.set_opacity(b.id, 0.5)
    clone.replace_pixels(b.id, img((1, 1, 1, 255)))
    assert s.get(a.id).visible is True and s.get(b.id).opacity == 1.0 and s.get(b.id).version == 0
    s.rename(a.id, "Solo original")
    assert clone.get(a.id).name == "A"


# ---------------------------------------------------------------- propiedad de las imágenes
def test_default_takes_the_image_without_copying_pixels():
    s = LayerStack(SIZE)
    image = img()
    assert s.add_layer(image).image is image
    assert LayerStack.from_image(image).layers[0].image is image  # «Original» comparte la imagen del documento
    s.replace_pixels(s.layers[0].id, image2 := img((0, 1, 2, 255)))
    assert s.layers[0].image is image2


def test_copy_true_stores_an_independent_copy_in_every_entry_point():
    image = img()
    stack = LayerStack.from_image(image, copy=True)
    assert stack.layers[0].image is not image
    layer = stack.add_layer(image, copy=True)
    assert layer.image is not image and layer.image is not stack.layers[0].image
    replacement = img((5, 5, 5, 255))
    stack.replace_pixels(layer.id, replacement, copy=True)
    assert stack.get(layer.id).image is not replacement
    replacement.putpixel((0, 0), (255, 255, 255, 255))  # el que llama sigue modificando SU imagen
    assert stack.get(layer.id).image.getpixel((0, 0)) == (5, 5, 5, 255)


def test_default_shares_so_caller_modifications_leak_which_copy_true_prevents():
    image = img()
    shared = LayerStack.from_image(image)
    safe = LayerStack.from_image(image, copy=True)
    image.putpixel((0, 0), (1, 2, 3, 255))
    assert shared.layers[0].image.getpixel((0, 0)) == (1, 2, 3, 255)  # por eso el contrato prohíbe modificarla
    assert safe.layers[0].image.getpixel((0, 0)) == (255, 0, 0, 255)


def test_non_rgba_is_converted_once_and_never_shares_the_callers_image():
    rgb = img(mode="RGB")
    for flag in (False, True):
        layer = LayerStack(SIZE).add_layer(rgb, copy=flag)
        assert layer.image is not rgb and layer.image.mode == "RGBA"


def test_copy_true_makes_exactly_one_copy(monkeypatch):
    calls = []
    original = Image.Image.copy
    monkeypatch.setattr(Image.Image, "copy", lambda self: calls.append(1) or original(self))
    stack = LayerStack(SIZE)
    stack.add_layer(img(), copy=True)
    assert len(calls) == 1
    stack.add_layer(img(mode="RGB"), copy=True)  # conversión: ya es nueva, sin copia extra
    assert len(calls) == 1


def test_replace_pixels_rejects_the_same_object_unless_copy_true():
    s = LayerStack.from_image(img())
    lid = s.active_id
    same = s.get(lid).image
    with pytest.raises(LayerError):
        s.replace_pixels(lid, same)
    assert s.get(lid).version == 0
    s.replace_pixels(lid, same, copy=True)
    assert s.get(lid).version == 1 and s.get(lid).image is not same


def test_duplicates_keep_sharing_after_one_of_them_gets_new_pixels():
    s = LayerStack.from_image(img())
    first = s.active_id
    dup = s.duplicate()
    s.replace_pixels(dup.id, img((0, 9, 0, 255)))
    assert s.get(first).image is not s.get(dup.id).image
    assert s.get(first).image.getpixel((0, 0)) == (255, 0, 0, 255)


# ---------------------------------------------------------------- integridad (solo depuración)
def test_integrity_check_is_off_by_default_and_refuses_to_answer(monkeypatch):
    monkeypatch.delenv("LUMINE_DEBUG_LAYERS", raising=False)
    s = LayerStack.from_image(img())
    assert s.debug_integrity is False
    with pytest.raises(LayerError):
        s.check_integrity()


def test_no_hash_is_computed_on_the_normal_path(monkeypatch):
    import core.layers as layers_module
    from core.layer_compositor import compose
    from core.layer_thumbnails import LayerThumbnails

    monkeypatch.delenv("LUMINE_DEBUG_LAYERS", raising=False)

    def boom(_image):
        raise AssertionError("hash en la ruta normal")

    monkeypatch.setattr(layers_module, "_digest", boom)
    s = LayerStack.from_image(img())
    s.add_layer(img(), "X")
    dup = s.duplicate()
    s.replace_pixels(dup.id, img((1, 1, 1, 255)))
    s.set_opacity(dup.id, 0.5)
    s.copy()
    compose(s)
    LayerThumbnails().get(s.get(dup.id))


def test_integrity_detects_in_place_modification_including_shared_duplicates():
    s = LayerStack.from_image(img(), debug_integrity=True)
    assert s.debug_integrity is True
    first = s.active_id
    dup = s.duplicate()
    other = s.add_layer(img((0, 255, 0, 255)))
    assert s.check_integrity() == ()
    s.get(first).image.putpixel((0, 0), (9, 9, 9, 255))  # viola el contrato a propósito
    assert s.check_integrity() == (first, dup.id)  # las dos que comparten la imagen
    assert other.id not in s.check_integrity()


def test_integrity_follows_replace_remove_and_copy():
    s = LayerStack.from_image(img(), debug_integrity=True)
    layer = s.add_layer(img())
    s.replace_pixels(layer.id, img((3, 3, 3, 255)))
    assert s.check_integrity() == ()
    clone = s.copy()
    assert clone.debug_integrity is True and clone.check_integrity() == ()
    s.get(layer.id).image.putpixel((1, 1), (0, 0, 0, 0))
    assert s.check_integrity() == (layer.id,)
    assert clone.check_integrity() == (layer.id,)  # comparten la imagen
    s.remove(layer.id)
    assert s.check_integrity() == ()
    assert set(s._digests) == {l.id for l in s.layers}  # no se acumulan huellas de capas eliminadas


def test_integrity_enabled_by_environment_variable(monkeypatch):
    monkeypatch.setenv("LUMINE_DEBUG_LAYERS", "1")
    assert LayerStack(SIZE).debug_integrity is True
    assert LayerStack(SIZE, debug_integrity=False).debug_integrity is False
    monkeypatch.setenv("LUMINE_DEBUG_LAYERS", "0")
    assert LayerStack(SIZE).debug_integrity is False


# ---------------------------------------------------------------- signature()
def test_signature_ignores_the_active_layer_but_tracks_every_real_change():
    s, a, b = stack3()
    base = s.signature()
    s.set_active(a.id)
    assert s.signature() == base  # seleccionar no es modificar
    s.rename(a.id, "Otro")
    assert s.signature() != base
    s.rename(a.id, "A")
    assert s.signature() == base  # volver al valor inicial = sin cambios
    s.set_visible(a.id, False)
    assert s.signature() != base
    s.set_visible(a.id, True)
    s.move(a.id, +1)
    assert s.signature() != base
    s.move(a.id, -1)
    assert s.signature() == base
    extra = s.add_layer()
    assert s.signature() != base
    s.remove(extra.id)
    assert s.signature() == base
    s.set_opacity(a.id, 0.5)
    assert s.signature() != base
    s.set_opacity(a.id, 1.0)
    s.replace_pixels(a.id, img((1, 1, 1, 255)))
    assert s.signature() != base
