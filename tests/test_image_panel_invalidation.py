"""tests/test_image_panel_invalidation.py

Responsabilidad:
    - Pruebas (D1) de ``ImagePanel.invalidate_image``: cuando los píxeles de la imagen mostrada
      cambian EN SITIO, el aviso hace que el panel presente los píxeles nuevos (a zoom 100 % y a
      zoom reducido), agrupa las ráfagas en un único repintado, no programa trabajo si el aviso no
      tiene efecto y sobrevive a la destrucción del panel con un repintado pendiente.
    - Se comprueban los píxeles que el panel entrega a Tk (``panel._shown.image``) y que el
      ``PhotoImage`` se haya renovado, no solo que se llamó a una función.

No conoce:
    - Diálogos ni la ventana principal.

Notas:
    - Necesitan display (como las demás pruebas del visor). Solo se omiten si el error de Tk DICE que no hay pantalla
      (``is_missing_display``: «no display name», «couldn't connect to display»…; ``xvfb-run pytest``). En Windows un
      ``TclError`` es un FALLO con diagnóstico (etapa, versiones, historial, callbacks ``after`` pendientes).
    - La lógica de invalidación en sí (niveles reducidos, regiones, bordes) se prueba sin ventana en
      ``tests/test_viewport_invalidation.py``.
    - ``test_redraw_and_show_with_the_same_instance_...`` CARACTERIZA el comportamiento previo: sin
      avisar, esas llamadas no releen píxeles cambiados en sitio (es el motivo del contrato).
"""
import os
import sys
import time
import tkinter as tk
from types import SimpleNamespace

import customtkinter as ctk
import numpy as np
import pytest
from PIL import Image

from gui.panels.image_panel import ImagePanel

RED, BLUE = (255, 0, 0, 255), (0, 0, 255, 255)
BOX = (1400, 900, 1700, 1100)  # centro de la imagen de 3000×2000
POINT = (1500, 1000)


def pump(root, seconds=0.3):
    end = time.time() + seconds
    while time.time() < end:
        root.update()
        time.sleep(0.01)


# --- Infraestructura Tk: cada fallo se clasifica; solo la evidencia EXPLÍCITA de «sin display» se omite --
_NO_DISPLAY_MARKERS = ("no display name", "couldn't connect to display", "can't connect to display")
_ALREADY_DESTROYED = "application has been destroyed"  # mensaje de Tcl al invocar comandos de una ventana ya destruida
_LOG_LIMIT = 40
_LOG = []  # (hora, evento, detalle) de las ventanas creadas/destruidas; acotado a _LOG_LIMIT; se vuelca al fallar


def log(event, detail=""):
    _LOG.append((round(time.time() % 10000, 3), event, detail))
    del _LOG[:-_LOG_LIMIT]


def is_missing_display(exc, platform=None):
    """True solo si el mensaje del error de Tk dice explícitamente que no hay (o no se alcanza) el display.

    La plataforma es contexto: en Windows nunca se omite. Que falten ``DISPLAY``/``WAYLAND_DISPLAY`` NO basta:
    otro ``TclError`` (``init.tcl``, ``invalid command name``…) es un fallo real aunque no haya variables.
    """
    platform = sys.platform if platform is None else platform
    if platform.startswith("win"):
        return False
    return any(marker in str(exc).lower() for marker in _NO_DISPLAY_MARKERS)


def pending_after(root):
    """Callbacks ``after`` pendientes (id, script). SOLO LECTURA (``after info``): no cancela ni ejecuta nada.

    Seguro con la ventana ya destruida: devuelve el motivo en vez de lanzar.
    """
    try:
        ids = root.tk.call("after", "info")
        found = []
        for ident in ids:
            info = root.tk.call("after", "info", ident)
            found.append((str(ident), str(info[0]) if info else "?"))
        return found
    except Exception as err:  # noqa: BLE001 - es diagnóstico: el motivo se muestra, no se propaga
        return [("?", f"no se pudo leer ({type(err).__name__}: {err})")]


def window_context(root):
    """Estado de la ventana para el diagnóstico (solo lectura; tolera una ventana destruida o ausente)."""
    if root is None:
        return "ventana: (aún no creada)"
    try:
        return f"ventana: {root} existe={root.winfo_exists()} geometría={root.winfo_geometry()}"
    except Exception as err:  # noqa: BLE001
        return f"ventana: {type(root).__name__} no consultable ({type(err).__name__}: {err})"


