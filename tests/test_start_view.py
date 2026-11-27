"""tests/test_start_view.py

Responsabilidad:
    - ``StartView`` y su integración en ``MainWindow`` con widgets reales: estado vacío, tarjetas,
      miniaturas y marcadores, archivos no disponibles, clic que abre por ``FileController``,
      alternancia con el visor (una sola instancia, sin widgets nuevos al cambiar de vista),
      actualización de la lista al abrir un archivo y cierre ordenado.

No conoce:
    - Diálogos nativos: el selector de archivos se sustituye por una función falsa.

Notas:
    - Necesitan tkinter, customtkinter y display; sin ellos se saltan (en un servidor sin pantalla:
      ``xvfb-run pytest``). La lógica de datos y de hilos se prueba sin Tk en ``test_start_controller.py``.
"""
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

tk = pytest.importorskip("tkinter")
ctk = pytest.importorskip("customtkinter")

import gui.main_window as main_window  # noqa: E402
from app.controllers.design_controller import StatusLevel  # noqa: E402
from app.application import build_controllers, build_start_controller  # noqa: E402
from app.controllers.start_controller import StartItem  # noqa: E402
from app.services.recent_files import path_key  # noqa: E402
from config.settings import Settings  # noqa: E402
from gui.main_window import MainWindow  # noqa: E402
from gui.panels.image_panel import ImagePanel  # noqa: E402
from gui.panels.start_view import StartView  # noqa: E402

TITLE = "Lumine Creative"


