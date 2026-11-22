"""Identidad de la aplicación: nombre visible y autor (no necesita pantalla)."""
from __future__ import annotations

import ast
from pathlib import Path

from config.settings import Settings

ROOT = Path(__file__).resolve().parents[1]


def test_default_name_is_exactly_lumine_creative():
    assert Settings().app_title == "Lumine Creative"


def test_author_is_untouched():
    assert Settings().author == "by Gerson Moncada"


def test_no_production_code_still_uses_the_old_name():
    old = ("Herramienta para Diseño", "HERRAMIENTA PARA DISEÑO", "Herramienta para el diseño")
    offenders = []
    for folder in ("app", "config", "core", "gui", "tools", "main.py"):
        base = ROOT / folder
        files = [base] if base.is_file() else base.rglob("*.py")
        for path in files:
            text = path.read_text(encoding="utf-8")
            if any(name in text for name in old):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_header_shows_the_title_as_is_without_changing_case():
    """El encabezado no debe transformar el nombre (antes lo pasaba a mayúsculas con ``.upper()``)."""
    tree = ast.parse((ROOT / "gui" / "main_window.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {"upper", "lower", "title", "capitalize"}:
            target = ast.unparse(node.func.value)
            assert "app_title" not in target, f"app_title se transforma con .{node.func.attr}()"
