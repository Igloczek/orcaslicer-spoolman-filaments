"""Build the single-file plugin OrcaSlicer installs: dist/spoolman_for_orcaslicer.py.

OrcaSlicer takes a plugin as one .py file (with a PEP 723 header naming it) or as a wheel, but a
wheel's plugin key carries its version, so every release would install as a new plugin, and 2.5
never refreshes an unpacked wheel. So the package in src/ is bundled into one file:

- modules in dependency order, their imports of each other removed (no module may import a name
  under another name, and no two modules may define the same name);
- standard library imports hoisted to the top, once;
- asset("<file>") calls replaced by the file's text;
- the header built from pyproject.toml.

Usage: python3 scripts/build.py [output path]
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "spoolman_for_orcaslicer"
OUTPUT = ROOT / "dist" / "spoolman_for_orcaslicer.py"
SKIP = {"__init__", "assets"}  # the docstring becomes the file's; assets are inlined
ASSET_CALL = re.compile(r'\basset\("([^"]+)"\)')


class BuildError(Exception):
    pass


def project_metadata(pyproject: Path) -> dict[str, str]:
    """name (the plugin's display name), version, description and author from pyproject.toml."""
    text = pyproject.read_text(encoding="utf-8")

    def value(section: str, key: str) -> str:
        body = re.search(rf"^\[{re.escape(section)}\]\n(.*?)(?=^\[|\Z)", text, re.M | re.S)
        match = body and re.search(rf'^{key}\s*=\s*"([^"]*)"', body.group(1), re.M)
        if not match:
            raise BuildError(f"pyproject.toml has no {key} in [{section}]")
        return match.group(1)

    author = re.search(r'^authors\s*=\s*\[\s*\{\s*name\s*=\s*"([^"]+)"', text, re.M)
    if not author:
        raise BuildError("pyproject.toml has no authors = [{ name = ... }]")
    return {
        "name": value("tool.orcaslicer.plugin", "name"),
        "version": value("project", "version"),
        "description": value("project", "description"),
        "author": author.group(1),
    }


def header(meta: dict[str, str]) -> str:
    lines = ["/// script", "dependencies = []", "[tool.orcaslicer.plugin]"]
    lines += [f'{key} = "{meta[key]}"' for key in ("name", "description", "author", "version")]
    return "".join(f"# {line}\n" for line in lines) + "# ///\n"


def local_imports(tree: ast.Module) -> list[ast.ImportFrom]:
    return [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.level > 0]


def module_order(trees: dict[str, ast.Module]) -> list[str]:
    """Modules sorted so each comes after the ones it imports (alphabetical among equals)."""
    deps = {name: {(n.module or "").split(".")[0] for n in local_imports(tree)} - SKIP for name, tree in trees.items()}
    order: list[str] = []
    while len(order) < len(deps):
        ready = sorted(name for name in deps if name not in order and deps[name] <= set(order))
        if not ready:
            raise BuildError(f"circular imports among {sorted(set(deps) - set(order))}")
        order.append(ready[0])
    return order


def literal(text: str) -> str:
    if '"""' in text or "\\" in text or text.endswith('"'):
        return repr(text)
    return f'"""{text}"""'


def defined_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {t.id for t in targets if isinstance(t, ast.Name)}
    return names


def check_names(trees: dict[str, ast.Module]) -> None:
    """Bundled, all modules share one namespace: a name two of them define would clash."""
    seen: dict[str, str] = {}
    for name, tree in trees.items():
        for defined in defined_names(tree):
            if defined in seen:
                raise BuildError(f"{defined} is defined in both {seen[defined]} and {name}")
            seen[defined] = name


def split_module(name: str, source: str) -> tuple[list[ast.Import | ast.ImportFrom], str]:
    """A module's standard library imports, and its code after its imports."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    imports: list[ast.Import | ast.ImportFrom] = []
    body_start = 0
    for index, node in enumerate(tree.body):
        is_docstring = index == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        if is_docstring:
            body_start = node.end_lineno
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                if any(alias.asname for alias in node.names):
                    raise BuildError(f"{name}: local imports can't rename ({ast.unparse(node)})")
            elif not (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
                imports.append(node)
            body_start = node.end_lineno
        else:
            break
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) and node.end_lineno > body_start:
            raise BuildError(f"{name}: imports must come first ({ast.unparse(node)})")
    return imports, "".join(lines[body_start:]).strip("\n")


def import_lines(nodes: list[ast.Import | ast.ImportFrom]) -> str:
    """`import x` lines, then `from x import a, b` lines, each module once."""
    plain: set[str] = set()
    names: dict[str, set[str]] = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            plain |= {ast.unparse(alias) for alias in node.names}
        else:
            names.setdefault(node.module or "", set()).update(ast.unparse(alias) for alias in node.names)
    lines = [f"import {name}" for name in sorted(plain)]
    lines += [f"from {module} import {', '.join(sorted(names[module]))}" for module in sorted(names)]
    return "\n".join(lines) + "\n"


def build(output: Path = OUTPUT) -> Path:
    sources = {p.stem: p.read_text(encoding="utf-8") for p in sorted(PACKAGE.glob("*.py")) if p.stem not in SKIP}
    trees = {name: ast.parse(source) for name, source in sources.items()}

    check_names(trees)

    imports: list[ast.Import | ast.ImportFrom] = []
    sections: list[str] = []
    for name in module_order(trees):
        module_imports, body = split_module(name, sources[name])
        imports += module_imports

        def inline(match: re.Match) -> str:
            path = PACKAGE / "assets" / match.group(1)
            if not path.is_file():
                raise BuildError(f"asset {match.group(1)} not found")
            return literal(path.read_text(encoding="utf-8").rstrip("\n"))

        body = ASSET_CALL.sub(inline, body)
        doc = ast.get_docstring(trees[name]) or ""
        title = f"# --- {name}: {doc.splitlines()[0] if doc else ''}".rstrip()
        sections.append(f"{title}\n\n{body}\n")

    package_doc = ast.get_docstring(ast.parse((PACKAGE / "__init__.py").read_text(encoding="utf-8"))) or ""
    text = (
        header(project_metadata(ROOT / "pyproject.toml"))
        + f'\n"""{package_doc}\n\nBuilt by scripts/build.py from src/spoolman_for_orcaslicer/: edit the source there.\n"""\n\n'
        + "from __future__ import annotations\n\n"
        + import_lines(imports)
        + "\n\n"
        + "\n\n".join(sections)
    )
    compile(text, str(output), "exec")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    return output


def main() -> int:
    try:
        path = build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else OUTPUT)
    except BuildError as exc:
        print(f"build failed: {exc}", file=sys.stderr)
        return 1
    print(f"built {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