def png(path: Path, size=(400, 300), seed=0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.random.default_rng(seed).integers(0, 256, (size[1], size[0], 3), dtype=np.uint8)
    Image.fromarray(data, "RGB").save(path)
    return path


def pump(win, condition, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        win.update()
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("timeout esperando a la ventana")


def top_of(win, *widgets):
    """Cuál de ``widgets`` está delante (``winfo_children`` va de abajo hacia arriba)."""
    ordered = [child for child in win.winfo_children() if child in widgets]
    return ordered[-1]


@pytest.fixture
def ui(tmp_path, monkeypatch, tk_gc_on_main_thread):
    settings = Settings(data_dir=tmp_path / "datos", output_dir=tmp_path / "out", app_title=TITLE)
    design, files = build_controllers(settings)
    start = build_start_controller(settings, files)
    try:
        win = MainWindow(design, settings, files, start)
    except tk.TclError:
        pytest.skip("sin display: ejecuta con xvfb-run")
    design.attach_view(win)
    files.attach_view(win)
    answers = SimpleNamespace(open=None)
    monkeypatch.setattr(main_window, "ask_image_path", lambda extensions, parent=None: answers.open)
    ns = SimpleNamespace(win=win, design=design, files=files, start=start, settings=settings, tmp=tmp_path, answers=answers)
    yield ns
    if not win._closed:
        win.exit_application()


def wait_open(ui):
    pump(ui.win, lambda: not ui.design.is_busy and ui.files.document is not None)


def count_widgets(widget) -> int:
    return 1 + sum(count_widgets(child) for child in widget.winfo_children())


# ---------------------------------------------------------------- StartView suelta
@pytest.fixture
def bare(tmp_path, tk_gc_on_main_thread):
    from app.services.recent_files import RecentFiles
    from app.services.thumbnails import ThumbnailService
    from app.controllers.start_controller import StartController

    try:
        root = ctk.CTk()
    except tk.TclError:
        pytest.skip("sin display: ejecuta con xvfb-run")
    opened = []
    controller = StartController(
        RecentFiles(tmp_path / "r.json"),
        ThumbnailService(tmp_path / "t"),
        open_path=opened.append,
        open_dialog=lambda: opened.append("dialogo"),
    )
    view = StartView(root, controller, TITLE)
    view.pack(fill="both", expand=True)
    controller.attach_view(view)
    yield SimpleNamespace(root=root, view=view, controller=controller, opened=opened, tmp=tmp_path)
    root.destroy()


def item(tmp_path, name="a.png", available=True) -> StartItem:
    path = tmp_path / "carpeta" / name
    from datetime import datetime, timezone

    return StartItem(path_key(path), path, name, str(path.parent), datetime.now(timezone.utc), available)


def test_start_view_builds_and_welcomes_with_app_name(bare):
    bare.root.update()
    texts = []

    def collect(widget):
        try:
            texts.append(widget.cget("text"))
        except Exception:  # noqa: BLE001 - no todos los widgets tienen texto
            pass
        for child in widget.winfo_children():
            collect(child)

    collect(bare.view)
    assert any(TITLE in str(t) for t in texts) and any("Abrir imagen" in str(t) for t in texts)


def test_empty_state_is_shown_for_no_recent_files(bare):
    bare.view.show_items([])
    bare.root.update()
    assert bare.view._empty.winfo_manager() == "grid"
    assert bare.view._list_holder.winfo_manager() == ""
    assert bare.view._cards == {}


def test_nothing_is_shown_before_the_first_list_arrives(bare):
    bare.root.update()
    assert bare.view._empty.winfo_manager() == "" and bare.view._list_holder.winfo_manager() == ""


def test_items_create_one_card_each(bare):
    items = [item(bare.tmp, f"{i}.png") for i in range(5)]
    bare.view.show_items(items)
    bare.root.update()
    assert list(bare.view._cards) == [i.key for i in items]
    assert bare.view._empty.winfo_manager() == "" and bare.view._list_holder.winfo_manager() == "grid"


def test_thumbnail_replaces_the_placeholder_keeping_proportion(bare):
    a = item(bare.tmp)
    bare.view.show_items([a])
    card = bare.view._cards[a.key]
    assert card._image is None
    bare.view.set_thumbnail(a.key, Image.new("RGB", (256, 64), "red"))
    assert card._image is not None and card._image.cget("size") == (176, 44)


def test_small_thumbnail_is_not_enlarged(bare):
    a = item(bare.tmp)
    bare.view.show_items([a])
    bare.view.set_thumbnail(a.key, Image.new("RGB", (40, 30), "red"))
    assert bare.view._cards[a.key]._image.cget("size") == (40, 30)


def test_missing_thumbnail_keeps_the_placeholder(bare):
    a = item(bare.tmp)
    bare.view.show_items([a])
    bare.view.set_thumbnail(a.key, None)
    card = bare.view._cards[a.key]
    assert card._image is None and card._thumb.cget("text") == "🖼"


def test_thumbnail_for_an_unknown_card_is_ignored(bare):
    bare.view.show_items([item(bare.tmp)])
    bare.view.set_thumbnail("otra-clave", Image.new("RGB", (10, 10)))  # no lanza


def test_unavailable_file_is_marked_and_does_not_open(bare):
    gone = item(bare.tmp, "perdida.png", available=False)
    bare.view.show_items([gone])
    card = bare.view._cards[gone.key]
    labels = [c.cget("text") for c in card.winfo_children() if hasattr(c, "cget")]
    assert any("No disponible" in str(t) for t in labels)
    card.activate()
    assert bare.opened == []


def test_clicking_an_available_card_opens_it_through_the_controller(bare):
    a = item(bare.tmp)
    bare.view.show_items([a])
    bare.view._cards[a.key].activate()
    assert bare.opened == [a.path]


def test_open_button_uses_the_existing_dialog_command(bare):
    from gui.components.buttons import PrimaryButton

    def find(widget):
        if isinstance(widget, PrimaryButton):
            return widget
        for child in widget.winfo_children():
            found = find(child)
            if found:
                return found

    find(bare.view).invoke()
    assert bare.opened == ["dialogo"]


def test_rebuilding_the_list_destroys_old_cards(bare):
    bare.view.show_items([item(bare.tmp, f"{i}.png") for i in range(6)])
    bare.root.update()
    before = count_widgets(bare.view)
    bare.view.show_items([item(bare.tmp, f"{i}.png") for i in range(6)])
    bare.root.update()
    assert count_widgets(bare.view) == before  # no se acumulan widgets


def test_thumbnail_survives_a_list_rebuild(bare):
    a = item(bare.tmp)
    bare.view.show_items([a])
    bare.view.set_thumbnail(a.key, Image.new("RGB", (100, 80), "blue"))
    bare.view.show_items([a])
    assert bare.view._cards[a.key]._image is not None


def test_columns_adapt_to_width(bare):
    bare.root.geometry("1200x700")
    bare.view.show_items([item(bare.tmp, f"{i}.png") for i in range(8)])
    bare.root.update()
    wide = bare.view._columns
    bare.root.geometry("500x700")
    bare.root.update()
    bare.root.update()
    assert wide >= 3 and bare.view._columns < wide


# ---------------------------------------------------------------- MainWindow
def test_first_run_shows_start_view_in_front_of_the_viewer(ui):
    ui.win.update()
    assert top_of(ui.win, ui.win._start_view, ui.win._image_panel) is ui.win._start_view
    pump(ui.win, lambda: ui.win._start_view._empty.winfo_manager() == "grid")


def test_without_start_controller_the_window_is_as_before(tmp_path, tk_gc_on_main_thread):
    settings = Settings(data_dir=tmp_path / "d", output_dir=tmp_path / "o", app_title=TITLE)
    design, files = build_controllers(settings)
    try:
        win = MainWindow(design, settings, files)
    except tk.TclError:
        pytest.skip("sin display: ejecuta con xvfb-run")
    try:
        assert win._start_view is None
        win.update()
    finally:
        win.exit_application()


def test_opening_an_image_brings_the_viewer_to_front_and_lists_the_file(ui):
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    assert top_of(ui.win, ui.win._start_view, ui.win._image_panel) is ui.win._image_panel
    pump(ui.win, lambda: [i.path for i in ui.start.items] == [src])


def test_only_one_viewer_exists_when_switching_views(ui):
    panels = lambda: [w for w in _walk(ui.win) if isinstance(w, ImagePanel)]
    assert len(panels()) == 1
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    for _ in range(5):
        ui.win._start_view.tkraise()
        ui.win.update()
        ui.win._image_panel.tkraise()
        ui.win.update()
    assert len(panels()) == 1 and panels()[0] is ui.win._image_panel


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def test_switching_views_does_not_create_widgets(ui):
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    pump(ui.win, lambda: ui.start.items)
    ui.win.update()
    before = count_widgets(ui.win)
    for _ in range(10):
        ui.win._start_view.tkraise()
        ui.win.update()
        ui.win._image_panel.tkraise()
        ui.win.update()
    assert count_widgets(ui.win) == before


def test_viewer_state_is_kept_while_the_start_view_is_raised(ui):
    src = png(ui.tmp / "src" / "a.png", size=(800, 600))
    ui.files.open_path(src)
    wait_open(ui)
    ui.win.update()
    zoom = ui.win._image_panel.viewport.zoom
    ui.win._start_view.tkraise()
    ui.win.update()
    ui.win._image_panel.tkraise()
    ui.win.update()
    assert ui.win._image_panel.viewport.zoom == zoom


def test_restart_shows_saved_recents_with_their_thumbnails(ui):
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    pump(ui.win, lambda: ui.start.items)
    ui.win.exit_application()
    design2, files2 = build_controllers(ui.settings)
    start2 = build_start_controller(ui.settings, files2)
    win2 = MainWindow(design2, ui.settings, files2, start2)
    design2.attach_view(win2)
    files2.attach_view(win2)
    try:
        pump(win2, lambda: path_key(src) in win2._start_view._cards)
        pump(win2, lambda: win2._start_view._cards[path_key(src)]._image is not None)
        assert top_of(win2, win2._start_view, win2._image_panel) is win2._start_view
    finally:
        win2.exit_application()


def test_clicking_a_recent_opens_it_with_the_existing_flow(ui):
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    pump(ui.win, lambda: ui.win._start_view._cards)
    other = png(ui.tmp / "src" / "b.png", seed=3)
    ui.files.open_path(other)
    pump(ui.win, lambda: ui.files.document is not None and ui.files.document.origin_path == other and not ui.design.is_busy)
    pump(ui.win, lambda: path_key(other) in ui.win._start_view._cards)
    ui.win._start_view._cards[path_key(src)].activate()
    pump(ui.win, lambda: ui.files.document.origin_path == src and not ui.design.is_busy)
    pump(ui.win, lambda: ui.start.items and ui.start.items[0].path == src)  # la reapertura sube a src al frente


def test_a_deleted_recent_is_shown_unavailable_without_breaking_the_screen(ui):
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    pump(ui.win, lambda: ui.start.items)
    src.unlink()
    ui.start.refresh()
    pump(ui.win, lambda: ui.start.items and not ui.start.items[0].available)
    pump(ui.win, lambda: ui.win._start_view._cards)
    ui.win._start_view._cards[path_key(src)].activate()  # no abre ni lanza
    ui.win.update()
    assert ui.files.recent_files is not None and path_key(src) in [path_key(e.path) for e in ui.files.recent_files.entries(include_missing=True)]


def test_exit_closes_the_start_controller(ui):
    ui.win.exit_application()
    assert ui.start._closed is True


# ---------------------------------------------------------------- distribución con la pantalla de inicio
def shown(widget) -> bool:
    return widget.winfo_manager() == "grid"


def test_start_screen_hides_inner_header_and_empty_status_bar(ui):
    ui.win.update()
    assert not shown(ui.win._header)
    assert not shown(ui.win._status_panel)  # sin contenedor vacío debajo


def test_window_title_menu_and_author_settings_are_kept(ui):
    ui.win.update()
    assert ui.win.title() == TITLE
    assert ui.win._menu is not None
    assert ui.settings.author  # los datos del autor siguen en la configuración
    texts = [w.cget("text") for w in _walk(ui.win._header) if isinstance(w, ctk.CTkLabel)]
    assert TITLE in texts and ui.settings.author in texts  # el encabezado existe, solo está oculto


def test_start_view_fills_the_central_space(ui):
    ui.win.geometry("1100x760")
    ui.win.update()
    ui.win.update()
    view = ui.win._start_view
    gap_bottom = ui.win.winfo_height() - (view.winfo_y() + view.winfo_height())
    assert 0 <= gap_bottom <= 40  # solo el margen
    assert view.winfo_y() <= 40  # empieza justo debajo del menú
    assert view.winfo_width() >= ui.win.winfo_width() - 48


def test_start_view_follows_window_resizes(ui):
    for geometry in ("1000x700", "1400x900", "900x650"):
        ui.win.geometry(geometry)
        ui.win.update()
        ui.win.update()
        view = ui.win._start_view
        assert ui.win.winfo_height() - (view.winfo_y() + view.winfo_height()) <= 40
        assert view.winfo_width() >= ui.win.winfo_width() - 48


def test_status_bar_returns_for_warnings_errors_and_work_in_progress(ui):
    ui.win.update()
    ui.win.show_status("aviso", StatusLevel.WARNING)
    ui.win.update()
    assert shown(ui.win._status_panel)
    ui.win.show_status("listo", StatusLevel.INFO)  # lo rutinario borra el aviso
    ui.win.update()
    assert not shown(ui.win._status_panel)
    ui.win.show_status("fallo", StatusLevel.ERROR)
    ui.win.set_busy(True)
    ui.win.update()
    assert shown(ui.win._status_panel)
    ui.win.show_status("ok", StatusLevel.SUCCESS)
    ui.win.update()
    assert shown(ui.win._status_panel)  # sigue ocupado
    ui.win.set_busy(False)
    ui.win.update()
    assert not shown(ui.win._status_panel)


def test_header_and_status_bar_return_with_the_viewer(ui):
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    ui.win.update()
    assert shown(ui.win._header) and shown(ui.win._status_panel)
    assert int(ui.win._image_panel.grid_info()["pady"]) == 8
    view_info = ui.win._start_view.grid_info()
    assert int(view_info["pady"]) == 8


def test_opening_from_the_start_screen_still_works_with_the_new_layout(ui):
    src = png(ui.tmp / "src" / "a.png")
    ui.files.open_path(src)
    wait_open(ui)
    pump(ui.win, lambda: ui.start.items)
    assert ui.files.document.origin_path == src
    assert top_of(ui.win, ui.win._start_view, ui.win._image_panel) is ui.win._image_panel


def test_without_start_controller_header_and_status_are_always_shown(tmp_path, tk_gc_on_main_thread):
    settings = Settings(data_dir=tmp_path / "d", output_dir=tmp_path / "o", app_title=TITLE)
    design, files = build_controllers(settings)
    try:
        win = MainWindow(design, settings, files)
    except tk.TclError:
        pytest.skip("sin display: ejecuta con xvfb-run")
    try:
        win.update()
        assert shown(win._header) and shown(win._status_panel)
    finally:
        win.exit_application()


# ---------------------------------------------------------------- botones 🏠 / ← y navegación
def open_doc(ui, name="a.png", seed=0):
    src = png(ui.tmp / "src" / name, seed=seed)
    ui.files.open_path(src)
    pump(ui.win, lambda: not ui.design.is_busy and ui.files.document is not None and ui.files.document.origin_path == src)
    ui.win.update()
    return src


def sharpen(ui):
    ui.design.sharpen()
    pump(ui.win, lambda: not ui.design.is_busy)


def front(ui):
    return top_of(ui.win, ui.win._start_view, ui.win._image_panel)


def test_nav_buttons_are_hidden_while_there_is_no_document(ui):
    ui.win.update()
    assert not shown(ui.win._nav_bar)
    assert not shown(ui.win._nav_bar.home_button) and not shown(ui.win._nav_bar.back_button)


def test_home_button_appears_in_the_editor_with_its_tooltip(ui):
    open_doc(ui)
    nav = ui.win._nav_bar
    assert shown(nav) and shown(nav.home_button) and not shown(nav.back_button)
    assert nav._tooltips[0].text == "Volver al inicio" and nav._tooltips[1].text == "Volver al documento"
    assert nav.home_button.cget("state") == "normal"


def settle_viewer(ui, ms=250):
    """Deja pasar el repintado diferido del visor (``_RESIZE_QUIET_MS``) tras un cambio de distribución."""
    deadline = time.time() + ms / 1000
    while time.time() < deadline or ui.win._image_panel._resize_job is not None:
        ui.win.update()
        time.sleep(0.01)
        if time.time() > deadline + 2:
            break


def go_home(ui):
    dialogs = []
    ui.win.ask_unsaved_changes = lambda name: dialogs.append(name) or "cancel"  # no debe llamarse
    ui.win._nav_bar.home_button.invoke()
    ui.win.update()
    settle_viewer(ui)
    return dialogs


def test_home_shows_start_view_and_keeps_the_document_untouched(ui):
    """Con el inicio delante, ``_sync_layout`` retira el encabezado y el visor (oculto detrás) recibe un
    área mayor: en modo AJUSTAR el modelo recalcula el zoom a los ~80 ms (``_RESIZE_QUIET_MS``); es el
    ajuste normal y no un cambio del documento. Lo que debe conservarse es el documento, el snapshot,
    la instancia del visor y el modo del visor; el zoom en modo manual se comprueba en la prueba
    siguiente y el de ajuste, al volver (``test_back_arrow_restores_the_fit_zoom``)."""
    open_doc(ui)
    sharpen(ui)
    snapshot, document, viewport = ui.win._snapshot, ui.files.document, ui.win._image_panel.viewport
    fit_mode = viewport.fit_mode
    saved_before = ui.files.has_unsaved_changes()
    dialogs = go_home(ui)
    assert front(ui) is ui.win._start_view
    assert ui.win._snapshot is snapshot and ui.files.document is document  # mismo documento, sin recargar
    assert ui.win._image_panel.viewport is viewport and viewport.fit_mode == fit_mode
    assert ui.files.has_unsaved_changes() is saved_before is True
    assert dialogs == [] and ui.answers.open is None
    assert not shown(ui.win._nav_bar.home_button) and shown(ui.win._nav_bar.back_button)
    assert not shown(ui.win._header)  # con el inicio delante se conserva el diseño de v15


def test_home_keeps_a_manual_zoom_exactly(ui):
    open_doc(ui)
    viewport = ui.win._image_panel.viewport
    viewport.set_zoom(2.0)
    ui.win._image_panel.redraw()
    ui.win.update()
    assert not viewport.fit_mode
    zoom = viewport.zoom
    go_home(ui)
    assert front(ui) is ui.win._start_view
    assert ui.win._image_panel.viewport is viewport and not viewport.fit_mode
    assert viewport.zoom == zoom  # en zoom manual el cambio de área no toca el zoom


def test_back_arrow_restores_the_fit_zoom(ui):
    open_doc(ui)
    viewport = ui.win._image_panel.viewport
    assert viewport.fit_mode
    zoom = viewport.zoom
    go_home(ui)
    ui.win._nav_bar.back_button.invoke()
    ui.win.update()
    settle_viewer(ui)
    assert front(ui) is ui.win._image_panel and ui.win._image_panel.viewport is viewport
    assert viewport.fit_mode and viewport.zoom == pytest.approx(zoom)  # mismo área, mismo ajuste


def test_back_arrow_returns_to_the_same_document_and_state(ui):
    open_doc(ui)
    sharpen(ui)
    snapshot, viewport = ui.win._snapshot, ui.win._image_panel.viewport
    operations = ui.files._service.current_snapshot().operations
    ui.win._nav_bar.home_button.invoke()
    ui.win.update()
    ui.win._nav_bar.back_button.invoke()
    ui.win.update()
    assert front(ui) is ui.win._image_panel
    assert ui.win._snapshot is snapshot and ui.win._image_panel.viewport is viewport
    assert ui.files._service.current_snapshot().operations == operations
    assert ui.files.has_unsaved_changes()
    assert shown(ui.win._nav_bar.home_button) and not shown(ui.win._nav_bar.back_button)
    assert shown(ui.win._header)


def test_back_arrow_does_not_save_ask_or_reload(ui, monkeypatch):
    open_doc(ui)
    sharpen(ui)
    calls = []
    monkeypatch.setattr(ui.files._service, "open", lambda *a, **k: calls.append("open"))
    monkeypatch.setattr(ui.files._service, "write", lambda *a, **k: calls.append("write"))
    monkeypatch.setattr(main_window, "ask_unsaved_changes", lambda *a, **k: calls.append("ask") or "cancel")
    monkeypatch.setattr(main_window, "ask_save_path", lambda *a, **k: calls.append("save-dialog"))
    ui.win.show_start()
    ui.win.show_editor()
    ui.win.update()
    assert calls == []


def test_toggling_repeatedly_keeps_one_viewer_and_the_same_state(ui):
    open_doc(ui)
    sharpen(ui)
    panel, start, snapshot = ui.win._image_panel, ui.win._start_view, ui.win._snapshot
    count = count_widgets(ui.win)
    for _ in range(15):
        ui.win._nav_bar.home_button.invoke()
        ui.win.update()
        ui.win._nav_bar.back_button.invoke()
        ui.win.update()
    assert ui.win._image_panel is panel and ui.win._start_view is start and ui.win._snapshot is snapshot
    assert len([w for w in _walk(ui.win) if isinstance(w, ImagePanel)]) == 1
    assert len([w for w in _walk(ui.win) if isinstance(w, StartView)]) == 1
    assert count_widgets(ui.win) == count
    assert ui.files.has_unsaved_changes()


def test_recents_and_thumbnails_stay_available_while_the_document_is_open(ui):
    src = open_doc(ui)
    ui.win.show_start()
    pump(ui.win, lambda: path_key(src) in ui.win._start_view._cards)
    pump(ui.win, lambda: ui.win._start_view._cards[path_key(src)]._image is not None)


def test_opening_another_image_from_start_without_changes_replaces_the_document(ui, monkeypatch):
    first = open_doc(ui)
    asked = []
    monkeypatch.setattr(main_window, "ask_unsaved_changes", lambda *a, **k: asked.append(1) or "cancel")
    ui.win.show_start()
    second = png(ui.tmp / "src" / "b.png", seed=4)
    ui.files.open_path(second)
    pump(ui.win, lambda: not ui.design.is_busy and ui.files.document.origin_path == second)
    ui.win.update()
    assert asked == [] and front(ui) is ui.win._image_panel


def test_pending_changes_cancel_stays_on_start_and_keeps_the_document(ui, monkeypatch):
    first = open_doc(ui)
    sharpen(ui)
    monkeypatch.setattr(main_window, "ask_unsaved_changes", lambda *a, **k: "cancel")
    ui.win.show_start()
    snapshot = ui.win._snapshot
    ui.files.open_path(png(ui.tmp / "src" / "b.png", seed=4))
    ui.win.update()
    assert front(ui) is ui.win._start_view and ui.win._snapshot is snapshot
    assert ui.files.document.origin_path == first and ui.files.has_unsaved_changes()
    assert shown(ui.win._nav_bar.back_button)  # el documento sigue disponible


def test_pending_changes_discard_opens_the_new_image(ui, monkeypatch):
    open_doc(ui)
    sharpen(ui)
    monkeypatch.setattr(main_window, "ask_unsaved_changes", lambda *a, **k: "discard")
    ui.win.show_start()
    second = png(ui.tmp / "src" / "b.png", seed=4)
    ui.files.open_path(second)
    pump(ui.win, lambda: not ui.design.is_busy and ui.files.document.origin_path == second)
    ui.win.update()
    assert front(ui) is ui.win._image_panel and not ui.files.has_unsaved_changes()


def test_failed_open_from_start_keeps_the_document_and_the_start_view(ui, monkeypatch):
    first = open_doc(ui)
    sharpen(ui)
    monkeypatch.setattr(main_window, "ask_unsaved_changes", lambda *a, **k: "discard")
    ui.win.show_start()
    bad = ui.tmp / "src" / "rota.png"
    bad.write_bytes(b"no es una imagen")
    snapshot = ui.win._snapshot
    ui.files.open_path(bad)
    pump(ui.win, lambda: not ui.design.is_busy)
    ui.win.update()
    assert front(ui) is ui.win._start_view and ui.win._snapshot is snapshot
    assert ui.files.document.origin_path == first
    assert shown(ui.win._status_panel)  # el error se ve en la barra de estado
    ui.win.show_editor()
    assert front(ui) is ui.win._image_panel


def test_selecting_the_open_file_from_recents_returns_to_the_editor(ui, monkeypatch):
    src = open_doc(ui)
    sharpen(ui)
    asked = []
    monkeypatch.setattr(main_window, "ask_unsaved_changes", lambda *a, **k: asked.append(1) or "cancel")
    ui.win.show_start()
    pump(ui.win, lambda: path_key(src) in ui.win._start_view._cards)
    snapshot = ui.win._snapshot
    ui.win._start_view._cards[path_key(src)].activate()
    ui.win.update()
    assert asked == [] and front(ui) is ui.win._image_panel
    assert ui.win._snapshot is snapshot and ui.files.has_unsaved_changes()


def test_open_button_of_the_start_view_uses_the_protected_flow(ui, monkeypatch):
    open_doc(ui)
    sharpen(ui)
    asked = []
    monkeypatch.setattr(main_window, "ask_unsaved_changes", lambda *a, **k: asked.append(1) or "cancel")
    ui.answers.open = str(png(ui.tmp / "src" / "c.png", seed=7))
    ui.win.show_start()
    ui.start.open_dialog()
    ui.win.update()
    assert asked == [1] and front(ui) is ui.win._start_view


def test_a_tool_from_the_menu_brings_the_editor_forward(ui):
    open_doc(ui)
    ui.win.show_start()
    ui.win.update()
    index = ui.win._menu.tools_menu.index("Dar nitidez")
    ui.win._menu.tools_menu.invoke(index)
    pump(ui.win, lambda: not ui.design.is_busy)
    ui.win.update()
    assert front(ui) is ui.win._image_panel and ui.files.has_unsaved_changes()


def test_navigation_is_not_offered_while_a_task_is_running(ui):
    open_doc(ui)
    ui.design.run_task(start="x", work=lambda: time.sleep(0.3), on_success=lambda r: None, error="e")
    ui.win.update()
    assert ui.win._nav_bar.home_button.cget("state") == "disabled"
    pump(ui.win, lambda: not ui.design.is_busy)
    assert ui.win._nav_bar.home_button.cget("state") == "normal"


def test_tooltip_shows_and_hides(ui):
    open_doc(ui)
    tip = ui.win._nav_bar._tooltips[0]
    tip.show()
    assert tip.visible
    tip._hide()
    assert not tip.visible


def test_the_navigation_buttons_are_not_part_of_the_recents(ui):
    src = open_doc(ui)
    ui.win.show_start()
    pump(ui.win, lambda: ui.win._start_view._cards)
    assert [e.path for e in ui.files.recent_files.entries()] == [src]
