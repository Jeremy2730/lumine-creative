"""core/layer_compositor.py

Responsabilidad:
    - ``compose(stack)``: función PURA que convierte una ``LayerStack`` en UNA imagen RGBA del
      tamaño del lienzo (capas visibles, de la inferior a la superior, con su opacidad y posición).

No conoce:
    - Tkinter, el visor ni el documento de Lumine. No añade fondo ni tablero: la transparencia se
      conserva (el tablero lo pone el ``ViewportRenderer`` al mostrar).

Notas:
    - No modifica ninguna capa ni la pila.
    - Atajo: si lo que se ve es UNA sola capa sin opacidad ni desplazamiento, se devuelve el
      objeto imagen de esa capa (sin copiar). Así el visor reconoce «la misma imagen» y no
      invalida su caché. Quien reciba el resultado NO debe modificarlo en el sitio (misma regla
      que las imágenes de las capas).
    - Sin capas visibles devuelve un lienzo transparente nuevo.
    - Coste: una ``Image.alpha_composite`` del tamaño del lienzo por cada capa visible tras la
      primera. Medido en el entorno de desarrollo
      (no en Windows; solo orientativo): 3 capas de 1920×1080 ≈ 13 ms y de 4000×3000 ≈ 76 ms.
"""
from __future__ import annotations

from PIL import Image

from core.layers import Layer, LayerStack

__all__ = ["compose"]

_TRANSPARENT = (0, 0, 0, 0)


def compose(stack: LayerStack) -> Image.Image:
    """Imagen RGBA con todas las capas visibles de ``stack`` compuestas."""
    canvas = stack.canvas_size
    result: Image.Image | None = None
    for layer in stack.layers:
        if not layer.visible:
            continue
        contribution = _placed(layer, canvas)
        if contribution is None:  # opacidad 0: no aporta nada
            continue
        result = contribution if result is None else Image.alpha_composite(result, contribution)
    if result is None:
        return Image.new("RGBA", canvas, _TRANSPARENT)
    return result


def _placed(layer: Layer, canvas: tuple[int, int]) -> Image.Image | None:
    """La capa ya con su opacidad y posición, del tamaño del lienzo (o ella misma si no hay nada que aplicar)."""
    image = layer.image
    opacity = min(max(float(layer.opacity), 0.0), 1.0)
    if opacity <= 0.0:
        return None
    if opacity < 1.0:
        alpha = image.getchannel("A").point(lambda value: round(value * opacity))
        image = image.copy()
        image.putalpha(alpha)
    if layer.offset != (0, 0):
        placed = Image.new("RGBA", canvas, _TRANSPARENT)
        placed.paste(image, layer.offset)  # lo que queda fuera del lienzo se recorta
        return placed
    return image
