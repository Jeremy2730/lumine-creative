"""M1: ``RemoveController`` posee una ``MaskDocument`` creada con el alfa del resultado de RMBG.

Solo propiedad y ciclo de vida: la máscara no se usa todavía para componer ni cambia lo que ve o confirma el
usuario (M2). Sin Tk y sin el modelo real: la «IA» es un doble controlable con hilos reales.
"""
import logging
import threading
import time
import weakref

import numpy as np
import pytest
from PIL import Image

import tools.remove.controller as controller_module
from app.controllers.design_controller import DesignController
from app.interaction import Action
from app.services.processing_service import ProcessingService
from app.services.task_runner import BackgroundTaskRunner
from app.services.tool_registry import ToolRegistry
from core.design_engine import DesignEngine
from core.operation import ImageOperation
from tools.remove import RemoveController, RemoveState
from tools.remove.masks import MaskDocument

SIZE = (8, 6)


def make_original(mode="RGB"):
    """Colores distintos por zona (para distinguir de dónde sale cada RGB)."""
    w, h = SIZE
    x, y = np.meshgrid(np.arange(w), np.arange(h))
    rgb = np.stack([x * 30 + 10, y * 40 + 5, (x + y) * 15 + 20], axis=-1).astype(np.uint8)
    image = Image.fromarray(rgb, "RGB")
    if mode == "RGBA":
        alpha = np.full((h, w), 255, np.uint8)
        alpha[:, :2] = 0  # transparencia PROPIA del documento
        image.putalpha(Image.fromarray(alpha))
    return image


class FakeIO:
    mode = "RGB"

    def load(self, path):
        return make_original(self.mode)

    def save(self, image, path):
        return path

    def unique_output_path(self, directory, stem):
        return directory / stem


def rmbg_alpha():
    w, h = SIZE
    return (np.arange(w, dtype=np.uint16)[None, :] * 36 + np.arange(h, dtype=np.uint16)[:, None] * 3).clip(0, 255).astype(np.uint8)


class Remover(ImageOperation):
    """Sustituto de RMBG: devuelve RGBA con el color de la entrada multiplicado y un alfa conocido."""

    name = "remove_background"

    def __init__(self):
        self.gate = threading.Event()
        self.fail = False
        self.mode = "RGBA"  # "RGB" simula un resultado sin canal alfa

    @property
    def label(self):
        return "Fondo"

    def apply(self, image):
        return self.apply_with_progress(image, None)

    def apply_with_progress(self, image, reporter):
        assert self.gate.wait(5)
        if self.fail:
            raise RuntimeError("modelo caído")
        out = image.convert("RGB")
        if self.mode == "RGBA":
            out.putalpha(Image.fromarray(rmbg_alpha()))
        return out


class View:
    def __init__(self):
        self.images, self.statuses, self.closed = [], [], 0

    def show_image(self, image, *, keep_view):
        self.images.append(image.convert("RGBA").tobytes())

    def show_status(self, message, level):
        self.statuses.append((message, level))

    def set_busy(self, busy):
        pass

    def state_changed(self):
        pass

    def alert(self):
        pass

    def close(self):
        self.closed += 1


class MainView:
    def show_snapshot(self, snapshot):
        pass

    def show_status(self, message, level):
        pass

    def set_busy(self, busy):
        pass

    def show_progress(self, event):
        pass


class Env:
    pass


def make_env(tmp_path, doc_mode="RGB"):
    e = Env()
    e.io = FakeIO()
    e.io.mode = doc_mode
    e.op = Remover()
    registry = ToolRegistry()
    registry.register("remove_background", lambda: e.op)
    e.service = ProcessingService(DesignEngine(e.io), registry, tmp_path)
    e.design = DesignController(e.service, BackgroundTaskRunner())
    e.design.attach_view(MainView())
    e.service.open_image(tmp_path / "foto.png")
    e.doc = e.service.snapshot()
    e.view = View()
    e.remove = RemoveController(e.design)
    return e


@pytest.fixture
def env(tmp_path):
    return make_env(tmp_path)


def open_remove(e):
    assert e.remove.open()
    e.remove.attach_view(e.view)


