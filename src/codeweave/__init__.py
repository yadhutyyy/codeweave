"""codeweave: Incremental Python AST code and dependency graph analyzer."""

from codeweave.cache import IndexCache, IndexStats, index_project
from codeweave.graph import (
    DependencyGraph,
    ImpactReport,
    build_dependency_graph,
    find_unreferenced_symbols,
)
from codeweave.scanner import FileAnalysis, SymbolInfo, analyze_file, discover_python_files

__all__ = [
    "DependencyGraph",
    "FileAnalysis",
    "ImpactReport",
    "IndexCache",
    "IndexStats",
    "SymbolInfo",
    "analyze_file",
    "build_dependency_graph",
    "discover_python_files",
    "find_unreferenced_symbols",
    "index_project",
]
