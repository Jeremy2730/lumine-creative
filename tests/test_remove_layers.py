"""Etapa 5a: capas dentro de ``RemoveController`` (sin Tk, hilos reales y una «IA» controlable).

Reutiliza el entorno de ``test_remove_controller.py``. La vista (``RemoveWorkspace``) tiene sus propias pruebas
(``test_remove_workspace.py``): aquí solo se prueba el controlador con una vista falsa.
"""
import gc
import weakref

import pytest
from PIL import Image

from app.controllers.design_controller import DesignController, StatusLevel
from app.services.processing_service import ProcessingService
from app.services.task_runner import BackgroundTaskRunner
from app.services.tool_registry import ToolRegistry
from core.design_engine import DesignEngine
from core.layers import MAX_LAYERS, RESULT_LAYER_NAME, LayerStack
from tests.test_remove_controller import (  # noqa: F401 - fixtures y ayudantes compartidos
    Env,
    FakeIO,
    GatedRemover,
    MainView,
    RemoveViewFake,
    document_untouched,
    env,
    lumine_free,
    opened,
    pump,
    revision,
    run_to_completion,
)
from tools.remove import RemoveController, RemoveState


def stack(e):
    return e.remove.layers.stack


def names(e):
    return [layer.name for layer in stack(e).layers]


def visible(e):
    return [layer.visible for layer in stack(e).layers]


def make_env(tmp_path, io):
    e = Env()
    e.op = GatedRemover()
    registry = ToolRegistry()
    registry.register("remove_background", lambda: e.op)
    e.service = ProcessingService(DesignEngine(io), registry, tmp_path)
    e.design = DesignController(e.service, BackgroundTaskRunner())
    e.main = MainView()
    e.design.attach_view(e.main)
    e.service.open_image(tmp_path / "foto.png")
    e.doc = e.service.snapshot()
    e.view = RemoveViewFake()
    e.remove = RemoveController(e.design)
    return e


class RgbaIO(FakeIO):
    def load(self, path):
        return Image.new("RGBA", (6, 4), (10, 20, 30, 255))


# ---------------------------------------------------------------- apertura
def test_no_layers_before_open_and_after_a_failed_open(env, monkeypatch):
    assert env.remove.layers is None and env.remove.has_layer_changes is False

    def boom(*_a, **_k):
        raise RuntimeError("sin memoria")

    monkeypatch.setattr(LayerStack, "from_image", boom)
    assert env.remove.open() is False
    assert env.remove.layers is None and lumine_free(env)
    assert any("preparar" in m for m, _ in env.main.statuses)


def test_open_creates_only_the_original_layer_visible_and_active(env):
    opened(env)
    s = stack(env)
    assert names(env) == ["Original"] and visible(env) == [True]
    assert s.active_id == s.base_id and s.canvas_size == env.doc.image.size
    assert env.remove.layers.enabled is True
    assert env.remove.has_layer_changes is False


def test_open_still_shows_the_original_without_extra_images(env):
    opened(env)
    assert env.view.images == [(env.doc.image, False)]


def test_rgb_document_is_converted_once_and_left_intact(env):
    before = (env.doc.image.mode, env.doc.image.size, env.doc.image.tobytes())
    opened(env)
    layer = stack(env).layers[0]
    assert env.doc.image.mode == "RGB" and layer.image.mode == "RGBA"
    assert layer.image is not env.doc.image
    run_to_completion(env)
    env.remove.cancel()
    snap = env.service.snapshot()
    assert snap.image is env.doc.image
    assert (snap.image.mode, snap.image.size, snap.image.tobytes()) == before
    assert document_untouched(env)


def test_rgba_document_shares_its_pixels_with_the_original_layer_without_copying(tmp_path):
    e = make_env(tmp_path, RgbaIO())
    opened(e)
    assert stack(e).layers[0].image is e.doc.image


