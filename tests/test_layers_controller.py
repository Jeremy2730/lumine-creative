"""tests/test_layers_controller.py

Responsabilidad:
    - ``LayersController`` con una vista y un destino de imagen falsos: filas, acciones
      disponibles, composición entregada solo cuando cambia, bloqueo, resultado «Sin fondo»,
      aislamiento de fallos y cierre. No necesita Tk.
"""
import pytest
from PIL import Image

from app.controllers.layers_controller import LayerActions, LayersController
from core.layers import BASE_LAYER_NAME, MAX_LAYERS, RESULT_LAYER_NAME, LayerStack

SIZE = (30, 20)
RED = (255, 0, 0, 255)


def solid(color=RED, size=SIZE):
    return Image.new("RGBA", size, color)


class FakeView:
    def __init__(self):
        self.calls = []

    def show_layers(self, rows, actions):
        self.calls.append((tuple(rows), actions))

    @property
    def rows(self):
        return self.calls[-1][0]

    @property
    def actions(self):
        return self.calls[-1][1]


@pytest.fixture
def setup():
    stack = LayerStack.from_image(solid())
    sunk = []
    controller = LayersController(stack, composite_sink=sunk.append)
    view = FakeView()
    controller.attach_view(view)
    return controller, stack, view, sunk


def test_attach_view_pushes_current_state(setup):
    controller, stack, view, sunk = setup
    assert len(view.calls) == 1
    (row,) = view.rows
    assert (row.name, row.visible, row.active) == (BASE_LAYER_NAME, True, True)
    assert row.thumbnail.mode == "RGB"
    assert sunk == []  # nada se entrega hasta que algo cambia (o se pide publish)


def test_publish_delivers_current_composite(setup):
    controller, stack, view, sunk = setup
    controller.publish()
    assert sunk == [stack.layers[0].image]


