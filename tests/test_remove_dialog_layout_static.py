"""Etapa 5b, comprobación ESTÁTICA (sin Tk) de la distribución de ``RemoveDialog``.

No sustituye a las pruebas gráficas de ``test_remove_dialog.py`` (Windows): solo lee el código fuente.
"""
import ast
from pathlib import Path

SOURCE = (Path(__file__).resolve().parent.parent / "tools" / "remove" / "dialog.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def calls(name):
    return [
        n for n in ast.walk(TREE)
        if isinstance(n, ast.Call) and (getattr(n.func, "id", None) == name or getattr(n.func, "attr", None) == name)
    ]


def grid_of(receiver):
    return [c for c in calls("grid") if ast.unparse(c.func.value) == receiver]


def kw(call, key):
    for k in call.keywords:
        if k.arg == key:
            return ast.literal_eval(k.value) if not isinstance(k.value, ast.Name) else k.value.id
    return None


def test_there_is_a_single_image_panel_and_a_single_layers_panel():
    assert len(calls("ImagePanel")) == 1
    assert len(calls("LayersPanel")) == 1


def test_layers_panel_gets_the_session_layers_controller_and_sits_in_column_1():
    (panel,) = calls("LayersPanel")
    assert ast.unparse(panel.args[1]) == "controller.layers"
    (grid,) = grid_of("self._layers_panel")
    assert kw(grid, "column") == 1 and kw(grid, "row") == 0 and kw(grid, "sticky") == "ns"


def test_viewer_keeps_column_0_and_the_bottom_container_spans_both_columns():
    (viewer,) = grid_of("self._viewer")
    assert kw(viewer, "column") == 0 and kw(viewer, "row") == 0 and kw(viewer, "sticky") == "nsew"
    (bottom,) = grid_of("bottom")
    assert kw(bottom, "row") == 1 and kw(bottom, "column") == 0 and kw(bottom, "columnspan") == 2


def test_window_size_policy_is_untouched():
    assert '_MIN_SIZE = (680, 560)' in SOURCE and '_WINDOW_SIZE = "980x760"' in SOURCE
    assert "enable_maximize(self)" in SOURCE and "iconify" not in SOURCE


def test_dialog_does_not_duplicate_layer_logic():
    code = ast.unparse(TREE)  # sin comentarios ni docstrings largos: se mira el código
    for forbidden in ("layers.set_enabled", "LayerStack", "compose(", "can_new", "layers.select", "layers.stack"):
        assert forbidden not in code
