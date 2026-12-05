"""Curvas de la barra de carga de Remove (``tools/remove/progress_curves.py``). Funciones puras: sin Tk."""
from tools.remove import progress_curves as pc


def test_the_wait_curve_only_moves_right_never_resets_and_never_reaches_the_end():
    times = [i * 0.02 for i in range(0, 3000)]  # 60 s a 20 ms
    values = [pc.wait_value(x) for x in times]
    assert values[0] == 0
    assert all(b >= a for a, b in zip(values, values[1:]))  # nunca retrocede: sin reinicio ni rebote
    assert max(values) < 1.0 and max(values) <= pc.WAIT_CEILING  # el 100 % no lo pone la espera
    assert max(b - a for a, b in zip(values, values[1:])) < 0.02  # sin saltos


def test_the_wait_curve_ignores_negative_time():
    assert pc.wait_value(-5) == 0


def test_the_final_fill_goes_from_where_it_was_to_one_and_never_goes_back():
    fill = [pc.finish_value(0.4, i * 0.02) for i in range(20)]
    assert fill[0] == 0.4 and fill[-1] == 1.0 and all(b >= a for a, b in zip(fill, fill[1:]))
    assert pc.finish_value(0.4, -1) == 0.4 and pc.finish_value(0.4, 99) == 1.0


def test_timings_are_the_approved_ones_and_the_module_has_no_gui_dependency():
    assert (pc.FRAME_MS, pc.WAIT_TAU_S, pc.WAIT_CEILING, pc.FINISH_S, pc.HOLD_S) == (20, 2.5, 0.95, 0.30, 0.15)
    import ast
    from pathlib import Path

    tree = ast.parse(Path(pc.__file__).read_text(encoding="utf-8"))
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported <= {"__future__"}
