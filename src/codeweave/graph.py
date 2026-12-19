"""Module dependency graph, Tarjan cycle detection, impact analysis, and dead symbols."""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass

from codeweave.scanner import FileAnalysis


@dataclass(slots=True)
class ImpactReport:
    """Blast radius of modifying a single module."""

    target: str
    direct_dependents: list[str]
    transitive_dependents: list[str]


class DependencyGraph:
    """Directed internal module dependency graph with analysis queries."""

    def __init__(self, analyses: list[FileAnalysis]) -> None:
        self.analyses_by_module: dict[str, FileAnalysis] = {
            a.module_name: a for a in analyses
        }
        self.analyses_by_path: dict[str, FileAnalysis] = {
            a.rel_path: a for a in analyses
        }
        self.edges: dict[str, set[str]] = {
            a.module_name: set() for a in analyses
        }
        self.reverse_edges: dict[str, set[str]] = {
            a.module_name: set() for a in analyses
        }

        known_modules = set(self.analyses_by_module)
        for analysis in analyses:
            src_mod = analysis.module_name
            for imp in analysis.imports:
                matched = _match_internal_module(imp, known_modules)
                if matched and matched != src_mod:
                    self.edges[src_mod].add(matched)
                    self.reverse_edges[matched].add(src_mod)

    def resolve_target(self, target: str) -> str:
        """Resolve a module name or relative file path to a known module."""
        normalized = target.replace("\\", "/")
        if normalized in self.analyses_by_module:
            return normalized
        if normalized in self.analyses_by_path:
            return self.analyses_by_path[normalized].module_name
        raise KeyError(f"Unknown module or path: '{target}'")

    def find_cycles(self) -> list[list[str]]:
        """Find all circular dependency components using Tarjan's SCC algorithm."""
        index = 0
        indices: dict[str, int] = {}
        lowlink: dict[str, int] = {}
        on_stack: set[str] = set()
        stack: list[str] = []
        cycles: list[list[str]] = []

        def strongconnect(node: str) -> None:
            nonlocal index
            indices[node] = index
            lowlink[node] = index
            index += 1
            stack.append(node)
            on_stack.add(node)

            for dep in sorted(self.edges[node]):
                if dep not in indices:
                    strongconnect(dep)
                    lowlink[node] = min(lowlink[node], lowlink[dep])
                elif dep in on_stack:
                    lowlink[node] = min(lowlink[node], indices[dep])

            if lowlink[node] == indices[node]:
                scc: list[str] = []
                while True:
                    w = stack.pop()
                    on_stack.remove(w)
                    scc.append(w)
                    if w == node:
                        break
                if len(scc) > 1:
                    cycles.append(sorted(scc))

        for mod in sorted(self.edges):
            if mod not in indices:
                strongconnect(mod)

        return sorted(cycles)

    def impact_of(self, target: str) -> ImpactReport:
        """Return direct and transitive modules that depend on `target`."""
        mod = self.resolve_target(target)
        direct = sorted(self.reverse_edges[mod])

        visited: set[str] = set()
        queue: deque[str] = deque(direct)
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            for parent in sorted(self.reverse_edges[cur]):
                if parent != mod and parent not in visited:
                    queue.append(parent)

        return ImpactReport(
            target=mod,
            direct_dependents=direct,
            transitive_dependents=sorted(visited),
        )

    def edge_count(self) -> int:
        return sum(len(deps) for deps in self.edges.values())

    def to_mermaid(self) -> str:
        """Render the internal module dependency graph as a Mermaid flowchart."""
        lines = ["flowchart LR"]
        ids = {mod: f"m{idx}" for idx, mod in enumerate(sorted(self.edges))}
        for mod, node_id in ids.items():
            lines.append(f'    {node_id}["{mod}"]')
        for src in sorted(self.edges):
            for dst in sorted(self.edges[src]):
                lines.append(f"    {ids[src]} --> {ids[dst]}")
        return "\n".join(lines)


def _match_internal_module(imp: str, known_modules: set[str]) -> str | None:
    """Match an imported dotted path (e.g. `pkg.mod.Symbol`) to an internal module."""
    candidate = imp
    while candidate:
        if candidate in known_modules:
            return candidate
        if "." not in candidate:
            break
        candidate = candidate.rsplit(".", 1)[0]
    return None


def build_dependency_graph(analyses: list[FileAnalysis]) -> DependencyGraph:
    """Construct a DependencyGraph from scanned file analyses."""
    return DependencyGraph(analyses)


def find_unreferenced_symbols(
    analyses: list[FileAnalysis], include_decorated: bool = False
) -> list[dict]:
    """Find top-level non-dunder symbols not referenced anywhere in the codebase."""
    ref_counts: dict[str, int] = defaultdict(int)
    for a in analyses:
        for ref in a.references:
            ref_counts[ref] += 1

    candidates: list[dict] = []
    for a in analyses:
        if a.rel_path.startswith("tests/") or "/tests/" in a.rel_path:
            continue
        for sym in a.symbols:
            if sym.name.startswith("_") or sym.name == "main":
                continue
            if sym.decorated and not include_decorated:
                continue
            if ref_counts[sym.name] == 0:
                candidates.append(
                    {
                        "module": a.module_name,
                        "file": a.rel_path,
                        "symbol": sym.name,
                        "kind": sym.kind,
                        "line": sym.start_line,
                    }
                )
    return sorted(candidates, key=lambda c: (c["file"], c["line"]))