def pump(e, condition, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        e.design.process_pending()
        if condition():
            return
        time.sleep(0.003)
    raise AssertionError("tiempo agotado")


def run(e):
    e.op.gate.set()
    assert e.remove.run()
    pump(e, lambda: e.remove.state is not RemoveState.PROCESSING)


@pytest.fixture
def counting(monkeypatch):
    """Cuenta cuántas ``MaskDocument`` crea el controlador (y las deja crearse de verdad)."""
    created = []
    real = MaskDocument.from_alpha

    def spy(original, alpha, **limits):
        mask = real(original, alpha, **limits)
        created.append(mask)
        return mask

    monkeypatch.setattr(controller_module.MaskDocument, "from_alpha", staticmethod(spy))
    return created


def break_mask(monkeypatch, exc=MemoryError("sin memoria")):
    def boom(original, alpha, **limits):
        raise exc

    monkeypatch.setattr(controller_module.MaskDocument, "from_alpha", staticmethod(boom))


# ---- 1. al abrir no hay máscara ----
def test_no_mask_when_opening_nor_while_ready_or_processing(env):
    assert env.remove.mask is None
    open_remove(env)
    assert env.remove.mask is None
    assert env.remove.run()
    assert env.remove.state is RemoveState.PROCESSING and env.remove.mask is None
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    assert env.remove.mask is not None


# ---- 2. una sola instancia tras un RMBG correcto ----
def test_successful_rmbg_creates_exactly_one_mask(env, counting):
    open_remove(env)
    run(env)
    assert env.remove.state is RemoveState.COMPLETED
    assert len(counting) == 1 and env.remove.mask is counting[0]
    assert isinstance(env.remove.mask, MaskDocument)
    assert env.remove.mask is env.remove.mask  # referencia estable


# ---- 3. recibe el alfa del resultado de RMBG (y el RGB del original) ----
def test_mask_holds_the_rmbg_alpha_over_the_document_rgb(env):
    open_remove(env)
    run(env)
    mask = env.remove.mask
    assert mask.size == SIZE
    assert np.array_equal(mask.alpha, rmbg_alpha())
    assert np.array_equal(mask.original_array, np.asarray(make_original()))
    assert mask.revision == 0 and not mask.can_undo  # sin operaciones ni historial


def test_mask_alpha_equals_the_alpha_of_the_result_layer_pixels(env):
    open_remove(env)
    run(env)
    layer_alpha = np.asarray(env.remove.layers.stack.active.image.getchannel("A"))
    assert np.array_equal(env.remove.mask.alpha, layer_alpha)


def test_original_with_own_alpha_uses_only_its_rgb_and_ignores_its_alpha(tmp_path):
    e = make_env(tmp_path, "RGBA")
    open_remove(e)
    run(e)
    mask = e.remove.mask
    assert mask is not None
    assert mask.original_array.shape == (SIZE[1], SIZE[0], 3)
    assert np.array_equal(mask.original_array, np.asarray(make_original("RGBA").convert("RGB")))
    assert np.array_equal(mask.alpha, rmbg_alpha())  # el alfa propio del original NO entra (ver docstring, M2)


# ---- 4. un resultado fallido no crea máscara ----
def test_failed_rmbg_creates_no_mask(env, counting):
    open_remove(env)
    env.op.fail = True
    run(env)
    assert env.remove.state is RemoveState.ERROR
    assert env.remove.mask is None and counting == []
    assert env.remove.can_run  # se puede reintentar


def test_retry_after_error_creates_a_single_mask(env, counting):
    open_remove(env)
    env.op.fail = True
    run(env)
    env.op.fail = False
    run(env)
    assert env.remove.state is RemoveState.COMPLETED
    assert len(counting) == 1 and env.remove.mask is counting[0]


# ---- 5. error al crear la máscara: sin sesión parcial ----
@pytest.mark.parametrize("exc", [MemoryError("sin memoria"), ValueError("tamaño"), RuntimeError("otro")])
def test_mask_creation_error_leaves_a_consistent_session_without_mask(env, monkeypatch, caplog, exc):
    open_remove(env)
    break_mask(monkeypatch, exc)
    with caplog.at_level(logging.ERROR, logger=controller_module.logger.name):
        run(env)
    assert env.remove.mask is None
    assert any("máscara" in r.getMessage() for r in caplog.records)
    # La sesión es la de siempre: capa «Sin fondo» añadida, COMPLETED, OK disponible.
    assert env.remove.state is RemoveState.COMPLETED and env.remove.result is not None
    assert env.remove.can_ok and len(env.remove.layers.stack) == 2
    assert env.remove.ok() is True and env.remove.state is RemoveState.CLOSED


def test_result_without_alpha_channel_creates_no_mask_and_does_not_break_the_session(env, caplog):
    open_remove(env)
    env.op.mode = "RGB"
    with caplog.at_level(logging.ERROR, logger=controller_module.logger.name):
        run(env)
    assert env.remove.state is RemoveState.COMPLETED and env.remove.mask is None
    assert any(r.exc_info and "alfa" in str(r.exc_info[1]) for r in caplog.records)


def test_mask_size_mismatch_is_handled_as_a_creation_error(env, monkeypatch):
    open_remove(env)
    real = MaskDocument.from_alpha
    monkeypatch.setattr(
        controller_module.MaskDocument, "from_alpha",
        staticmethod(lambda original, alpha, **kw: real(original, alpha[:-1], **kw)),
    )
    run(env)
    assert env.remove.mask is None and env.remove.state is RemoveState.COMPLETED


# ---- 6. cerrar o cancelar libera la referencia ----
def finish_and_check_released(e, close):
    ref = weakref.ref(e.remove.mask)
    assert ref() is not None
    close()
    assert e.remove.state is RemoveState.CLOSED and e.remove.mask is None
    assert ref() is None  # nadie más la retiene: se libera sin esperar al recolector cíclico


def test_cancel_releases_the_mask(env):
    open_remove(env)
    run(env)
    finish_and_check_released(env, env.remove.cancel)


def test_ok_releases_the_mask(env):
    open_remove(env)
    run(env)
    finish_and_check_released(env, lambda: env.remove.ok())


def test_close_releases_the_mask(env):
    open_remove(env)
    run(env)
    finish_and_check_released(env, env.remove.close)


def test_request_close_discarding_releases_the_mask(env):
    open_remove(env)
    run(env)
    finish_and_check_released(env, lambda: env.remove.request_close(lambda: True))


def test_request_close_keep_editing_keeps_the_mask(env):
    open_remove(env)
    run(env)
    mask = env.remove.mask
    assert env.remove.request_close(lambda: False) is False
    assert env.remove.mask is mask and env.remove.state is RemoveState.COMPLETED


def test_cancel_while_processing_does_nothing_and_there_is_no_mask(env):
    open_remove(env)
    assert env.remove.run()
    env.remove.cancel()
    assert env.remove.state is RemoveState.PROCESSING and env.remove.mask is None
    env.op.gate.set()
    pump(env, lambda: env.remove.state is RemoveState.COMPLETED)
    assert env.remove.mask is not None


def test_failed_ok_releases_the_mask_and_a_new_run_creates_a_fresh_one(env, monkeypatch, counting):
    open_remove(env)
    run(env)
    first = weakref.ref(env.remove.mask)
    monkeypatch.setattr(env.service, "commit_preview", lambda preview: (_ for _ in ()).throw(RuntimeError("disco")))
    assert env.remove.ok() is False
    assert env.remove.state is RemoveState.ERROR and env.remove.mask is None
    created_before = len(counting)
    counting.clear()  # ``counting`` retiene las máscaras creadas: se vacía para comprobar que ya nadie más la retiene
    assert first() is None
    # Nueva ejecución: una máscara nueva, nunca dos vivas.
    run(env)
    assert env.remove.state is RemoveState.COMPLETED and created_before == 1
    assert len(counting) == 1 and env.remove.mask is counting[0] and env.remove.mask is not None


# ---- 10. callbacks repetidos y estados de error: sin duplicados ----
def test_repeated_result_callback_does_not_create_a_second_mask(env, counting):
    open_remove(env)
    run(env)
    first = env.remove.mask
    env.remove._on_result(env.remove.result)  # protocolo violado: el mismo callback otra vez
    env.remove._on_result(env.remove.result)
    assert len(counting) == 1 and env.remove.mask is first


def test_late_callbacks_after_close_create_nothing(env, counting):
    open_remove(env)
    run(env)
    preview = env.remove.result
    env.remove.cancel()
    env.remove._on_result(preview)
    env.remove._on_error(RuntimeError("tarde"))
    assert env.remove.mask is None and len(counting) == 1 and env.remove.state is RemoveState.CLOSED


def test_error_callback_creates_no_mask(env, counting):
    open_remove(env)
    env.remove._on_error(RuntimeError("x"))
    assert env.remove.state is RemoveState.ERROR and env.remove.mask is None and counting == []


# ---- 7-9. la salida visible y lo que confirma OK no cambian (comparación con y sin máscara) ----
def scenario(tmp_path, monkeypatch, *, with_mask, action):
    e = make_env(tmp_path)
    if not with_mask:
        break_mask(monkeypatch)
    open_remove(e)
    run(e)
    stack = e.remove.layers.stack
    observed = {
        "state": e.remove.state,
        "can_ok": e.remove.can_ok,
        "layers": [(l.name, l.visible, l.opacity, l.image.mode, l.image.tobytes()) for l in stack.layers],
        "active": stack.active.name,
        "composite": e.remove.layers.composite().tobytes(),
        "shown": list(e.view.images),
        "statuses": [m for m, _ in e.view.statuses],
        "result": e.remove.result.image.tobytes(),
    }
    ok = action(e)
    snap = e.service.snapshot()
    observed.update(
        action_result=ok, final_state=e.remove.state, closed=e.view.closed,
        document=snap.image.convert("RGBA").tobytes(), operations=snap.operations,
        free=e.design.interaction.workspace is None and all(e.design.can(a) for a in Action),
    )
    return observed


@pytest.mark.parametrize("action", [lambda e: e.remove.ok(), lambda e: e.remove.cancel()], ids=["ok", "cancel"])
def test_visible_output_and_commit_are_identical_with_and_without_the_mask(tmp_path, monkeypatch, action):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    with_mask = scenario(tmp_path / "a", monkeypatch, with_mask=True, action=action)
    without = scenario(tmp_path / "b", monkeypatch, with_mask=False, action=action)
    assert with_mask["layers"] and with_mask == without  # la segunda corrida tiene la máscara rota


def test_result_layer_pixels_are_exactly_the_rmbg_result(env):
    open_remove(env)
    run(env)
    layer = env.remove.layers.stack.active
    assert layer.name == "Sin fondo" and layer.image.mode == "RGBA"
    assert layer.image.tobytes() == env.remove.result.image.convert("RGBA").tobytes()
    # la máscara no aliasa ni la capa ni el original del documento
    assert env.remove.mask.original_array.base is not None
    assert env.service.snapshot().image is env.doc.image


def test_ok_confirms_the_composition_not_the_mask(env):
    open_remove(env)
    run(env)
    expected = env.remove.layers.composite().tobytes()
    assert env.remove.ok() is True
    assert env.service.snapshot().image.convert("RGBA").tobytes() == expected


def test_cancel_leaves_document_untouched_and_releases_everything(env):
    open_remove(env)
    run(env)
    env.remove.cancel()
    snap = env.service.snapshot()
    assert snap.image is env.doc.image and snap.operations == ()
    assert env.remove.state is RemoveState.CLOSED and env.view.closed == 1
    assert env.remove.mask is None and env.remove.layers is None and env.remove.result is None
    assert env.design.interaction.workspace is None


# ---- memoria: la máscara es independiente (no comparte memoria con lo demás) ----
def test_mask_memory_is_independent_from_document_and_layers(env):
    open_remove(env)
    run(env)
    mask = env.remove.mask
    doc_array = np.asarray(env.doc.image.convert("RGB"))
    layer_array = np.asarray(env.remove.layers.stack.active.image)
    assert not np.shares_memory(mask.original_array, doc_array)
    assert not np.shares_memory(mask.original_array, layer_array)
    assert not np.shares_memory(mask.alpha, layer_array)
    assert not mask.alpha.flags.writeable and not mask.original_array.flags.writeable


def test_no_extra_history_is_created(env):
    open_remove(env)
    run(env)
    mask = env.remove.mask
    assert mask.history_bytes == 0 and mask.undo_steps == 0 and not mask.can_redo
