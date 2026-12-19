"""Command-line interface for codeweave."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from codeweave.cache import index_project
from codeweave.graph import build_dependency_graph, find_unreferenced_symbols


def _cmd_scan(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    analyses, stats = index_project(root, state_dir=args.state_dir)
    graph = build_dependency_graph(analyses)
    total_loc = sum(a.loc for a in analyses)
    total_symbols = sum(len(a.symbols) for a in analyses)
    top_complex = sorted(
        (
            {
                "module": a.module_name,
                "symbol": s.name,
                "complexity": s.complexity,
                "line": s.start_line,
            }
            for a in analyses
            for s in a.symbols
        ),
        key=lambda item: (-item["complexity"], item["module"]),
    )[:5]

    payload = {
        "root": str(root),
        "total_files": stats.total_files,
        "parsed_files": stats.parsed_files,
        "cache_hits": stats.cache_hits,
        "pruned_files": stats.pruned_files,
        "total_loc": total_loc,
        "total_symbols": total_symbols,
        "internal_edges": graph.edge_count(),
        "top_complex_symbols": top_complex,
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print(
        f"Scanned {stats.total_files} file(s) "
        f"(parsed={stats.parsed_files}, cache_hits={stats.cache_hits}, pruned={stats.pruned_files})"
    )
    print(
        f"Totals: {total_loc} LOC | {total_symbols} top-level symbols | "
        f"{graph.edge_count()} internal dependency edges"
    )
    if top_complex:
        print("Highest-complexity symbols:")
        for item in top_complex:
            print(
                f"  - {item['module']}.{item['symbol']} "
                f"(complexity={item['complexity']}, line={item['line']})"
            )
    return 0


def _cmd_cycles(args: argparse.Namespace) -> int:
    analyses, _ = index_project(args.root, state_dir=args.state_dir)
    cycles = build_dependency_graph(analyses).find_cycles()
    if args.json:
        print(json.dumps({"cycles": cycles}, indent=2))
    elif not cycles:
        print("No circular dependencies detected.")
    else:
        print(f"Found {len(cycles)} circular dependency group(s):")
        for idx, group in enumerate(cycles, start=1):
            print(f"  {idx}. {' <-> '.join(group)}")
    return 1 if cycles else 0


def _cmd_impact(args: argparse.Namespace) -> int:
    analyses, _ = index_project(args.root, state_dir=args.state_dir)
    graph = build_dependency_graph(analyses)
    try:
        report = graph.impact_of(args.target)
    except KeyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(
            json.dumps(
                {
                    "target": report.target,
                    "direct_dependents": report.direct_dependents,
                    "transitive_dependents": report.transitive_dependents,
                },
                indent=2,
            )
        )
    else:
        print(f"Impact radius for '{report.target}':")
        print(
            f"  Direct     : {', '.join(report.direct_dependents) or '(none)'}"
        )
        print(
            f"  Transitive : {', '.join(report.transitive_dependents) or '(none)'}"
        )
    return 0


def _cmd_dead(args: argparse.Namespace) -> int:
    analyses, _ = index_project(args.root, state_dir=args.state_dir)
    dead = find_unreferenced_symbols(
        analyses, include_decorated=args.include_decorated
    )
    if args.json:
        print(json.dumps({"unreferenced": dead}, indent=2))
    elif not dead:
        print("No unreferenced public symbols found.")
    else:
        print(f"Found {len(dead)} unreferenced symbol candidate(s):")
        for item in dead:
            print(
                f"  - {item['file']}:{item['line']}  {item['kind']} {item['symbol']}"
            )
    return 0


def _cmd_graph(args: argparse.Namespace) -> int:
    analyses, _ = index_project(args.root, state_dir=args.state_dir)
    graph = build_dependency_graph(analyses)
    if args.format == "mermaid":
        print(graph.to_mermaid())
    else:
        print(
            json.dumps(
                {k: sorted(v) for k, v in sorted(graph.edges.items())}, indent=2
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="codeweave",
        description="Incremental Python AST code and dependency graph analyzer.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in [
        ("scan", "Incrementally index a Python repo and summarize metrics."),
        ("cycles", "Detect circular module dependencies using Tarjan SCC."),
        ("dead", "Find unreferenced top-level functions and classes."),
        ("graph", "Export the internal module dependency graph."),
    ]:
        p = sub.add_parser(name, help=help_text)
        p.add_argument("root", nargs="?", default=".", help="Repository root path.")
        p.add_argument("--state-dir", help="Optional cache directory for SQLite index.")
        if name == "dead":
            p.add_argument(
                "--include-decorated",
                action="store_true",
                help="Include decorated functions/classes.",
            )
        if name == "graph":
            p.add_argument(
                "--format",
                choices=("mermaid", "json"),
                default="mermaid",
                help="Output format.",
            )
        else:
            p.add_argument("--json", action="store_true", help="Emit JSON output.")

    p_imp = sub.add_parser(
        "impact", help="Compute direct and transitive dependents of a module or file."
    )
    p_imp.add_argument("root", help="Repository root path.")
    p_imp.add_argument("target", help="Module name (e.g. pkg.mod) or relative path.")
    p_imp.add_argument("--state-dir", help="Optional cache directory for SQLite index.")
    p_imp.add_argument("--json", action="store_true", help="Emit JSON output.")

    sub._name_parser_map["scan"].set_defaults(func=_cmd_scan)
    sub._name_parser_map["cycles"].set_defaults(func=_cmd_cycles)
    sub._name_parser_map["dead"].set_defaults(func=_cmd_dead)
    sub._name_parser_map["graph"].set_defaults(func=_cmd_graph)
    p_imp.set_defaults(func=_cmd_impact)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
