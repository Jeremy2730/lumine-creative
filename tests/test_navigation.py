"""tests/test_navigation.py

Responsabilidad:
    - ``ViewNavigation``: qué vista del espacio central se ve según lo pedido y según haya o no
      documento, sin guardar un segundo estado de «hay documento».

No conoce:
    - Widgets (no requiere display).
"""
import subprocess
import sys
from pathlib import Path

import pytest

from app.navigation import CenterView, ViewNavigation

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_starts_on_the_start_view_with_or_without_document():
    nav = ViewNavigation()
    assert nav.visible(False) is CenterView.START
    assert nav.visible(True) is CenterView.START  # nada pidió el editor todavía


def test_without_document_the_start_view_is_always_visible():
    nav = ViewNavigation()
    nav.show_editor()
    assert nav.visible(False) is CenterView.START  # aunque se pida el editor


def test_editor_with_document_and_back_to_start_and_editor_again():
    nav = ViewNavigation()
    nav.show_editor()
    assert nav.visible(True) is CenterView.EDITOR
    nav.show_start()
    assert nav.visible(True) is CenterView.START
    nav.show_editor()
    assert nav.visible(True) is CenterView.EDITOR


def test_buttons_follow_the_visible_view():
    nav = ViewNavigation()
    assert (nav.can_go_home(False), nav.can_go_back(False)) == (False, False)  # sin documento ninguno
    assert (nav.can_go_home(True), nav.can_go_back(True)) == (False, True)  # inicio con documento: flecha
    nav.show_editor()
    assert (nav.can_go_home(True), nav.can_go_back(True)) == (True, False)  # editor: casita
    nav.show_start()
    assert (nav.can_go_home(True), nav.can_go_back(True)) == (False, True)


@pytest.mark.parametrize("has_document", [False, True])
def test_home_and_back_are_never_both_available(has_document):
    nav = ViewNavigation()
    for step in (nav.show_editor, nav.show_start, nav.show_editor, nav.show_start):
        step()
        assert not (nav.can_go_home(has_document) and nav.can_go_back(has_document))


def test_repeated_toggling_is_stable():
    nav = ViewNavigation()
    nav.show_editor()
    for _ in range(50):
        nav.show_start()
        nav.show_editor()
    assert nav.visible(True) is CenterView.EDITOR


def test_it_stores_no_document_state():
    nav = ViewNavigation()
    assert set(vars(nav)) == {"_wants_start"}  # solo la vista pedida


def test_navigation_module_has_no_tkinter():
    code = (
        "import sys\nsys.modules['tkinter'] = None\nsys.modules['customtkinter'] = None\n"
        f"sys.path.insert(0, {str(PROJECT_ROOT)!r})\n"
        "import app.navigation\nprint('ok')\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, cwd=PROJECT_ROOT)
    assert out.returncode == 0, out.stderr