def diagnostic(stage, exc, root=None):
    """Texto para diagnosticar un fallo de Tk: etapa, error ORIGINAL, versiones, ventana e historial.

    No crea ventanas ni intérpretes Tcl y no cambia el estado global de Tk (solo lee).
    """
    lines = [
        f"Fallo de infraestructura Tk en la etapa «{stage}»: {type(exc).__name__}: {exc}",
        f"  python={sys.version.split()[0]} plataforma={sys.platform} tk={tk.TkVersion} tcl={tk.TclVersion} "
        f"customtkinter={getattr(ctk, '__version__', '?')}",
        f"  DISPLAY={os.environ.get('DISPLAY')!r} tk._default_root={getattr(tk, '_default_root', None)!r}",
        f"  {window_context(root)}",
        "  historial reciente (hora, evento, detalle):",
    ]
    lines += [f"    {t} {e} {d}" for t, e, d in _LOG[-15:]] or ["    (vacío)"]
    return "\n".join(lines)


def fail_with(stage, exc, root=None):
    """Falla la prueba con el diagnóstico y encadena el error original (``__cause__``)."""
    raise pytest.fail.Exception(diagnostic(stage, exc, root), pytrace=True) from exc


def make_env():
    try:
        root = ctk.CTk()
    except tk.TclError as exc:
        if is_missing_display(exc):
            pytest.skip(f"sin display ({exc}): ejecuta con xvfb-run")
        fail_with("crear ctk.CTk()", exc)
    log("CTk creada", repr(str(root)))
    try:
        root.geometry("1000x700+0+0")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)
        panel = ImagePanel(root)
        panel.grid(row=0, column=0, sticky="nsew", padx=16, pady=8)
        pump(root)
    except tk.TclError as exc:
        text = diagnostic("crear ImagePanel / asentar la ventana", exc, root)
        try:  # no dejar viva una ventana a medias para las pruebas siguientes (solo en esta ruta de fallo)
            root.destroy()
            log("ventana a medias destruida tras el fallo")
            text += "\n  limpieza: la ventana a medias se destruyó correctamente"
        except tk.TclError as cleanup:
            log("no se pudo destruir la ventana a medias", str(cleanup))
            text += (f"\n  ERROR SECUNDARIO al destruir la ventana a medias (el error original es el de arriba): "
                     f"{type(cleanup).__name__}: {cleanup}")
        raise pytest.fail.Exception(text, pytrace=True) from exc
    log("ImagePanel creado")
    return SimpleNamespace(root=root, panel=panel, errors=errors)


def destroy_env(e):
    """Destruye la ventana solo si sigue existiendo."""
    log("destruir ventana", f"after pendientes={pending_after(e.root)}")

    # tkinter puede dejar root.tk en None después de destruir la ventana.
    if getattr(e.root, "tk", None) is None:
        log("ventana ya destruida")
        return

    try:
        if not e.root.winfo_exists():
            log("ventana ya destruida")
            return

        e.root.destroy()

    except tk.TclError as exc:
        if _ALREADY_DESTROYED not in str(exc).lower():
            fail_with("destruir la ventana", exc, e.root)

    log("ventana destruida")


@pytest.fixture
def env():
    e = make_env()
    yield e
    destroy_env(e)
    assert e.errors == []


@pytest.fixture
def big(env):
    """Imagen roja de 3000×2000 mostrada y asentada (a zoom de ajuste se dibuja desde un nivel reducido)."""
    env.image = Image.new("RGBA", (3000, 2000), RED)
    env.panel.show(env.image)
    pump(env.root, 0.2)
    return env


def shown_pixel(panel, point=POINT):
    """Píxel PRESENTADO (el que el panel entregó a Tk) correspondiente a un punto de la imagen."""
    view = panel._shown
    vx, vy = panel.viewport.image_to_viewport(*point)
    x = min(max(int(vx - view.x), 0), view.image.width - 1)
    y = min(max(int(vy - view.y), 0), view.image.height - 1)
    return view.image.getpixel((x, y))


def edit(env, color=BLUE, box=BOX):
    env.image.paste(color, box)


