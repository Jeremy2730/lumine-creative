"""tests/test_layers_panel.py

Responsabilidad:
    - ``LayersPanel`` con widgets reales y un ``LayersController`` real sobre una pila real:
      filas en orden (superior primero), capa activa, ojo, selección, renombrado en el sitio,
      botones habilitados según el estado, una sola capa, bloqueo, actualización de filas en el
      sitio (sin recrear widgets) y componente aislado (no depende de Remove ni del visor).

Notas:
    - Necesitan tkinter, customtkinter y pantalla; sin ellos se saltan (en un servidor sin pantalla:
      ``xvfb-run pytest``). NO se han podido ejecutar en el entorno de desarrollo (sin Tk): se
      validan en Windows. La lógica va probada sin Tk en ``test_layers_controller.py``.
"""
import ast
import time
from pathlib import Path

import pytest
from PIL import Image

tk = pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")

from app.controllers.layers_controller import LayersController  # noqa: E402
from core.layers import BASE_LAYER_NAME, LayerStack  # noqa: E402
from gui.panels.layers_panel import PANEL_WIDTH, LayersPanel  # noqa: E402

SIZE = (60, 40)


@pytest.fixture
def root():
    try:
        window = ctk.CTk()
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"sin pantalla: {exc}")
    yield window
    try:
        window.destroy()
    except Exception:  # noqa: BLE001
        pass


def build(root, extra_layers=0):
    stack = LayerStack.from_image(Image.new("RGBA", SIZE, (255, 0, 0, 255)))
    for _ in range(extra_layers):
        stack.add_layer()
    sunk = []
    controller = LayersController(stack, composite_sink=sunk.append)
    panel = LayersPanel(root, controller)
    panel.grid(row=0, column=0, sticky="ns")
    root.update()
    return panel, controller, stack, sunk


def state(button):
    return str(button.cget("state"))


def test_panel_has_fixed_width_and_shows_the_original(root):
    panel, controller, stack, _ = build(root)
    assert panel.cget("width") == PANEL_WIDTH
    assert panel.row_ids == (stack.base_id,)
    row = panel.row_widget(stack.base_id)
    assert BASE_LAYER_NAME in row.name_label.cget("text")
    assert panel.shows_empty_message is False


def test_rows_are_listed_top_first_and_active_is_marked(root):
    panel, controller, stack, _ = build(root, extra_layers=2)
    assert panel.row_ids == tuple(layer.id for layer in stack.top_first())
    active = panel.row_widget(stack.active_id)
    other = panel.row_widget(stack.base_id)
    assert int(active.cget("border_width")) == 2
    assert int(other.cget("border_width")) == 0


def test_clicking_a_row_selects_it_and_moves_the_highlight(root):
    panel, controller, stack, sunk = build(root, extra_layers=1)
    panel.row_widget(stack.base_id).activate()
    root.update()
    assert stack.active_id == stack.base_id
    assert int(panel.row_widget(stack.base_id).cget("border_width")) == 2
    assert int(panel.row_widget(panel.row_ids[0]).cget("border_width")) == 0


def test_eye_toggles_visibility_and_updates_the_row(root):
    panel, controller, stack, sunk = build(root)
    row = panel.row_widget(stack.base_id)
    shown = row.eye_button.cget("text")
    row.eye_button.invoke()
    root.update()
    assert stack.layers[0].visible is False
    assert row.eye_button.cget("text") != shown
    assert len(sunk) == 1
    row.eye_button.invoke()
    root.update()
    assert stack.layers[0].visible is True and row.eye_button.cget("text") == shown


def test_eye_click_keeps_the_same_row_widget(root):
    panel, controller, stack, _ = build(root)
    row = panel.row_widget(stack.base_id)
    row.eye_button.invoke()
    root.update()
    assert panel.row_widget(stack.base_id) is row  # actualizada en el sitio, no recreada


def test_buttons_follow_the_available_actions(root):
    panel, controller, stack, _ = build(root)
    assert state(panel.new_button) == "normal" and state(panel.duplicate_button) == "normal"
    assert state(panel.delete_button) == "disabled"  # una sola capa
    assert state(panel.up_button) == "disabled" and state(panel.down_button) == "disabled"
    panel.new_button.invoke()
    root.update()
    assert len(stack) == 2
    assert state(panel.delete_button) == "normal"
    assert state(panel.up_button) == "disabled" and state(panel.down_button) == "normal"


