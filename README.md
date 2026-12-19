# codeweave

An incremental Python AST code and dependency graph analyzer backed by SQLite, built with zero external runtime dependencies (`Python >= 3.11`).

## What It Does

`codeweave` scans a Python codebase, extracts imports, definitions, references, and cyclomatic complexity using Python's `ast` module, caches parsed file summaries in SQLite by SHA-256 content hash, and answers structural questions about your code:

- **Incremental AST indexing:** Unchanged files are served directly from `.codeweave/index.db` (`cache_hits`); only new or edited files are re-parsed, and deleted files are pruned.
- **Circular dependency detection (`cycles`):** Uses Tarjan's Strongly Connected Components (SCC) algorithm to flag import cycles across modules.
- **Change impact analysis (`impact`):** Computes the direct and transitive blast radius of editing any module or file.
- **Dead-symbol candidate finder (`dead`):** Surfaces top-level public functions and classes not referenced anywhere else in the project.
- **Mermaid & JSON graph export (`graph`):** Outputs an architecture diagram you can paste straight into GitHub Markdown.

## Architecture

```mermaid
flowchart LR
    S["AST Scanner (scanner.py)"] --> C["SQLite SHA-256 Index Cache (cache.py)"]
    C --> G["Dependency Graph & Tarjan SCC (graph.py)"]
    G --> CLI["CLI Commands (cli.py)"]
```

## Quickstart

```bash
# Scan a repository incrementally (first scan parses, second scan hits SQLite cache)
uv run codeweave scan .
uv run codeweave scan .

# Check for circular imports
uv run codeweave cycles .

# See what depends on a module before refactoring it
uv run codeweave impact . codeweave.scanner

# Find unreferenced top-level functions/classes
uv run codeweave dead .

# Export a Mermaid dependency diagram
uv run codeweave graph . --format mermaid
```

Or install in editable mode:

```bash
pip install -e ".[dev]"
codeweave scan .
```

## Running Tests

```bash
uv run --with pytest pytest -v
```

## Planned Milestones

- Function-level call graph edges (in addition to module-level import edges).
- Git diff integration (`codeweave impact --git-diff`) to automatically identify affected tests from uncommitted changes.
- Watch mode (`codeweave watch`) and JSON baseline diffing for CI pull-request checks.