# ---------------------------------------------------------------- 1 y 2. misma instancia, zoom 100 % y reducido
def test_redraw_and_show_with_the_same_instance_do_not_reread_pixels_changed_in_place(big):
    panel = big.panel
    assert shown_pixel(panel) == RED
    edit(big)
    panel.redraw()
    pump(big.root, 0.1)
    assert shown_pixel(panel) == RED  # comportamiento previo, documentado
    panel.show(big.image, keep_view=True)
    pump(big.root, 0.1)
    assert shown_pixel(panel) == RED


def test_invalidate_image_shows_the_edited_pixels_at_reduced_zoom(big):
    panel = big.panel
    assert panel.viewport.zoom < 0.5 and shown_pixel(panel) == RED  # se dibuja desde un nivel reducido
    before_photo = panel._photo
    edit(big)
    assert panel.invalidate_image(BOX, image=big.image) is True
    pump(big.root, 0.2)
    assert shown_pixel(panel) == BLUE
    assert panel._photo is not before_photo  # y el PhotoImage se renovó


def test_invalidate_image_shows_the_edited_pixels_at_100_percent(big):
    panel = big.panel
    panel.actual_size()
    pump(big.root, 0.2)
    assert shown_pixel(panel) == RED
    edit(big)
    assert panel.invalidate_image(BOX) is True
    pump(big.root, 0.2)
    assert shown_pixel(panel) == BLUE


def test_a_global_invalidation_repaints_a_fully_changed_image(big):
    panel = big.panel
    big.image.paste(BLUE, (0, 0, 3000, 2000))
    assert panel.invalidate_image() is True
    pump(big.root, 0.2)
    assert shown_pixel(panel) == BLUE and shown_pixel(panel, (10, 10)) == BLUE


# ------------------------------------------------------------------------------ 3. niveles reducidos
def test_the_reduced_levels_of_the_panel_are_updated(big):
    panel = big.panel
    edit(big)
    panel.invalidate_image(BOX)
    pump(big.root, 0.2)
    renderer = panel._renderer
    assert len(renderer.level_factors) > 1
    for factor in renderer.level_factors:
        if factor > 1:
            assert np.array_equal(np.asarray(renderer._levels[factor]), np.asarray(big.image.reduce(factor)))


def test_the_edit_survives_zooming_and_panning_after_invalidation(big):
    panel = big.panel
    edit(big)
    panel.invalidate_image(BOX)
    pump(big.root, 0.2)
    panel.zoom_in()
    pump(big.root, 0.2)
    assert shown_pixel(panel) == BLUE
    panel.actual_size()
    pump(big.root, 0.2)
    assert shown_pixel(panel) == BLUE
    panel.fit_to_window()
    pump(big.root, 0.2)
    assert shown_pixel(panel) == BLUE


# --------------------------------------------------------- 7. ráfagas: un solo repintado pendiente y un solo render
def test_a_burst_of_invalidations_schedules_one_callback_and_renders_once(big, monkeypatch):
    panel = big.panel
    renders = []
    real = panel._renderer.render
    monkeypatch.setattr(panel._renderer, "render", lambda model: (renders.append(1), real(model))[1])
    jobs = set()
    for i in range(30):
        big.image.paste(BLUE, (1400 + i, 900, 1401 + i, 1100))
        assert panel.invalidate_image((1400 + i, 900, 1401 + i, 1100)) is True
        jobs.add(panel._frame_job)
    assert len(jobs) == 1 and None not in jobs  # un único ``after`` pendiente
    assert renders == []  # nada se renderizó todavía
    pump(big.root, 0.3)
    assert len(renders) == 1 and panel._frame_job is None
    assert shown_pixel(panel, (1415, 1000)) == BLUE


# ---------------------------------------------------------------------------- 8. sin cambios efectivos
def test_invalidations_without_effect_schedule_nothing(big, monkeypatch):
    panel = big.panel
    renders = []
    real = panel._renderer.render
    monkeypatch.setattr(panel._renderer, "render", lambda model: (renders.append(1), real(model))[1])
    other = Image.new("RGBA", (3000, 2000), RED)
    for region, image in (((10, 10, 10, 50), None), ((-9, -9, 0, 0), None), ((3000, 2000, 3100, 2100), None), ((10, 10, 50, 50), other)):
        assert panel.invalidate_image(region, image=image) is False
        assert panel._frame_job is None
    pump(big.root, 0.2)
    assert renders == []


