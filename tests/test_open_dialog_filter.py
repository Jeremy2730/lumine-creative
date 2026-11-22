"""El filtro del explorador de archivos ofrece todos los formatos que se pueden abrir.

Necesita ``tkinter`` (el módulo de diálogos lo importa); no abre ninguna ventana.
"""
import pytest

pytest.importorskip("tkinter")

from config.settings import Settings  # noqa: E402
from gui.components import dialogs  # noqa: E402


def test_open_dialog_filter_lists_every_supported_extension(monkeypatch):
    captured = {}

    def fake_ask(**kwargs):
        captured.update(kwargs)
        return ""

    monkeypatch.setattr(dialogs.filedialog, "askopenfilename", fake_ask)
    assert dialogs.ask_image_path(Settings().allowed_extensions) is None
    (label, patterns), *_ = captured["filetypes"]
    shown = set(patterns.split())
    assert shown == {f"*{ext}" for ext in Settings().allowed_extensions}
    assert {"*.jpe", "*.jfif", "*.tif", "*.gif"} <= shown
