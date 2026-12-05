"""gui/components/alerts.py

Responsabilidad:
    - Aviso sonoro estándar del sistema (``play_warning_sound``): el que usa ``RemoveWorkspace`` cuando se
      pide algo que ahora no se puede hacer (p. ej. cerrar o cancelar con RMBG trabajando).

No conoce:
    - Tk ni quién lo pide: recibe, si se quiere, un respaldo (p. ej. ``widget.bell``).

Notas:
    - Sin diálogo ni texto. Fuera de Windows o si el sonido falla, usa el respaldo; nunca lanza.
"""
from __future__ import annotations

from collections.abc import Callable

__all__ = ["play_warning_sound"]


def play_warning_sound(fallback: Callable[[], None] | None = None) -> bool:
    """Sonido de advertencia estándar de Windows (``MB_ICONEXCLAMATION``). Sin diálogo ni texto.

    ``fallback`` (p. ej. ``widget.bell``) se usa fuera de Windows o si el sonido falla.
    Devuelve ``True`` si sonó el sonido del sistema.
    """
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        return True
    except Exception:  # noqa: BLE001 - ImportError fuera de Windows, RuntimeError sin audio
        if fallback is not None:
            try:
                fallback()
            except Exception:  # noqa: BLE001 - un aviso sonoro nunca debe romper la ventana
                pass
        return False