def test_invalidating_without_an_image_or_after_destroy_does_nothing(env):
    panel = env.panel
    assert panel.invalidate_image() is False and panel.invalidate_image((0, 0, 5, 5)) is False
    assert panel._frame_job is None


def test_a_malformed_region_raises_and_schedules_nothing(big):
    with pytest.raises(ValueError):
        big.panel.invalidate_image((1, 2, 3))
    assert big.panel._frame_job is None


# --------------------------------------------------------------------- 9. compatibilidad con show / set_image
def test_show_with_a_new_image_after_invalidations_works_and_keeps_the_view(big):
    panel = big.panel
    edit(big)
    panel.invalidate_image(BOX)
    other = Image.new("RGBA", (3000, 2000), (0, 255, 0, 255))
    panel.show(other, keep_view=True)  # la API existente sigue funcionando
    pump(big.root, 0.2)
    assert shown_pixel(panel) == (0, 255, 0, 255)
    assert panel.invalidate_image((0, 0, 9, 9), image=big.image) is False  # aviso tardío de la imagen anterior
    assert panel._frame_job is None


def test_show_then_invalidate_on_a_different_sized_image(big):
    small = Image.new("RGBA", (400, 300), RED)
    big.panel.show(small)
    pump(big.root, 0.2)
    small.paste(BLUE, (100, 100, 300, 200))
    assert big.panel.invalidate_image((100, 100, 300, 200), image=small)
    pump(big.root, 0.2)
    assert shown_pixel(big.panel, (200, 150)) == BLUE


# ------------------------------------------------------------------ 10. destrucción con un render pendiente
def test_destroying_the_panel_with_a_pending_invalidation_is_safe(big):
    panel = big.panel
    edit(big)
    assert panel.invalidate_image(BOX) is True
    assert panel._frame_job is not None  # repintado pendiente
    panel.destroy()
    pump(big.root, 0.2)  # el callback ya cancelado no debe lanzar nada (el fixture comprueba ``errors == []``)
    assert panel.invalidate_image(BOX) is False and panel.invalidate_image() is False


def test_destroying_the_whole_window_with_a_pending_invalidation_is_safe(big):
    edit(big)
    big.panel.invalidate_image(BOX)
    big.root.destroy()
    assert big.panel.invalidate_image() is False


# --- La propia infraestructura: cada skip debe ser un entorno sin display; el resto, un fallo -------
@pytest.mark.parametrize("platform, message, expected", [
    # Linux sin DISPLAY: solo la evidencia explícita en el mensaje omite
    ("linux", "Can't find a usable init.tcl in the following directories", False),
    ("linux", 'invalid command name "123update"', False),
    ("linux", "otro error cualquiera", False),
    ("linux", "no display name and no $DISPLAY environment variable", True),
    ("linux", 'couldn\'t connect to display ":99"', True),
    ("linux", "can't connect to display", True),
    ("linux", "COULDN'T CONNECT TO DISPLAY", True),  # sin distinguir mayúsculas
    # Windows: nunca, ni con el texto explícito
    ("win32", "otro error cualquiera", False),
    ("win32", 'invalid command name "123update"', False),
    ("win32", "no display name and no $DISPLAY environment variable", False),
    ("win32", 'couldn\'t connect to display ":0"', False),
    # macOS: mismo criterio de evidencia explícita
    ("darwin", "otro error cualquiera", False),
    ("darwin", "Can't find a usable init.tcl", False),
    ("darwin", "no display name and no $DISPLAY environment variable", True),
])
def test_only_explicit_evidence_of_a_missing_display_is_skippable(platform, message, expected):
    assert is_missing_display(tk.TclError(message), platform=platform) is expected


def outcome(fn):
    """('skip'|'fail'|'ok', texto). Un skip inesperado debe verse como tal, no omitir la propia prueba."""
    try:
        fn()
    except pytest.skip.Exception as exc:
        return "skip", str(exc)
    except pytest.fail.Exception as exc:
        return "fail", str(exc)
    return "ok", ""


def broken_ctk(message):
    def factory():
        raise tk.TclError(message)
    return factory


