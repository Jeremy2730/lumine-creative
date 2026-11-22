"""Hace importable el proyecto al ejecutar ``pytest`` desde cualquier carpeta.

También ofrece ``tk_gc_on_main_thread``, un fixture opcional para las pruebas con
ventana que lanzan tareas en segundo plano.

Y aísla los datos de usuario: ninguna prueba puede leer ni escribir el historial de recientes real
(``%APPDATA%\\LumineCreative``). La carpeta de datos se redirige con ``LUMINE_DATA_DIR`` a una
carpeta temporal: una por ejecución (para los ``Settings()`` creados al importar un módulo de
pruebas) y una nueva por prueba (fixture automático).
"""
import atexit
import gc
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Antes de importar ningún módulo de pruebas: un ``Settings()`` de nivel de módulo ya apunta aquí.
_RUN_DATA_DIR = tempfile.mkdtemp(prefix="lumine_tests_data_")
os.environ["LUMINE_DATA_DIR"] = _RUN_DATA_DIR
atexit.register(shutil.rmtree, _RUN_DATA_DIR, ignore_errors=True)


@pytest.fixture(autouse=True)
def _isolated_user_data_dir(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("LUMINE_DATA_DIR", str(tmp_path_factory.mktemp("lumine_user_data")))


@pytest.fixture
def tk_gc_on_main_thread():
    """Los objetos de Tk (Font, PhotoImage...) solo se finalizan en el hilo principal.

    El recolector de basura puede dispararse en cualquier hilo, también en el de
    trabajo de una herramienta. Si ahí finaliza un objeto de Tk, su ``__del__`` llama
    a Tk desde otro hilo: con ``mainloop()`` (la aplicación real) eso se resuelve al
    instante, pero las pruebas mueven la ventana con ``update()`` y la llamada espera
    1 s y falla con "main thread is not in main loop". Unas pocas bastan para agotar
    el tiempo de espera de la prueba. Este fixture limpia la basura pendiente antes de
    la prueba, desactiva el recolector mientras dura y lo ejecuta de nuevo al final
    (ya con la ventana destruida), siempre en el hilo principal.
    """
    gc.collect()
    gc.disable()
    try:
        yield
    finally:
        gc.collect()
        gc.enable()
