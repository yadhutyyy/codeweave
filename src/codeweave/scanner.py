"""Python AST scanner for extracting modules, imports, symbols, and complexity."""

from __future__ import annotations

import ast
import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".codeweave",
        ".dagforge",
        "node_modules",
        "build",
        "dist",
    }
)


@dataclass(slots=True)
class SymbolInfo:
    """Metadata for a top-level function or class definition."""

    name: str
    kind: str
    start_line: int
    end_line: int
    complexity: int
    decorated: bool


@dataclass(slots=True)
class FileAnalysis:
    """AST-derived dependency and symbol summary for one Python file."""

    rel_path: str
    module_name: str
    sha256: str
    loc: int
    imports: list[str]
    symbols: list[SymbolInfo]
    references: list[str]

    def to_dict(self) -> dict:
        return {
            "rel_path": self.rel_path,
            "module_name": self.module_name,
            "sha256": self.sha256,
            "loc": self.loc,
            "imports": self.imports,
            "symbols": [asdict(s) for s in self.symbols],
            "references": self.references,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "FileAnalysis":
        return cls(
            rel_path=data["rel_path"],
            module_name=data["module_name"],
            sha256=data["sha256"],
            loc=data["loc"],
            imports=list(data["imports"]),
            symbols=[SymbolInfo(**s) for s in data["symbols"]],
            references=list(data["references"]),
        )


def discover_python_files(root: Path | str) -> list[Path]:
    """Recursively find Python source files under `root`, skipping ignored directories."""
    root_path = Path(root).resolve()
    files: list[Path] = []
    for path in root_path.rglob("*.py"):
        if any(part in IGNORED_DIRS or part.endswith(".egg-info") for part in path.parts):
            continue
        if path.is_file():
            files.append(path)
    return sorted(files)


def path_to_module_name(rel_path: Path, has_src_layout: bool) -> str:
    """Convert a relative `.py` path into a dotted Python module name."""
    parts = list(rel_path.with_suffix("").parts)
    if has_src_layout and parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else "__root__"


def _node_complexity(node: ast.AST) -> int:
    """Compute approximate cyclomatic complexity for a function or class AST node."""
    score = 1
    branch_nodes = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.ExceptHandler,
        ast.With,
        ast.AsyncWith,
        ast.IfExp,
    )
    for child in ast.walk(node):
        if isinstance(child, branch_nodes):
            score += 1
        elif isinstance(child, ast.BoolOp):
            score += max(0, len(child.values) - 1)
    return score


def _resolve_relative_import(
    current_module: str, is_package_init: bool, level: int, target: str | None
) -> str | None:
    """Resolve a relative Python import (`from .x import y`) to a dotted module name."""
    if level <= 0:
        return target
    parts = current_module.split(".") if current_module != "__root__" else []
    if not is_package_init and parts:
        parts = parts[:-1]
    up = level - 1
    if up > len(parts):
        return target
    base = parts[: len(parts) - up]
    if target:
        base.extend(target.split("."))
    return ".".join(base) if base else None


def analyze_file(
    file_path: Path, root: Path, has_src_layout: bool | None = None
) -> FileAnalysis:
    """Parse one Python file with `ast` and extract imports, symbols, and references."""
    root_path = root.resolve()
    abs_path = file_path.resolve()
    rel_path = abs_path.relative_to(root_path)
    if has_src_layout is None:
        has_src_layout = (root_path / "src").is_dir()

    raw_bytes = abs_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    source = raw_bytes.decode("utf-8", errors="replace")
    loc = len(source.splitlines())

    module_name = path_to_module_name(rel_path, has_src_layout)
    is_pkg_init = abs_path.name == "__init__.py"
    tree = ast.parse(source, filename=str(rel_path))

    imports: set[str] = set()
    symbols: list[SymbolInfo] = []
    references: set[str] = set()

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function"
            symbols.append(
                SymbolInfo(
                    name=node.name,
                    kind=kind,
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    complexity=_node_complexity(node),
                    decorated=bool(node.decorator_list),
                )
            )
        elif isinstance(node, ast.ClassDef):
            symbols.append(
                SymbolInfo(
                    name=node.name,
                    kind="class",
                    start_line=node.lineno,
                    end_line=node.end_lineno or node.lineno,
                    complexity=_node_complexity(node),
                    decorated=bool(node.decorator_list),
                )
            )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            resolved = _resolve_relative_import(
                module_name, is_pkg_init, node.level, node.module
            )
            if resolved:
                imports.add(resolved)
                for alias in node.names:
                    if alias.name != "*":
                        imports.add(f"{resolved}.{alias.name}")
                        references.add(alias.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            references.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            references.add(node.attr)

    return FileAnalysis(
        rel_path=rel_path.as_posix(),
        module_name=module_name,
        sha256=sha256,
        loc=loc,
        imports=sorted(imports),
        symbols=symbols,
        references=sorted(references),
    )