@pytest.mark.parametrize("platform, display, message, expected", [
    ("linux", None, "Can't find a usable init.tcl", "fail"),  # Linux SIN DISPLAY + init.tcl
    ("linux", None, 'invalid command name "123update"', "fail"),  # Linux SIN DISPLAY + invalid command name
    ("linux", None, "no display name and no $DISPLAY environment variable", "skip"),
    ("linux", ":99", 'couldn\'t connect to display ":99"', "skip"),  # con DISPLAY pero servidor no disponible
    ("linux", ":0", "Can't find a usable init.tcl", "fail"),
    ("win32", None, "no display name and no $DISPLAY environment variable", "fail"),
    ("win32", ":0", "cualquier TclError", "fail"),
    ("darwin", None, "otro error", "fail"),
    ("darwin", None, 'couldn\'t connect to display ":0"', "skip"),
])
def test_make_env_skips_only_for_a_missing_display(monkeypatch, platform, display, message, expected):
    monkeypatch.setattr(ctk, "CTk", broken_ctk(message))
    monkeypatch.setattr(sys, "platform", platform)
    if display is None:
        monkeypatch.delenv("DISPLAY", raising=False)
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    else:
        monkeypatch.setenv("DISPLAY", display)
    kind, text = outcome(make_env)
    assert kind == expected
    if expected == "fail":  # el diagnóstico conserva el error original y el contexto
        assert "crear ctk.CTk()" in text and message in text
        assert "python=" in text and "tk=" in text and "tcl=" in text and "historial reciente" in text
        assert "aún no creada" in text
    else:
        assert "sin display" in text and message in text


def test_a_failure_creating_the_panel_is_reported_with_its_stage_and_the_half_built_window_is_destroyed(monkeypatch):
    class FakeRoot:
        destroyed = 0

        def geometry(self, *_):
            pass

        def columnconfigure(self, *_, **__):
            pass

        rowconfigure = columnconfigure

        def destroy(self):
            FakeRoot.destroyed += 1

    def broken_panel(*_a, **_k):
        raise tk.TclError("fallo al crear el panel")

    monkeypatch.setattr(ctk, "CTk", FakeRoot)
    monkeypatch.setitem(globals(), "ImagePanel", broken_panel)
    with pytest.raises(pytest.fail.Exception) as info:
        make_env()
    text = str(info.value)
    assert "crear ImagePanel" in text and "fallo al crear el panel" in text
    assert isinstance(info.value.__cause__, tk.TclError) and str(info.value.__cause__) == "fallo al crear el panel"
    assert FakeRoot.destroyed == 1 and "se destruyó correctamente" in text


def test_a_failed_cleanup_of_the_half_built_window_is_reported_besides_the_original_error(monkeypatch):
    class FakeRoot:
        def geometry(self, *_):
            pass

        def columnconfigure(self, *_, **__):
            pass

        rowconfigure = columnconfigure

        def destroy(self):
            raise tk.TclError("fallo secundario al destruir")

    def broken_panel(*_a, **_k):
        raise tk.TclError("fallo original al crear el panel")

    monkeypatch.setattr(ctk, "CTk", FakeRoot)
    monkeypatch.setitem(globals(), "ImagePanel", broken_panel)
    with pytest.raises(pytest.fail.Exception) as info:
        make_env()
    text = str(info.value)
    assert "crear ImagePanel" in text and "fallo original al crear el panel" in text
    assert "ERROR SECUNDARIO" in text and "fallo secundario al destruir" in text
    assert text.index("fallo original al crear el panel") < text.index("fallo secundario al destruir")  # el original va primero
    assert isinstance(info.value.__cause__, tk.TclError)
    assert str(info.value.__cause__) == "fallo original al crear el panel"  # la causa sigue siendo el original
    assert any(event == "no se pudo destruir la ventana a medias" for _t, event, _d in _LOG)

    class OtherFailure(FakeRoot):  # un error que no es TclError en la limpieza no se oculta ni se traga
        def destroy(self):
            raise RuntimeError("error inesperado en la limpieza")

    monkeypatch.setattr(ctk, "CTk", OtherFailure)
    with pytest.raises(RuntimeError, match="error inesperado en la limpieza"):
        make_env()


