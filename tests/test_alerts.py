"""Aviso sonoro estándar (``gui/components/alerts.py``). Sin Tk (``winsound`` se simula)."""
import ast
import sys
import types
from pathlib import Path

import importlib.util

# ``gui/components/__init__.py`` importa CustomTkinter; el módulo del aviso no lo necesita, así que se carga
# por ruta para poder probarlo sin pantalla ni CustomTkinter.
_PATH = Path(__file__).resolve().parent.parent / "gui" / "components" / "alerts.py"
_SPEC = importlib.util.spec_from_file_location("lumine_alerts_under_test", _PATH)
alerts = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(alerts)


def fake_winsound(monkeypatch, fail=False):
    played = []
    module = types.ModuleType("winsound")
    module.MB_ICONEXCLAMATION = 0x30

    def beep(kind):
        if fail:
            raise RuntimeError("sin audio")
        played.append(kind)

    module.MessageBeep = beep
    monkeypatch.setitem(sys.modules, "winsound", module)
    return played


def test_warning_sound_is_the_standard_exclamation_sound_and_nothing_else(monkeypatch):
    played = fake_winsound(monkeypatch)
    fallback = []
    assert alerts.play_warning_sound(lambda: fallback.append(1)) is True
    assert played == [0x30] and fallback == []


def test_warning_sound_falls_back_to_the_widget_bell(monkeypatch):
    fake_winsound(monkeypatch, fail=True)
    bells = []
    assert alerts.play_warning_sound(lambda: bells.append(1)) is False and bells == [1]
    monkeypatch.setitem(sys.modules, "winsound", None)  # fuera de Windows: ImportError
    assert alerts.play_warning_sound(lambda: bells.append(2)) is False and bells == [1, 2]


def test_warning_sound_never_raises(monkeypatch):
    monkeypatch.setitem(sys.modules, "winsound", None)

    def broken():
        raise RuntimeError("sin bell")

    assert alerts.play_warning_sound(broken) is False
    assert alerts.play_warning_sound() is False


def test_the_module_exposes_only_the_warning_sound_and_has_no_native_window_machinery():
    assert alerts.__all__ == ["play_warning_sound"]
    code = Path(alerts.__file__).read_text(encoding="utf-8")
    words = {n.id for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(ast.parse(code)) if isinstance(n, ast.Attribute)
    }
    assert words.isdisjoint({"ctypes", "windll", "WNDPROC", "WINFUNCTYPE", "SetWindowLongPtrW", "GetParent"})