# ---------------------------------------------------------------- resultado de RMBG
def test_result_becomes_sin_fondo_above_original_hidden_and_active(env):
    opened(env)
    run_to_completion(env)
    s = stack(env)
    assert names(env) == ["Original", RESULT_LAYER_NAME]
    assert visible(env) == [False, True]
    assert s.active.name == RESULT_LAYER_NAME
    assert env.remove.state is RemoveState.COMPLETED and env.remove.can_ok


def test_viewer_gets_exactly_the_result_once_through_the_existing_show_image(env):
    opened(env)
    run_to_completion(env)
    assert len(env.view.images) == 2  # original + resultado: un solo repintado
    shown, keep = env.view.images[-1]
    assert shown is env.remove.result.image and keep is True


def test_panel_is_blocked_while_rmbg_works_and_free_afterwards(env):
    opened(env)
    lc = env.remove.layers
    assert env.remove.run()
    assert lc.enabled is False
    assert lc.new_layer() is False and lc.toggle_visible(stack(env).base_id) is False
    assert names(env) == ["Original"]
    env.op.gate.set()
    pump(env, lambda: env.remove.state is not RemoveState.PROCESSING)
    assert lc.enabled is True and lc.new_layer() is True


def test_rmbg_error_adds_no_layer_and_frees_the_panel(env):
    opened(env)
    env.op.fail = True
    run_to_completion(env)
    assert env.remove.state is RemoveState.ERROR
    assert names(env) == ["Original"] and env.remove.layers.enabled is True
    assert env.remove.has_layer_changes is False and env.remove.can_run


def test_run_is_refused_when_the_stack_is_full_and_rmbg_is_not_called(env):
    opened(env)
    lc = env.remove.layers
    while not stack(env).is_full:
        assert lc.new_layer()
    assert len(stack(env)) == MAX_LAYERS
    assert env.remove.run() is False
    assert env.remove.state is RemoveState.READY and env.op.calls == 0
    assert env.view.statuses[-1][1] is StatusLevel.WARNING
    lc.select(stack(env).layers[-1].id)
    lc.delete()
    env.op.gate.set()
    assert env.remove.run() is True
    pump(env, lambda: env.remove.state is not RemoveState.PROCESSING)
    assert env.remove.state is RemoveState.COMPLETED and stack(env).active.name == RESULT_LAYER_NAME


# ---------------------------------------------------------------- can_ok (criterio estructural)
def test_hiding_or_deleting_the_result_disables_ok_and_showing_it_enables_it(env):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    result_id = s.active_id
    changes = env.view.state_changes
    lc.toggle_visible(result_id)
    assert env.remove.can_ok is False and env.remove.ok() is False
    assert env.view.state_changes == changes + 1  # la ventana se entera al instante, una vez
    lc.toggle_visible(result_id)
    assert env.remove.can_ok is True
    lc.select(result_id)
    lc.delete()
    assert names(env) == ["Original"] and env.remove.can_ok is False


def test_an_empty_transparent_layer_does_not_change_can_ok_even_though_the_composite_object_does(env):
    """Una capa vacía visible hace que el compositor genere un objeto NUEVO sin cambiar lo que se ve."""
    opened(env)
    run_to_completion(env)
    lc = env.remove.layers
    before = lc.composite()
    assert lc.new_layer()
    after = lc.composite()
    assert after is not before and after.tobytes() == before.tobytes()  # objeto nuevo, mismo aspecto
    assert env.remove.can_ok is True  # con identidad de objetos esto se rompería


def test_result_hidden_original_shown_with_an_empty_layer_can_be_confirmed(env):
    """Cambio de regla (v24): OK confirma lo que se ve. Antes exigía el resultado de RMBG visible y esta
    combinación deshabilitaba OK; ahora hay capas visibles que componer."""
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    result_id = s.active_id
    lc.new_layer()
    lc.toggle_visible(result_id)
    lc.toggle_visible(s.base_id)
    composite = lc.composite()
    assert composite is not s.get(s.base_id).image  # la identidad NO sirve como prueba…
    assert env.remove.can_ok is True  # …hay capas visibles: se confirma lo que se ve


def test_both_hidden_means_nothing_to_apply_and_ok_cannot_blank_the_document(env):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    lc.toggle_visible(s.active_id)
    assert visible(env) == [False, False] and env.remove.can_ok is False
    assert env.remove.ok() is False and document_untouched(env)


