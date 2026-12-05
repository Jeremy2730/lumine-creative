"""B3: la antigua ventana flotante de Remove ya no existe. Pruebas ESTÁTICAS (sin Tk) sobre el código de producción."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PRODUCTION = [p for pkg in ("app", "config", "core", "gui", "tools", "scripts") for p in (ROOT / pkg).rglob("*.py")]
PRODUCTION.append(ROOT / "main.py")


def _code(path: Path) -> str:
    """Código sin docstrings (los textos explicativos pueden nombrar lo que ya no existe)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant):
                node.body[0] = ast.Pass()
    return ast.unparse(tree)


def test_the_old_modules_do_not_exist():
    for gone in ("tools/remove/dialog.py", "tools/remove/window_policy.py"):
        assert not (ROOT / gone).exists(), gone


@pytest.mark.parametrize(
    "needle",
    ["RemoveDialog", "enable_maximize", "refuse_close", "_MSG_CLOSE_REFUSED", "window_policy", "remove.dialog",
     "_remove_dialog", "_setup_job", "_SETUP_DELAY_MS", "_finish_window_setup", "_on_close_request", "WS_MAXIMIZEBOX",
     "SetWindowPos"],
)
def test_no_production_code_mentions_the_old_window(needle):
    offenders = [p.relative_to(ROOT).as_posix() for p in PRODUCTION if needle in _code(p)]
    assert offenders == []


def test_the_only_toplevel_left_in_the_remove_flow_is_the_discard_confirmation():
    toplevel_users = []
    for path in list((ROOT / "tools" / "remove").rglob("*.py")) + [
        ROOT / "gui" / "main_window.py", ROOT / "gui" / "components" / "discard_dialog.py"
    ]:
        if "CTkToplevel" in _code(path) or ".transient(" in _code(path) or ".grab_set(" in _code(path):
            toplevel_users.append(path.relative_to(ROOT).as_posix())
    assert toplevel_users == ["gui/components/discard_dialog.py"]


def test_the_close_paths_of_remove_all_go_through_request_close():
    controller = (ROOT / "tools" / "remove" / "controller.py").read_text(encoding="utf-8")
    assert "def request_close" in controller and "def refuse_close" not in controller
    main = _code(ROOT / "gui" / "main_window.py")
    assert main.count("request_close(") == 1 and "refuse_close" not in main
    callers = [p.relative_to(ROOT).as_posix() for p in PRODUCTION if ".request_close(" in _code(p)]
    assert callers == ["gui/main_window.py"]


def test_remove_touches_no_native_window_api():
    for path in list((ROOT / "tools" / "remove").rglob("*.py")) + [ROOT / "gui" / "components" / "alerts.py"]:
        code = _code(path)
        for banned in ("ctypes", "windll", "WNDPROC", "GetParent", "GA_ROOT", "SC_MINIMIZE", "PostMessageW"):
            assert banned not in code, (path.name, banned)
