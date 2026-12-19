"""Tests for AST scanning, incremental SQLite caching, cycles, impact, dead code, and CLI."""

import json
from pathlib import Path

from codeweave.cache import index_project
from codeweave.cli import main
from codeweave.graph import build_dependency_graph, find_unreferenced_symbols


def _write_sample_repo(root: Path) -> None:
    pkg = root / "src" / "samplepkg"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "core.py").write_text(
        "def helper(x):\n"
        "    if x > 0:\n"
        "        return x * 2\n"
        "    return 0\n\n"
        "def unused_fn():\n"
        "    return 99\n",
        encoding="utf-8",
    )
    (pkg / "service.py").write_text(
        "from .core import helper\n\n"
        "def run_service(n):\n"
        "    return helper(n)\n",
        encoding="utf-8",
    )
    (pkg / "app.py").write_text(
        "from samplepkg.service import run_service\n\n"
        "def main():\n"
        "    return run_service(5)\n",
        encoding="utf-8",
    )


def test_incremental_index_cache_hits_and_invalidation(tmp_path):
    _write_sample_repo(tmp_path)
    state_dir = tmp_path / ".codeweave"

    analyses1, stats1 = index_project(tmp_path, state_dir=state_dir)
    assert stats1.total_files == 4
    assert stats1.parsed_files == 4
    assert stats1.cache_hits == 0

    analyses2, stats2 = index_project(tmp_path, state_dir=state_dir)
    assert stats2.total_files == 4
    assert stats2.parsed_files == 0
    assert stats2.cache_hits == 4
    assert len(analyses2) == len(analyses1)

    # Modify one file -> only that file is re-parsed.
    core_file = tmp_path / "src" / "samplepkg" / "core.py"
    core_file.write_text(core_file.read_text(encoding="utf-8") + "\n# edit\n", encoding="utf-8")
    _, stats3 = index_project(tmp_path, state_dir=state_dir)
    assert stats3.parsed_files == 1
    assert stats3.cache_hits == 3


def test_impact_analysis_and_dead_symbols(tmp_path):
    _write_sample_repo(tmp_path)
    analyses, _ = index_project(tmp_path, state_dir=tmp_path / ".codeweave")
    graph = build_dependency_graph(analyses)

    assert graph.find_cycles() == []
    impact = graph.impact_of("samplepkg.core")
    assert impact.direct_dependents == ["samplepkg.service"]
    assert impact.transitive_dependents == ["samplepkg.app", "samplepkg.service"]

    dead = find_unreferenced_symbols(analyses)
    assert [d["symbol"] for d in dead] == ["unused_fn"]


def test_cycle_detection_and_cli(tmp_path, capsys):
    _write_sample_repo(tmp_path)
    pkg = tmp_path / "src" / "samplepkg"
    (pkg / "alpha.py").write_text("from samplepkg import beta\n", encoding="utf-8")
    (pkg / "beta.py").write_text("from samplepkg import alpha\n", encoding="utf-8")

    state_dir = tmp_path / ".codeweave"
    assert main(["scan", str(tmp_path), "--state-dir", str(state_dir), "--json"]) == 0
    scan_data = json.loads(capsys.readouterr().out)
    assert scan_data["total_files"] == 6

    assert main(["cycles", str(tmp_path), "--state-dir", str(state_dir), "--json"]) == 1
    cycle_data = json.loads(capsys.readouterr().out)
    assert cycle_data["cycles"] == [["samplepkg.alpha", "samplepkg.beta"]]

    assert main(["graph", str(tmp_path), "--state-dir", str(state_dir), "--format", "mermaid"]) == 0
    mermaid = capsys.readouterr().out
    assert "flowchart LR" in mermaid