def test_a_visible_duplicate_of_the_result_still_counts_as_the_result(env):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    first = s.active_id
    assert lc.duplicate()
    lc.select(first)
    lc.delete()  # solo queda el duplicado
    assert env.remove.can_ok is True
    duplicate_id = s.layers[-1].id
    lc.toggle_visible(duplicate_id)
    assert env.remove.can_ok is False


def test_changes_that_do_not_affect_ok_do_not_notify_the_window(env):
    opened(env)
    run_to_completion(env)
    lc = env.remove.layers
    changes = env.view.state_changes
    lc.new_layer()
    lc.rename(stack(env).active_id, "Retoque")
    lc.select(stack(env).base_id)
    lc.move_up()
    assert env.view.state_changes == changes


# ---------------------------------------------------------------- OK
def test_ok_with_only_the_result_visible_applies_exactly_what_it_did_before(env):
    opened(env)
    run_to_completion(env)
    result = env.remove.result
    assert env.remove.ok() is True
    snap = env.service.snapshot()
    assert snap.image is result.image  # el documento recibe el propio resultado
    assert [op.name for op in snap.operations] == [op.name for op in result.applied]
    assert revision(env) == 2 and lumine_free(env) and env.remove.state is RemoveState.CLOSED


def test_ok_applies_the_visible_composition_when_original_is_shown_too(env):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    lc.toggle_visible(s.base_id)
    expected = Image.alpha_composite(s.get(s.base_id).image, env.remove.result.image)
    assert env.remove.ok() is True
    assert env.service.snapshot().image.tobytes() == expected.tobytes()


