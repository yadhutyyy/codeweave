"""SQLite incremental AST index cache keyed by file SHA-256."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from codeweave.scanner import (
    FileAnalysis,
    SymbolInfo,
    analyze_file,
    discover_python_files,
)

_SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS file_index (
    rel_path TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    module_name TEXT NOT NULL,
    loc INTEGER NOT NULL,
    imports_json TEXT NOT NULL,
    symbols_json TEXT NOT NULL,
    refs_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


@dataclass(slots=True)
class IndexStats:
    """Summary of an incremental repository scan."""

    total_files: int
    parsed_files: int
    cache_hits: int
    pruned_files: int


class IndexCache:
    """Persists AST analysis records in SQLite for fast incremental rescans."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def load_all(self) -> dict[str, FileAnalysis]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM file_index").fetchall()
        result: dict[str, FileAnalysis] = {}
        for row in rows:
            result[row["rel_path"]] = FileAnalysis(
                rel_path=row["rel_path"],
                module_name=row["module_name"],
                sha256=row["sha256"],
                loc=row["loc"],
                imports=json.loads(row["imports_json"]),
                symbols=[SymbolInfo(**s) for s in json.loads(row["symbols_json"])],
                references=json.loads(row["refs_json"]),
            )
        return result

    def upsert_many(self, analyses: list[FileAnalysis]) -> None:
        if not analyses:
            return
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rows = [
            (
                a.rel_path,
                a.sha256,
                a.module_name,
                a.loc,
                json.dumps(a.imports),
                json.dumps([s for s in a.to_dict()["symbols"]]),
                json.dumps(a.references),
                now,
            )
            for a in analyses
        ]
        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO file_index (
                    rel_path, sha256, module_name, loc,
                    imports_json, symbols_json, refs_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rel_path) DO UPDATE SET
                    sha256=excluded.sha256,
                    module_name=excluded.module_name,
                    loc=excluded.loc,
                    imports_json=excluded.imports_json,
                    symbols_json=excluded.symbols_json,
                    refs_json=excluded.refs_json,
                    updated_at=excluded.updated_at
                """,
                rows,
            )

    def delete_paths(self, rel_paths: list[str]) -> None:
        if not rel_paths:
            return
        with self._connect() as conn:
            conn.executemany(
                "DELETE FROM file_index WHERE rel_path = ?",
                [(p,) for p in rel_paths],
            )


def index_project(
    root: Path | str, state_dir: Path | str | None = None
) -> tuple[list[FileAnalysis], IndexStats]:
    """Incrementally scan `root`, re-parsing only new or modified Python files."""
    root_path = Path(root).resolve()
    db_path = (
        Path(state_dir) / "index.db"
        if state_dir is not None
        else root_path / ".codeweave" / "index.db"
    )
    cache = IndexCache(db_path)
    cached = cache.load_all()

    has_src_layout = (root_path / "src").is_dir()
    files = discover_python_files(root_path)
    disk_rel_paths: set[str] = set()
    to_upsert: list[FileAnalysis] = []
    analyses: list[FileAnalysis] = []
    cache_hits = 0

    for path in files:
        rel = path.relative_to(root_path).as_posix()
        disk_rel_paths.add(rel)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        existing = cached.get(rel)
        if existing is not None and existing.sha256 == digest:
            analyses.append(existing)
            cache_hits += 1
        else:
            parsed = analyze_file(path, root_path, has_src_layout=has_src_layout)
            analyses.append(parsed)
            to_upsert.append(parsed)

    stale_paths = [p for p in cached if p not in disk_rel_paths]
    cache.upsert_many(to_upsert)
    cache.delete_paths(stale_paths)

    stats = IndexStats(
        total_files=len(analyses),
        parsed_files=len(to_upsert),
        cache_hits=cache_hits,
        pruned_files=len(stale_paths),
    )
    return analyses, stats
