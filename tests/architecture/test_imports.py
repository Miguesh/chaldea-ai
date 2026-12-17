import ast
import sys
from importlib.util import resolve_name
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "chaldea_ai"


def imports(file: Path) -> set[str]:
    package = ".".join(("chaldea_ai", *file.relative_to(SOURCE).parts[:-1]))
    found = set()
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = resolve_name("." * node.level + (node.module or ""), package)
            if module == "chaldea_ai":
                found.update(f"{module}.{alias.name}" for alias in node.names)
            else:
                found.add(module)
    return found


def test_dependencies_point_inward() -> None:
    allowed = {
        "domain": {"domain"},
        "application": {"domain", "application"},
        "infrastructure": {"domain", "application", "infrastructure"},
        "interfaces": {"domain", "application", "interfaces", "infrastructure", "bootstrap"},
    }
    for layer, dependencies in allowed.items():
        for file in (SOURCE / layer).rglob("*.py"):
            for name in imports(file):
                if name.startswith("chaldea_ai."):
                    assert name.split(".")[1] in dependencies, (file, name)
                elif layer in {"domain", "application"}:
                    assert name.split(".")[0] in sys.stdlib_module_names, (file, name)