class FakeTcl:
    """Intérprete Tcl falso: registra las llamadas y puede simular una ventana destruida."""

    def __init__(self, pending=(), destroyed=False):
        self.calls, self.pending, self.destroyed = [], dict(pending), destroyed

    def call(self, *args):
        self.calls.append(args)
        if self.destroyed:
            raise tk.TclError(f'can\'t invoke "{args[0]}" command: application has been destroyed')
        if args[:2] == ("after", "info"):
            return tuple(self.pending) if len(args) == 2 else (self.pending[args[2]], "timer")
        if args[:2] == ("winfo", "exists"):
            return 1
        raise AssertionError(f"llamada no permitida en el diagnóstico: {args}")


def fake_window(tcl, destroy=None):
    """Ventana simulada con el contrato que usan ``destroy_env`` y el diagnóstico: ``tk``, ``destroy`` y
    ``winfo_exists``/``winfo_geometry`` (que, como en Tk, lanzan ``TclError`` si el intérprete está destruido)."""
    return SimpleNamespace(
        tk=tcl,
        destroy=destroy or (lambda: None),
        winfo_exists=lambda: tcl.call("winfo", "exists", "."),
        winfo_geometry=lambda: "1x1+0+0",
    )


def test_pending_after_only_reads_and_survives_a_destroyed_window():
    tcl = FakeTcl({"after#1": "update", "after#2": "check_dpi_scaling"})
    assert pending_after(SimpleNamespace(tk=tcl)) == [("after#1", "update"), ("after#2", "check_dpi_scaling")]
    assert all(call[:2] == ("after", "info") for call in tcl.calls)  # nunca cancel/idle/after <ms>
    assert tcl.pending == {"after#1": "update", "after#2": "check_dpi_scaling"}  # nada se modificó

    gone = pending_after(SimpleNamespace(tk=FakeTcl(destroyed=True)))
    assert len(gone) == 1 and "no se pudo leer" in gone[0][1]
    assert "no se pudo leer" in pending_after(SimpleNamespace())[0][1]  # ni siquiera tiene ``tk``


def test_the_diagnostic_is_safe_with_a_destroyed_window_and_does_not_create_or_change_anything(monkeypatch):
    def forbidden(*_a, **_k):
        raise AssertionError("el diagnóstico no debe crear intérpretes Tcl ni ventanas")

    monkeypatch.setattr(tk, "Tcl", forbidden, raising=False)
    monkeypatch.setattr(tk, "Tk", forbidden, raising=False)
    monkeypatch.setattr(ctk, "CTk", forbidden)
    before = getattr(tk, "_default_root", None)

    class Destroyed:
        def winfo_exists(self):
            raise tk.TclError("application has been destroyed")

    text = diagnostic("etapa de prueba", tk.TclError("error original"), Destroyed())
    assert "etapa de prueba" in text and "error original" in text and "no consultable" in text
    assert "aún no creada" in diagnostic("x", tk.TclError("e"), None)
    assert getattr(tk, "_default_root", None) is before


def test_the_history_is_bounded():
    saved = list(_LOG)
    try:
        for i in range(_LOG_LIMIT * 5):
            log("evento", i)
        assert len(_LOG) == _LOG_LIMIT and _LOG[-1][2] == _LOG_LIMIT * 5 - 1  # conserva lo más reciente
    finally:
        _LOG[:] = saved


def test_destroying_an_already_destroyed_window_is_fine_but_other_errors_are_not():
    def raising(message, pending=None):
        def destroy():
            raise tk.TclError(message)
        return SimpleNamespace(root=fake_window(FakeTcl(), destroy))  # ventana viva cuya destrucción falla

    gone = 'can\'t invoke "destroy" command: application has been destroyed'
    assert outcome(lambda: destroy_env(raising(gone)))[0] == "ok"
    for message in ("error inesperado al destruir", 'bad window path name ".!ctkframe"',
                    'invalid command name "123update"', "otro fallo"):
        kind, text = outcome(lambda m=message: destroy_env(raising(m)))
        assert kind == "fail" and "destruir la ventana" in text and message in text


def test_a_destruction_failure_keeps_the_original_error_as_the_cause():
    def destroy():
        raise tk.TclError("fallo real al destruir")

    with pytest.raises(pytest.fail.Exception) as info:
        destroy_env(SimpleNamespace(root=fake_window(FakeTcl(), destroy)))
    assert isinstance(info.value.__cause__, tk.TclError) and str(info.value.__cause__) == "fallo real al destruir"