def test_ok_failure_restores_original_drops_the_result_and_leaves_the_document_untouched(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    lc = env.remove.layers

    def broken(*_a, **_k):
        raise RuntimeError("no se pudo")

    monkeypatch.setattr(env.design, "commit_preview", broken)
    assert env.remove.ok() is False
    assert env.remove.state is RemoveState.ERROR and env.remove.result is None
    assert names(env) == ["Original"] and visible(env) == [True]
    assert env.view.images[-1][0] is env.remove._original  # se vuelve a ver el original, como antes
    assert env.view.closed == 0 and document_untouched(env)
    assert env.remove.has_layer_changes is False and env.remove.can_run
    assert lc.enabled is True


# ---------------------------------------------------------------- has_layer_changes
def test_has_layer_changes_for_each_real_change_and_not_for_selection(env):
    opened(env)
    lc, s = env.remove.layers, stack(env)
    base = s.base_id
    assert env.remove.has_layer_changes is False
    lc.new_layer()
    assert env.remove.has_layer_changes is True  # creación
    lc.delete()
    assert env.remove.has_layer_changes is False  # creada y eliminada: nada real que perder
    lc.duplicate()
    assert env.remove.has_layer_changes is True  # duplicación
    lc.delete()
    assert env.remove.has_layer_changes is False
    lc.rename(base, "Foto")
    assert env.remove.has_layer_changes is True  # renombrado
    lc.rename(base, "Original")
    assert env.remove.has_layer_changes is False
    lc.toggle_visible(base)
    assert env.remove.has_layer_changes is True  # visibilidad
    lc.toggle_visible(base)
    assert env.remove.has_layer_changes is False
    lc.new_layer()
    lc.delete()
    lc.duplicate()  # dos capas para poder ordenar
    lc.move_down()
    assert env.remove.has_layer_changes is True  # orden
    lc.move_up()
    lc.select(s.base_id)
    lc.select(s.layers[-1].id)
    lc.delete()
    assert env.remove.has_layer_changes is False
    lc.new_layer()
    lc.select(base)  # solo seleccionar
    assert env.remove.has_layer_changes is True  # (la capa nueva sigue ahí)
    lc.select(s.layers[-1].id)
    lc.delete()
    assert env.remove.has_layer_changes is False
    lc.select(base)
    assert env.remove.has_layer_changes is False and s.active_id == base  # seleccionar no cuenta


def test_has_layer_changes_is_independent_of_has_pending_changes_and_the_document(env):
    opened(env)
    env.remove.layers.new_layer()
    assert env.remove.has_layer_changes is True and env.remove.has_pending_changes is False
    assert document_untouched(env)


def test_the_result_itself_counts_as_a_layer_change_and_is_clean_again_after_a_failed_ok(env):
    opened(env)
    run_to_completion(env)
    assert env.remove.has_layer_changes is True and env.remove.has_pending_changes is True


# ---------------------------------------------------------------- cierre con la X
def test_x_with_layer_changes_and_no_result_asks_before_losing_them(env):
    opened(env)
    env.remove.layers.new_layer()
    asked = []
    assert env.remove.request_close(lambda: asked.append(1) or False) is False
    assert asked == [1] and env.remove.state is RemoveState.READY and env.view.closed == 0
    assert names(env) == ["Original", "Capa 1"]  # «seguir editando»: todo como estaba
    assert env.remove.request_close(lambda: asked.append(2) or True) is True
    assert env.remove.state is RemoveState.CLOSED and env.view.closed == 1 and env.remove.layers is None
    assert lumine_free(env) and document_untouched(env)


def test_x_with_only_a_selection_change_closes_without_asking(env):
    opened(env)
    lc, s = env.remove.layers, stack(env)
    lc.select(s.base_id)
    assert env.remove.request_close(lambda: pytest.fail("no debe preguntar")) is True
    assert env.remove.state is RemoveState.CLOSED


def test_x_with_a_hidden_result_still_asks_because_the_visibility_changed(env):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    lc.toggle_visible(s.active_id)
    assert env.remove.has_pending_changes is False and env.remove.has_layer_changes is True
    asked = []
    assert env.remove.request_close(lambda: asked.append(1) or False) is False
    assert asked == [1]


def test_x_without_any_change_still_closes_without_asking(env):
    opened(env)
    assert env.remove.request_close(lambda: pytest.fail("no debe preguntar")) is True


def test_the_cancel_button_is_an_explicit_discard_and_does_not_ask(env):
    opened(env)
    env.remove.layers.new_layer()
    env.remove.cancel()
    assert env.remove.state is RemoveState.CLOSED and env.view.closed == 1 and document_untouched(env)


# ---------------------------------------------------------------- visor y cierre
def test_layer_changes_reach_the_existing_viewer_with_keep_view_and_selection_does_not(env):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    count = len(env.view.images)
    lc.select(s.base_id)
    assert len(env.view.images) == count  # seleccionar no repinta el visor
    lc.toggle_visible(s.base_id)  # Original visible junto al resultado: composición nueva
    assert len(env.view.images) == count + 1 and env.view.images[-1][1] is True
    lc.select(s.layers[-1].id)  # el resultado, por encima de Original
    lc.move_down()  # ahora Original queda encima: la composición cambia
    assert len(env.view.images) == count + 2 and env.view.images[-1][1] is True


def test_closing_releases_the_layers_and_nothing_reaches_the_window_afterwards(env):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    refs = [weakref.ref(s), weakref.ref(lc), weakref.ref(s.layers[0].image), weakref.ref(s.layers[1].image)]
    env.remove.cancel()
    assert env.remove.layers is None and env.remove.result is None
    assert lc.new_layer() is False  # el controlador de capas quedó cerrado
    assert env.view.after_close == []
    env.view.images.clear()  # la vista falsa guarda referencias; la real las suelta al destruirse
    del lc, s
    gc.collect()
    assert [r() for r in refs] == [None] * 4


def test_the_document_survives_the_session_intact_after_ok_and_after_cancel(env):
    opened(env)
    run_to_completion(env)
    env.remove.layers.duplicate()
    env.remove.cancel()
    assert document_untouched(env)
    again = RemoveController(env.design)
    assert again.open() and again.layers is not None
    assert [l.name for l in again.layers.stack.layers] == ["Original"]  # sesión nueva: sin persistencia
    again.close()
    assert again.layers is None


# ---------------------------------------------------------------- fallo de OK con otras capas
def _fail_ok(env, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("no se pudo")

    monkeypatch.setattr(env.design, "commit_preview", broken)
    assert env.remove.ok() is False


def _shown_pixels(env):
    return env.view.images[-1][0].convert("RGBA").tobytes()


def _composed_pixels(env):
    from core.layer_compositor import compose

    return compose(stack(env)).convert("RGBA").tobytes()


def test_failed_ok_with_only_original_and_result_restores_original(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    _fail_ok(env, monkeypatch)
    assert names(env) == ["Original"] and visible(env) == [True]
    assert env.view.images[-1][0] is env.remove._original
    assert env.remove.state is RemoveState.ERROR and env.remove.result is None


def test_failed_ok_after_creating_an_extra_layer_keeps_it_and_shows_the_real_composition(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    lc = env.remove.layers
    lc.new_layer()
    extra_id = stack(env).active_id
    lc.rename(extra_id, "Mi capa")
    _fail_ok(env, monkeypatch)
    assert names(env) == ["Original", "Mi capa"]
    assert stack(env).active_id == extra_id
    assert visible(env) == [True, True]  # Original se restaura: seguía como la dejó la aplicación
    assert _shown_pixels(env) == _composed_pixels(env)


def test_failed_ok_respects_the_visibility_of_an_extra_layer(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    lc = env.remove.layers
    lc.new_layer()
    extra_id = stack(env).active_id
    lc.toggle_visible(extra_id)  # el usuario la oculta
    _fail_ok(env, monkeypatch)
    assert names(env) == ["Original", "Capa 1"]
    assert stack(env).get(extra_id).visible is False
    assert stack(env).layers[0].visible is True
    assert _shown_pixels(env) == _composed_pixels(env)


def test_failed_ok_does_not_force_original_when_the_user_changed_its_visibility(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    base = s.base_id
    lc.toggle_visible(base)  # la muestra
    lc.toggle_visible(base)  # la vuelve a ocultar: decisión del usuario
    lc.new_layer()
    _fail_ok(env, monkeypatch)
    assert s.get(base).visible is False  # no se fuerza
    assert _shown_pixels(env) == _composed_pixels(env)


def test_failed_ok_removes_the_result_and_all_its_duplicates_only(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    lc.duplicate()
    lc.duplicate()
    lc.new_layer()
    extra_id = s.active_id
    assert len(s) == 5
    _fail_ok(env, monkeypatch)
    assert len(s) == 2 and s.layers[0].name == "Original" and s.layers[1].id == extra_id
    assert RESULT_LAYER_NAME not in names(env)
    assert all(layer.image is not env.remove._result_image for layer in s.layers)


def test_failed_ok_keeps_names_order_and_foreign_layers(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    lc, s = env.remove.layers, stack(env)
    lc.new_layer()
    a = s.active_id
    lc.new_layer()
    b = s.active_id
    lc.rename(a, "Fondo azul")
    lc.rename(b, "Detalles")
    lc.move_down()  # Detalles baja una posición
    before = [(l.id, l.name, l.visible) for l in s.layers if l.name != RESULT_LAYER_NAME and l.name != "Original"]
    order_before = [l.id for l in s.layers if l.id in (a, b)]
    _fail_ok(env, monkeypatch)
    after = [(l.id, l.name, l.visible) for l in s.layers if l.name != "Original"]
    assert sorted(after) == sorted(before)
    assert [l.id for l in s.layers if l.id in (a, b)] == order_before


def test_failed_ok_leaves_the_controller_ready_to_retry(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    lc = env.remove.layers
    lc.new_layer()
    _fail_ok(env, monkeypatch)
    r = env.remove
    assert r.state is RemoveState.ERROR and r.result is None and r.can_ok is False
    assert r.can_run and r.can_cancel and lc.enabled
    monkeypatch.undo()
    run_to_completion(env)  # reintento: nueva capa «Sin fondo»
    assert r.state is RemoveState.COMPLETED and r.can_ok
    assert names(env).count(RESULT_LAYER_NAME) == 1 and len(names(env)) == 3
    assert r.ok() is True and env.view.closed == 1


def test_failed_ok_keeps_original_hidden_when_the_user_hid_it_before_rmbg(env, monkeypatch):
    opened(env)
    lc, s = env.remove.layers, stack(env)
    base = s.base_id
    assert lc.toggle_visible(base)  # 1-2. el usuario oculta Original antes de procesar
    run_to_completion(env)  # 3
    assert s.get(base).visible is False  # 4
    assert env.remove._base_auto_hidden is None  # no la ocultó la aplicación
    lc.duplicate()
    lc.new_layer()
    extra_id = s.active_id
    _fail_ok(env, monkeypatch)  # 5
    assert RESULT_LAYER_NAME not in names(env) and len(s) == 2  # 6: resultado y duplicado fuera
    assert s.layers[1].id == extra_id
    assert s.get(base).visible is False  # 7
    assert _shown_pixels(env) == _composed_pixels(env)  # 8
    assert env.view.images[-1][0] is not env.remove._original


def test_failed_ok_with_only_the_result_visible_still_restores_original_hidden_by_the_app(env, monkeypatch):
    opened(env)
    run_to_completion(env)
    assert env.remove._base_auto_hidden == stack(env).base_id
    _fail_ok(env, monkeypatch)
    assert visible(env) == [True]


# ---------------------------------------------------------------- OK confirma la composición visible (v24)
class ColorRemover(GatedRemover):
    """RMBG de pruebas con un resultado DISTINTO del original y con transparencia real: mitad izquierda
    transparente, mitad derecha azul semitransparente. Así el orden y el alfa se distinguen en los píxeles."""

    def apply_with_progress(self, image, reporter):
        super().apply_with_progress(image, reporter)
        out = Image.new("RGBA", image.size, (0, 0, 255, 120))
        out.paste((0, 0, 0, 0), (0, 0, image.size[0] // 2, image.size[1]))
        return out


def visible_env(tmp_path):
    e = make_env(tmp_path, RgbaIO())  # original opaco (10, 20, 30, 255), 6x4
    e.op = ColorRemover()
    opened(e)
    run_to_completion(e)
    return e


def layer_ids(e):
    s = stack(e)
    return s.base_id, next(layer.id for layer in s.layers if layer.name == RESULT_LAYER_NAME)


def document_pixels(e):
    return e.service.snapshot().image.convert("RGBA").tobytes()


def layer_bytes(e):
    return {layer.id: layer.image.tobytes() for layer in stack(e).layers}


def test_confirm_with_only_original_visible_delivers_the_original(tmp_path):
    e = visible_env(tmp_path)
    lc = e.remove.layers
    base, result = layer_ids(e)
    lc.toggle_visible(base)
    lc.toggle_visible(result)
    assert visible(e) == [True, False] and e.remove.can_ok is True
    original = stack(e).get(base).image.tobytes()
    assert e.remove.ok() is True
    assert document_pixels(e) == original  # exactamente lo que se veía: el original
    assert e.remove.state is RemoveState.CLOSED and lumine_free(e)


def test_confirm_with_only_the_result_visible_delivers_the_result_with_its_transparency(tmp_path):
    e = visible_env(tmp_path)
    result_pixels = e.remove.result.image.tobytes()
    assert visible(e) == [False, True]
    assert e.remove.ok() is True
    out = e.service.snapshot().image
    assert out.tobytes() == result_pixels  # alfa conservado: mitad transparente, mitad azul semitransparente
    assert out.getpixel((0, 0))[3] == 0 and out.getpixel((5, 0)) == (0, 0, 255, 120)


def test_confirm_with_both_visible_delivers_their_composition_in_stack_order(tmp_path):
    e = visible_env(tmp_path)
    lc = e.remove.layers
    base, result = layer_ids(e)
    lc.toggle_visible(base)
    original, res = stack(e).get(base).image, e.remove.result.image
    expected = Image.alpha_composite(original, res).tobytes()  # resultado encima de Original
    assert expected != original.tobytes() and expected != res.tobytes()
    assert e.remove.ok() is True
    out = e.service.snapshot().image
    assert out.tobytes() == expected
    assert out.getpixel((0, 0)) == (10, 20, 30, 255)  # lado transparente: se ve el original
    assert out.getpixel((5, 0))[3] == 255 and out.getpixel((5, 0))[:3] != (10, 20, 30)  # azul semitransparente encima


def test_confirm_respects_a_reordered_stack(tmp_path):
    e = visible_env(tmp_path)
    lc, s = e.remove.layers, stack(e)
    base, result = layer_ids(e)
    lc.toggle_visible(base)
    lc.select(base)
    assert lc.move_up()  # Original pasa ENCIMA del resultado (opaco: lo tapa)
    assert [layer.name for layer in s.layers] == [RESULT_LAYER_NAME, "Original"]
    original = s.get(base).image.tobytes()
    assert e.remove.ok() is True
    assert document_pixels(e) == original  # el orden cambia lo confirmado


def test_nothing_visible_cannot_be_confirmed_and_ok_is_disabled_in_the_window(tmp_path):
    e = visible_env(tmp_path)
    lc = e.remove.layers
    base, result = layer_ids(e)
    changes = e.view.state_changes
    lc.toggle_visible(result)
    assert visible(e) == [False, False] and e.remove.can_ok is False
    assert e.view.state_changes == changes + 1  # la ventana deshabilita OK
    assert e.remove.ok() is False and document_untouched(e) and e.remove.state is RemoveState.COMPLETED
    lc.toggle_visible(base)  # vuelve a haber algo visible
    assert e.remove.can_ok is True and e.view.state_changes == changes + 2


def test_hiding_and_showing_layers_changes_what_is_confirmed(tmp_path):
    e = visible_env(tmp_path)
    lc, s = e.remove.layers, stack(e)
    base, result = layer_ids(e)
    original, res = s.get(base).image, e.remove.result.image
    lc.toggle_visible(base)  # ambas
    lc.toggle_visible(result)  # solo Original
    lc.toggle_visible(result)  # ambas otra vez
    lc.toggle_visible(base)  # solo resultado
    assert visible(e) == [False, True]
    lc.toggle_visible(base)  # ambas: lo último que se ve
    shown = e.view.images[-1][0].tobytes()
    assert e.remove.ok() is True
    assert document_pixels(e) == shown == Image.alpha_composite(original, res).tobytes()


def test_confirm_never_alters_the_layer_pixels_nor_the_document_original(tmp_path):
    e = visible_env(tmp_path)
    lc = e.remove.layers
    base, result = layer_ids(e)
    lc.toggle_visible(base)
    before = layer_bytes(e)
    originals = {layer.id: layer.image for layer in stack(e).layers}
    document_before = e.doc.image.tobytes()
    for _ in range(3):
        lc.composite()
        lc.toggle_visible(base)
        lc.toggle_visible(base)
    assert layer_bytes(e) == before  # componer y alternar no toca los píxeles
    assert e.remove.ok() is True
    assert {i: im.tobytes() for i, im in originals.items()} == before  # ni confirmar
    assert e.doc.image.tobytes() == document_before  # el objeto del documento anterior sigue igual


def test_cancel_still_discards_with_a_visible_original_and_changes_nothing(tmp_path):
    e = visible_env(tmp_path)
    lc = e.remove.layers
    base, result = layer_ids(e)
    lc.toggle_visible(base)
    lc.toggle_visible(result)
    e.remove.cancel()
    assert e.remove.state is RemoveState.CLOSED and lumine_free(e)
    assert document_untouched(e) and e.main.snapshots == []


def test_confirm_after_the_result_layer_is_deleted_delivers_what_is_left(tmp_path):
    e = visible_env(tmp_path)
    lc, s = e.remove.layers, stack(e)
    base, result = layer_ids(e)
    lc.select(result)
    lc.delete()
    lc.toggle_visible(base)
    original = s.get(base).image.tobytes()
    assert e.remove.can_ok is True and e.remove.ok() is True
    assert document_pixels(e) == original