def test_rows_are_top_first_with_active_flag(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    assert [r.name for r in view.rows] == ["Capa 1", BASE_LAYER_NAME]
    assert [r.active for r in view.rows] == [True, False]


def test_new_layer_is_empty_transparent_and_active(setup):
    controller, stack, view, sunk = setup
    assert controller.new_layer() is True
    assert stack.active.image.getextrema()[3] == (0, 0)
    assert len(sunk) == 1  # la composición se entrega una vez


def test_duplicate_active(setup):
    controller, stack, view, sunk = setup
    assert controller.duplicate() is True
    assert [r.name for r in view.rows] == [f"{BASE_LAYER_NAME} copia", BASE_LAYER_NAME]
    assert stack.active.image is stack.layers[0].image


def test_select_changes_active_without_touching_the_viewer(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    sunk.clear()
    assert controller.select(stack.base_id) is True
    assert stack.active_id == stack.base_id
    assert sunk == []  # cambiar de capa activa no recompone
    assert controller.select(stack.base_id) is False


def test_rename_does_not_touch_the_viewer_and_updates_rows(setup):
    controller, stack, view, sunk = setup
    assert controller.rename(stack.active_id, "Foto") is True
    assert view.rows[0].name == "Foto" and sunk == []


def test_rejected_rename_repaints_previous_name(setup):
    controller, stack, view, sunk = setup
    before = len(view.calls)
    assert controller.rename(stack.active_id, "   ") is False
    assert len(view.calls) == before + 1  # la vista vuelve a recibir el nombre vigente
    assert view.rows[0].name == BASE_LAYER_NAME


def test_toggle_visibility_recomposes(setup):
    controller, stack, view, sunk = setup
    assert controller.toggle_visible(stack.active_id) is True
    assert view.rows[0].visible is False
    assert sunk[-1].getextrema()[3] == (0, 0)
    assert controller.toggle_visible(stack.active_id) is True
    assert sunk[-1].getpixel((0, 0)) == RED
    assert controller.set_visible(stack.active_id, True) is False


def test_move_up_down_and_action_availability(setup):
    controller, stack, view, sunk = setup
    assert view.actions == LayerActions(
        enabled=True, can_new=True, can_duplicate=True, can_delete=False, can_move_up=False, can_move_down=False
    )
    controller.new_layer()
    controller.new_layer()  # tres capas, activa arriba
    assert view.actions.can_move_up is False and view.actions.can_move_down is True
    assert controller.move_up() is False
    assert controller.move_down() is True
    assert view.actions.can_move_up is True and view.actions.can_move_down is True
    controller.move_down()
    assert view.actions.can_move_down is False
    assert controller.move_down() is False


def test_delete_active_and_last_layer_protected(setup):
    controller, stack, view, sunk = setup
    assert controller.delete() is False  # única capa
    controller.new_layer()
    assert view.actions.can_delete is True
    assert controller.delete() is True
    assert len(stack) == 1 and stack.active_id == stack.base_id
    assert view.actions.can_delete is False


def test_layer_limit_disables_new_and_duplicate(setup):
    controller, stack, view, sunk = setup
    while not stack.is_full:
        assert controller.new_layer() is True
    assert len(stack) == MAX_LAYERS
    assert view.actions.can_new is False and view.actions.can_duplicate is False
    assert controller.new_layer() is False and controller.duplicate() is False


def test_add_result_layer_hides_original_activates_new_and_repaints_once(setup):
    controller, stack, view, sunk = setup
    base = stack.base_id
    calls_before = len(view.calls)
    result = Image.new("RGBA", SIZE, (0, 0, 255, 255))
    assert controller.add_result_layer(result) is True
    assert [l.name for l in stack.layers] == [BASE_LAYER_NAME, RESULT_LAYER_NAME]
    assert stack.get(base).visible is False
    assert stack.active.name == RESULT_LAYER_NAME and stack.active.image is result
    assert len(sunk) == 1 and len(view.calls) == calls_before + 1  # un solo repintado
    assert sunk[0] is result  # una capa visible: se entrega sin copiar
    assert [r.name for r in view.rows] == [RESULT_LAYER_NAME, BASE_LAYER_NAME]


def test_add_result_layer_goes_directly_above_original_even_with_other_layers(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    controller.add_result_layer(solid())
    assert [l.name for l in stack.layers] == [BASE_LAYER_NAME, RESULT_LAYER_NAME, "Capa 1"]


def test_add_result_layer_after_original_was_deleted_goes_on_top(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    controller.select(stack.base_id)
    controller.delete()
    assert stack.base_id is None
    assert controller.add_result_layer(solid()) is True
    assert stack.layers[-1].name == RESULT_LAYER_NAME and stack.active.name == RESULT_LAYER_NAME


def test_add_result_layer_wrong_size_changes_nothing(setup):
    controller, stack, view, sunk = setup
    calls = len(view.calls)
    assert controller.add_result_layer(solid(size=(5, 5))) is False
    assert len(stack) == 1 and stack.get(stack.base_id).visible is True
    assert sunk == [] and len(view.calls) == calls


def test_add_result_layer_when_full_does_not_hide_original(setup):
    controller, stack, view, sunk = setup
    while not stack.is_full:
        controller.new_layer()
    assert controller.add_result_layer(solid()) is False
    assert stack.get(stack.base_id).visible is True


def test_disabled_blocks_every_action_and_tells_the_view(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    controller.set_enabled(False)
    assert view.actions.enabled is False
    assert not (view.actions.can_new or view.actions.can_duplicate or view.actions.can_delete)
    assert not (view.actions.can_move_up or view.actions.can_move_down)
    snapshot = stack.render_key(), stack.active_id, [l.name for l in stack.layers]
    for result in (
        controller.select(stack.base_id),
        controller.toggle_visible(stack.base_id),
        controller.rename(stack.base_id, "X"),
        controller.move_up(),
        controller.new_layer(),
        controller.duplicate(),
        controller.delete(),
        controller.add_result_layer(solid()),
    ):
        assert result is False
    assert (stack.render_key(), stack.active_id, [l.name for l in stack.layers]) == snapshot
    controller.set_enabled(True)
    assert view.actions.enabled is True and controller.new_layer() is True


def test_unknown_layer_id_is_rejected_without_raising(setup):
    controller, stack, view, sunk = setup
    assert controller.select(999) is False
    assert controller.toggle_visible(999) is False
    assert controller.rename(999, "X") is False


def test_composite_is_cached_until_the_look_changes(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    first = controller.composite()
    assert controller.composite() is first
    controller.rename(stack.active_id, "Otro")
    assert controller.composite() is first
    controller.set_visible(stack.active_id, False)
    assert controller.composite() is not first


def test_sink_not_called_again_for_same_look(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    count = len(sunk)
    controller.publish()
    assert len(sunk) == count + 1  # publish fuerza la entrega
    controller.select(stack.base_id)
    assert len(sunk) == count + 1


def test_thumbnail_is_generated_once_per_content(setup):
    controller, stack, view, sunk = setup
    generated = controller._thumbs.generated
    controller.rename(stack.active_id, "A")
    controller.select(stack.active_id)
    controller.toggle_visible(stack.active_id)
    assert controller._thumbs.generated == generated


def test_view_failure_does_not_break_controller(setup):
    controller, stack, view, sunk = setup

    class Broken:
        def show_layers(self, rows, actions):
            raise RuntimeError("falla")

    controller.attach_view(Broken())
    assert controller.new_layer() is True
    assert len(stack) == 2 and len(sunk) == 1


def test_sink_failure_does_not_break_controller_or_view():
    stack = LayerStack.from_image(solid())

    def bad_sink(_image):
        raise RuntimeError("falla")

    controller = LayersController(stack, composite_sink=bad_sink)
    view = FakeView()
    controller.attach_view(view)
    assert controller.new_layer() is True
    assert len(view.calls) == 2 and len(stack) == 2


def test_set_composite_sink_after_construction():
    stack = LayerStack.from_image(solid())
    controller = LayersController(stack)
    assert controller.new_layer() is True  # sin sink: no falla
    sunk = []
    controller.set_composite_sink(sunk.append)
    controller.new_layer()
    assert len(sunk) == 1


def test_changes_made_directly_on_the_stack_also_reach_view_and_sink(setup):
    controller, stack, view, sunk = setup
    stack.add_layer(solid((0, 255, 0, 255)), "Directa")
    assert [r.name for r in view.rows][0] == "Directa" and len(sunk) == 1


def test_close_stops_everything_and_is_idempotent(setup):
    controller, stack, view, sunk = setup
    calls = len(view.calls)
    controller.close()
    controller.close()
    stack.add_layer()
    assert len(view.calls) == calls and sunk == []
    assert controller.new_layer() is False
    controller.attach_view(FakeView())  # ignorado tras cerrar


def test_rows_for_a_stack_with_removed_layers_drop_their_thumbnails(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    controller.delete()
    assert len(controller._thumbs) == 1


@pytest.mark.parametrize("action", ["new_layer", "duplicate", "delete"])
def test_each_action_repaints_the_panel_once(setup, action):
    controller, stack, view, sunk = setup
    controller.new_layer()  # para que eliminar sea posible
    before = len(view.calls)
    assert getattr(controller, action)() is True
    assert len(view.calls) == before + 1


def test_error_inside_a_batch_still_flushes_what_changed(setup):
    controller, stack, view, sunk = setup
    controller.new_layer()
    before = len(view.calls)
    assert controller.rename(stack.active_id, "") is False
    assert len(view.calls) == before + 1  # solo el repintado que restablece el nombre


def test_opacity_and_offset_changes_made_on_the_stack_recompose_the_viewer(setup):
    controller, stack, view, sunk = setup
    top = stack.add_layer(solid((0, 255, 0, 255)))
    sunk.clear()
    stack.set_opacity(top.id, 0.5)
    stack.set_offset(top.id, (2, 0))
    assert len(sunk) == 2


def test_add_result_layer_takes_the_image_without_copying(setup):
    controller, stack, view, sunk = setup
    result = solid((0, 0, 255, 255))
    controller.add_result_layer(result)
    assert stack.active.image is result