def test_new_duplicate_move_and_delete_buttons_drive_the_stack(root):
    panel, controller, stack, _ = build(root)
    panel.new_button.invoke()
    panel.duplicate_button.invoke()
    root.update()
    assert len(stack) == 3 and len(panel.row_ids) == 3
    panel.down_button.invoke()
    root.update()
    assert stack.index_of(stack.active_id) == 1
    panel.delete_button.invoke()
    root.update()
    assert len(stack) == 2 and len(panel.row_ids) == 2


def test_deleting_removes_only_that_rows_widget(root):
    panel, controller, stack, _ = build(root, extra_layers=1)
    keep = stack.base_id
    kept = panel.row_widget(keep)
    panel.delete_button.invoke()  # elimina la activa (la nueva)
    root.update()
    assert panel.row_ids == (keep,) and panel.row_widget(keep) is kept


def test_rename_in_place_commits(root):
    panel, controller, stack, _ = build(root)
    row = panel.row_widget(stack.base_id)
    row.start_rename()
    root.update()
    assert row.editing
    row.rename_entry.delete(0, "end")
    row.rename_entry.insert(0, "Retrato")
    row.commit_rename()
    root.update()
    assert not row.editing
    assert stack.layers[0].name == "Retrato"
    assert "Retrato" in row.name_label.cget("text")


def test_rename_cancel_discards_what_was_typed(root):
    panel, controller, stack, _ = build(root)
    row = panel.row_widget(stack.base_id)
    row.start_rename()
    row.rename_entry.delete(0, "end")
    row.rename_entry.insert(0, "Otro")
    row.cancel_rename()
    root.update()
    assert not row.editing and stack.layers[0].name == BASE_LAYER_NAME


def test_empty_name_is_rejected_and_previous_name_is_shown(root):
    panel, controller, stack, _ = build(root)
    row = panel.row_widget(stack.base_id)
    row.start_rename()
    row.rename_entry.delete(0, "end")
    row.commit_rename()
    root.update()
    assert stack.layers[0].name == BASE_LAYER_NAME
    assert BASE_LAYER_NAME in row.name_label.cget("text")


def test_a_repaint_during_editing_keeps_the_entry(root):
    panel, controller, stack, _ = build(root, extra_layers=1)
    row = panel.row_widget(stack.base_id)
    row.start_rename()
    controller.set_visible(stack.active_id, False)  # provoca un repintado del panel
    root.update()
    assert row.editing


def test_disabled_controller_disables_every_button(root):
    panel, controller, stack, _ = build(root, extra_layers=1)
    controller.set_enabled(False)
    root.update()
    for button in (
        panel.new_button,
        panel.duplicate_button,
        panel.delete_button,
        panel.up_button,
        panel.down_button,
    ):
        assert state(button) == "disabled"
    assert len(panel.row_ids) == 2
    for layer_id in panel.row_ids:  # también el ojo de TODAS las filas
        assert state(panel.row_widget(layer_id).eye_button) == "disabled"
    visibility = [layer.visible for layer in stack.layers]
    for layer_id in panel.row_ids:
        panel.row_widget(layer_id).eye_button.invoke()
    assert [layer.visible for layer in stack.layers] == visibility  # sin efecto
    panel.row_widget(stack.base_id).activate()  # el clic no cambia nada
    assert stack.active_id != stack.base_id
    controller.set_enabled(True)
    root.update()
    assert state(panel.new_button) == "normal"
    for layer_id in panel.row_ids:
        assert state(panel.row_widget(layer_id).eye_button) == "normal"
    panel.row_widget(stack.base_id).eye_button.invoke()
    assert stack.get(stack.base_id).visible is False  # vuelve a funcionar


def test_rows_created_while_disabled_start_with_a_disabled_eye(root):
    panel, controller, stack, _ = build(root)
    controller.set_enabled(False)
    stack.add_layer()  # cambio directo en la pila: el panel crea una fila nueva
    root.update()
    assert len(panel.row_ids) == 2
    for layer_id in panel.row_ids:
        assert state(panel.row_widget(layer_id).eye_button) == "disabled"


