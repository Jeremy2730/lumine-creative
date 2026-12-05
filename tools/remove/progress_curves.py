"""tools/remove/progress_curves.py

Responsabilidad:
    - Curvas y tiempos de la barra de carga de ``RemoveWorkspace``: la posición (0-1) durante la espera
      (``wait_value``) y el llenado final (``finish_value``), más el ritmo de repintado y las pausas.

No conoce:
    - Tk, CustomTkinter ni la sesión de Remove: son funciones puras (se pueden probar sin pantalla).

Notas:
    - La espera SOLO avanza hacia la derecha: no reinicia, no rebota y frena de forma suave (nunca llega a
      ``WAIT_CEILING``). Es solo movimiento para indicar que RMBG trabaja: NO es un avance real de la
      inferencia ni se muestra como porcentaje. El 100 % solo lo pone la finalización real.
"""
from __future__ import annotations

FRAME_MS = 20  # paso del repintado; la posición sale del reloj, no del número de pasos (sin tirones)
WAIT_TAU_S = 2.5  # ritmo de la curva de espera: ~50 % a los 2,5 s; frena sin llegar nunca al final
WAIT_CEILING = 0.95  # la espera nunca pasa de aquí: el 100 % solo lo pone la finalización real
FINISH_S = 0.30  # al terminar bien: completa el recorrido hasta el 100 %
HOLD_S = 0.15  # y se queda llena este instante antes de desaparecer

__all__ = ["FRAME_MS", "WAIT_TAU_S", "WAIT_CEILING", "FINISH_S", "HOLD_S", "wait_value", "finish_value"]


def wait_value(elapsed: float) -> float:
    """Posición (0-1) de la barra a los ``elapsed`` s de espera. Solo avanza hacia la derecha: no
    reinicia, no rebota y frena de forma suave (nunca llega a ``WAIT_CEILING``)."""
    elapsed = max(elapsed, 0.0)
    return WAIT_CEILING * elapsed / (elapsed + WAIT_TAU_S)


def finish_value(start: float, elapsed: float) -> float:
    """Llenado final: de ``start`` a 1,0 en ``FINISH_S`` s (frenando al llegar)."""
    k = min(max(elapsed / FINISH_S, 0.0), 1.0)
    return start + (1.0 - start) * (1.0 - (1.0 - k) ** 2)
