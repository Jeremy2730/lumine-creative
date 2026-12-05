"""tests/test_document_architecture.py

Responsabilidad:
    - Garantizar, leyendo el código (``ast``) y con un intérprete limpio, que ``core/document``:
        * solo depende de la biblioteca estándar y de sí mismo (no importa el motor, la GUI, las
          herramientas, Remove ni ``core/layers.py``);
        * no tiene dependencias circulares;
        * no está conectado a la aplicación (ningún archivo de producción fuera del paquete lo
          importa) y no contiene código que adelante etapas (capas, efectos, renderizado...).
    - No necesita Tk ni CustomTkinter.
"""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = ROOT / "core" / "document"
PACKAGE = "core.document"

FORBIDDEN_PREFIXES = (
    "app",
    "gui",
    "tools",
    "config",
    "tkinter",
    "customtkinter",
    "PIL",
    "numpy",
    "core.layers",
    "core.layer_compositor",
    "core.layer_thumbnails",
    "core.design_engine",
    "core.image_pipeline",
    "core.operation",
    "core.models",
    "core.exceptions",
    "core.progress",
    "core.units",
    "core.image_metadata",
)


def _modules() -> dict[str, Path]:
    found = {}
    for path in sorted(PACKAGE_DIR.glob("*.py")):
        name = PACKAGE if path.name == "__init__.py" else f"{PACKAGE}.{path.stem}"
        found[name] = path
    return found


def _imports(path: Path) -> list[str]:
    """Todos los módulos que importa el archivo (absolutos), incluidos los de ``if TYPE_CHECKING``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{path.name}: usa importaciones relativas"
            names.append(node.module or "")
            names += [f"{node.module}.{alias.name}" for alias in node.names]
    return names


def _is_forbidden(module: str) -> bool:
    return any(module == p or module.startswith(p + ".") for p in FORBIDDEN_PREFIXES)


def test_package_has_the_expected_modules():
    assert set(_modules()) >= {
        "core.document",
        "core.document.document",
        "core.document.editor",
        "core.document.metadata",
        "core.document.events",
        "core.document.errors",
    }


def test_package_does_not_import_forbidden_modules():
    offenders = {
        f"{name} -> {imp}"
        for name, path in _modules().items()
        for imp in _imports(path)
        if _is_forbidden(imp)
    }
    assert not offenders, sorted(offenders)


def test_package_only_uses_stdlib_and_itself():
    stdlib = set(sys.stdlib_module_names)
    offenders = []
    for name, path in _modules().items():
        for imp in _imports(path):
            top = imp.split(".")[0]
            if top in stdlib or imp == PACKAGE or imp.startswith(PACKAGE + "."):
                continue
            if top == "core" and imp == "core":
                continue
            offenders.append(f"{name} -> {imp}")
    assert not offenders, sorted(set(offenders))


def test_package_has_no_circular_dependencies():
    modules = _modules()
    graph = {
        name: {imp for imp in _imports(path) if imp in modules and imp != name}
        for name, path in modules.items()
    }
    # ``core.document`` (el __init__) agrupa a todos: ningún módulo interno puede importarlo
    for name, deps in graph.items():
        if name != PACKAGE:
            assert PACKAGE not in deps, f"{name} importa el __init__ del paquete"
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(node: str, trail: tuple[str, ...]) -> None:
        assert node not in visiting, f"ciclo: {' -> '.join(trail + (node,))}"
        if node in done:
            return
        visiting.add(node)
        for dep in graph[node]:
            visit(dep, trail + (node,))
        visiting.discard(node)
        done.add(node)

    for name in graph:
        visit(name, ())


def test_nothing_else_in_production_imports_the_document_package():
    offenders = []
    files = [ROOT / "main.py"]
    for package in ("app", "config", "core", "gui", "tools"):
        files += sorted((ROOT / package).rglob("*.py"))
    for file in files:
        if file.exists() and PACKAGE_DIR not in file.parents:
            offenders += [
                f"{file.relative_to(ROOT)} -> {imp}"
                for imp in _imports(file)
                if imp == PACKAGE or imp.startswith(PACKAGE + ".")
            ]
    assert not offenders, offenders  # etapa 1: el documento NO está conectado a la aplicación


def test_importing_the_package_does_not_load_gui_remove_or_remove_layers():
    code = (
        "import sys, core.document\n"
        "bad = [m for m in sys.modules if m.split('.')[0] in "
        "('tkinter','customtkinter','gui','app','tools') or m in "
        "('core.layers','core.layer_compositor','core.layer_thumbnails')]\n"
        "print(','.join(sorted(bad)))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "", f"cargó: {result.stdout.strip()}"


def test_stage_1_does_not_define_later_stage_concepts():
    forbidden_names = {
        "DocumentLayer",
        "DocumentRenderer",
        "RenderCache",
        "History",
        "EffectSpec",
        "EffectInstance",
        "ViewState",
    }
    defined = set()
    for path in _modules().values():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef)):
                defined.add(node.name)
    assert not (defined & forbidden_names), defined & forbidden_names