def test_result_layer_appears_on_top_active_and_original_dimmed(root):
    panel, controller, stack, sunk = build(root)
    original = panel.row_widget(stack.base_id)
    visible_text = original.eye_button.cget("text")
    controller.add_result_layer(Image.new("RGBA", SIZE, (0, 0, 255, 255)))
    root.update()
    top_id = panel.row_ids[0]
    assert stack.get(top_id).name == "Sin fondo" and stack.active_id == top_id
    assert panel.row_ids[1] == stack.base_id
    assert panel.row_widget(stack.base_id).eye_button.cget("text") != visible_text
    assert len(sunk) == 1


def test_panel_does_not_import_remove_nor_the_viewer():
    source = (Path(__file__).resolve().parent.parent / "gui" / "panels" / "layers_panel.py").read_text(
        encoding="utf-8"
    )
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
        elif isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
    assert not any(name.startswith("tools") or name.endswith("image_panel") for name in imported)


def test_many_changes_do_not_leak_widgets(root):
    panel, controller, stack, _ = build(root)
    deadline = time.time() + 5
    for _ in range(5):
        controller.new_layer()
        controller.delete()
    root.update()
    assert time.time() < deadline
    assert len(panel.row_ids) == 1 and len(panel._rows) == 1


def test_disabled_panel_does_not_start_renaming_and_works_again_when_enabled(root):
    panel, controller, stack, _ = build(root, extra_layers=1)
    controller.set_enabled(False)
    root.update()
    for layer_id in panel.row_ids:
        row = panel.row_widget(layer_id)
        row.start_rename()  # lo que ejecuta el doble clic sobre el nombre
        root.update()
        assert not row.editing and row.rename_entry is None
    controller.set_enabled(True)
    root.update()
    row = panel.row_widget(stack.base_id)
    row.start_rename()
    root.update()
    assert row.editing
    row.rename_entry.delete(0, "end")
    row.rename_entry.insert(0, "Otra vez")
    row.commit_rename()
    root.update()
    assert stack.get(stack.base_id).name == "Otra vez"


def double_click(root, label):
    """Doble clic real sobre el nombre. Tk no deja generar ``<Double-Button-1>`` con ``event_generate``
    ("Double, Triple, or Quadruple modifier not allowed"): se generan DOS pulsaciones seguidas con
    marcas de tiempo cercanas y es Tk quien sintetiza el doble clic y dispara el binding real.
    Se envían al widget interno de ``CTkLabel``, que es donde ``CTkLabel.bind`` registra el binding."""
    target = getattr(label, "_label", label)
    for t in (1000, 1060):
        target.event_generate("<ButtonPress-1>", x=2, y=2, time=t)
        target.event_generate("<ButtonRelease-1>", x=2, y=2, time=t + 10)
    root.update()


def test_double_click_on_the_name_starts_the_rename_when_enabled(root):
    """Control de la simulación: si el doble clic simulado no llegara al binding, la prueba del
    bloqueo pasaría sin probar nada."""
    panel, controller, stack, _ = build(root)
    row = panel.row_widget(stack.base_id)
    double_click(root, row.name_label)
    assert row.editing


def test_double_click_binding_goes_through_the_blocked_start_rename(root):
    panel, controller, stack, _ = build(root)
    controller.set_enabled(False)
    root.update()
    row = panel.row_widget(stack.base_id)
    double_click(root, row.name_label)
    assert not row.editing


def test_blocking_while_editing_discards_the_edit_without_renaming(root):
    panel, controller, stack, _ = build(root)
    row = panel.row_widget(stack.base_id)
    row.start_rename()
    row.rename_entry.delete(0, "end")
    row.rename_entry.insert(0, "No debe guardarse")
    controller.set_enabled(False)  # p. ej. empieza RMBG
    root.update()
    assert not row.editing
    assert stack.get(stack.base_id).name == BASE_LAYER_NAME
    assert BASE_LAYER_NAME in row.name_label.cget("text")
    controller.set_enabled(True)
    root.update()
    row.start_rename()
    assert row.editing