# --- D2: la destrucción del panel no se interrumpe por un TclError al cancelar callbacks pendientes ----
# Sin ventana real: ``after_cancel`` y ``CTkFrame.destroy`` quedan controlados por la prueba (el contrato es
# el de ``ImagePanel.destroy``, no el de Tk). Un ``TclError`` es lo que Tcl lanza si el intérprete ya no existe.
RESIZE_JOB, FRAME_JOB = "after#resize", "after#frame"


@pytest.fixture
def bare_panel(monkeypatch):
    """``ImagePanel`` sin construir (sin ventana), con los dos callbacks pendientes y un registro de llamadas."""
    calls = SimpleNamespace(cancelled=[], frame_destroyed=0, fail={})

    def after_cancel(_self, job):
        calls.cancelled.append(job)
        if job in calls.fail:
            raise calls.fail[job]

    def frame_destroy(_self):
        calls.frame_destroyed += 1

    monkeypatch.setattr(ImagePanel, "after_cancel", after_cancel, raising=False)
    monkeypatch.setattr(ctk.CTkFrame, "destroy", frame_destroy, raising=False)
    panel = object.__new__(ImagePanel)
    panel._destroyed = False
    panel._resize_job, panel._frame_job = RESIZE_JOB, FRAME_JOB
    panel._pan, panel._shown, panel._photo = object(), object(), object()
    return SimpleNamespace(panel=panel, calls=calls)


def assert_fully_destroyed(b):
    panel = b.panel
    assert panel._destroyed is True
    assert panel._resize_job is None and panel._frame_job is None  # ningún identificador viejo queda guardado
    assert panel._pan is None and panel._shown is None and panel._photo is None
    assert b.calls.frame_destroyed == 1  # ``super().destroy()`` se ejecutó


def test_destroy_cancels_both_pending_callbacks_in_the_normal_case(bare_panel):
    bare_panel.panel.destroy()
    assert bare_panel.calls.cancelled == [RESIZE_JOB, FRAME_JOB]
    assert_fully_destroyed(bare_panel)


def test_destroy_without_pending_callbacks_cancels_nothing_and_can_be_repeated_safely(bare_panel):
    bare_panel.panel._resize_job = bare_panel.panel._frame_job = None
    bare_panel.panel.destroy()
    bare_panel.panel.destroy()
    assert bare_panel.calls.cancelled == []
    assert bare_panel.panel._destroyed is True and bare_panel.calls.frame_destroyed == 2


@pytest.mark.parametrize("failing", [
    pytest.param((RESIZE_JOB,), id="falla_el_resize"),
    pytest.param((FRAME_JOB,), id="falla_el_frame"),
    pytest.param((RESIZE_JOB, FRAME_JOB), id="fallan_ambos"),
])
def test_destroy_survives_a_tcl_error_when_cancelling_pending_callbacks(bare_panel, failing):
    for job in failing:
        bare_panel.calls.fail[job] = tk.TclError("can't invoke \"after\" command: application has been destroyed")
    bare_panel.panel.destroy()  # no debe propagar el TclError
    assert bare_panel.calls.cancelled == [RESIZE_JOB, FRAME_JOB]  # se intentó cancelar cada uno, también tras un fallo
    assert_fully_destroyed(bare_panel)


@pytest.mark.parametrize("job", [RESIZE_JOB, FRAME_JOB])
def test_destroy_does_not_hide_errors_that_are_not_tcl_errors(bare_panel, job):
    bare_panel.calls.fail[job] = RuntimeError("error de programación")
    with pytest.raises(RuntimeError, match="error de programación"):
        bare_panel.panel.destroy()
    assert bare_panel.panel._destroyed is True
    attribute = "_resize_job" if job == RESIZE_JOB else "_frame_job"
    assert getattr(bare_panel.panel, attribute) is None  # el identificador se limpia aunque la cancelación falle


def test_cancelling_only_the_frame_job_clears_its_identifier_even_if_tcl_fails(bare_panel):
    bare_panel.calls.fail[FRAME_JOB] = tk.TclError("application has been destroyed")
    bare_panel.panel._cancel_frame_job()
    assert bare_panel.calls.cancelled == [FRAME_JOB] and bare_panel.panel._frame_job is None
    assert bare_panel.panel._resize_job == RESIZE_JOB  # no toca el otro
