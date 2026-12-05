"""Confirmación de descarte (``gui/components/discard_dialog.py``). Necesita Tk (se omite sin pantalla)."""
import pytest


@pytest.fixture
def root():
    ctk = pytest.importorskip("customtkinter", reason="sin CustomTkinter")
    try:
        window = ctk.CTk()
    except Exception as exc:
        pytest.skip(f"sin pantalla: {exc}")
    yield window
    window.destroy()


def test_the_confirmation_dialog_returns_the_chosen_option(root):
    from gui.components.discard_dialog import DiscardChangesDialog

    for method, expected in (("_drop", True), ("_keep", False)):
        confirmation = DiscardChangesDialog(root)
        assert confirmation.discard is False
        getattr(confirmation, method)()
        assert confirmation.discard is expected


def test_closing_the_dialog_or_pressing_escape_or_return_means_keep_editing(root):
    from gui.components.discard_dialog import DiscardChangesDialog

    for how in ("close", "escape", "return"):
        confirmation = DiscardChangesDialog(root)
        if how == "close":
            confirmation.tk.call(confirmation.protocol("WM_DELETE_WINDOW"))  # lo que hace la X del propio diálogo
        else:
            confirmation.event_generate("<Escape>" if how == "escape" else "<Return>")
            confirmation.update()
        assert confirmation.discard is False
        if confirmation.winfo_exists():
            confirmation._keep()


def test_ask_discard_changes_waits_for_the_answer_and_cleans_up(root):
    import customtkinter as ctk

    from gui.components.discard_dialog import DiscardChangesDialog, ask_discard_changes

    def answer():
        (dialog,) = [w for w in root.winfo_children() if isinstance(w, DiscardChangesDialog)]
        dialog._drop()

    root.after(60, answer)
    assert ask_discard_changes(root) is True
    root.update()
    assert [w for w in root.winfo_children() if isinstance(w, ctk.CTkToplevel)] == []  # no queda ventana ni job


def test_the_dialog_takes_the_modal_only_after_its_delay_and_never_after_closing(root):
    from gui.components.discard_dialog import DiscardChangesDialog

    confirmation = DiscardChangesDialog(root)
    assert confirmation._job is not None
    confirmation._keep()
    assert confirmation._job is None and not confirmation.winfo_exists()
