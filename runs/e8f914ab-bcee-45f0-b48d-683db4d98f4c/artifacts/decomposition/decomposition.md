# Task Decomposition: Collect and Resolve Direct Python Import Edges (CD-7)

## 1. Summary

CD-7 delivers Dogwatch's V1 static Python import collector (`dogwatch.collector`) inside `scanner/`, discovering local regular and implicit namespace modules into an immutable `LocalModuleIndex` (preserving excluded modules as boundary targets while skipping them as scan sources), safely reading and parsing static `.py` source bytes across all lexical scopes and positive `TYPE_CHECKING` guards without importing or executing project code, resolving absolute, relative, aliased, wildcard, and `from <package> import <submodule>` forms with 1-indexed per-alias `(line, column)` evidence, emitting deterministic `source-unreadable`, `source-syntax-invalid`, and `import-unresolvable` [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L18-L22) records through [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84), documenting unsupported dynamic imports in [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md), and pinning every supported resolution form in a deterministic fixture matrix (grounded in [7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md) and [9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md)). The work is partitioned into **six single-session implementation units across four execution waves** aligned with the architecture's pipeline boundaries: Wave 1 establishes shared collector value types and diagnostic ID constants (`collector-model-and-diagnostics`), unlocking parallel implementation in Wave 2 of filesystem discovery/bounded I/O (`collector-discovery`) and static AST parsing (`collector-parser`) with strictly disjoint file scopes, converging in Wave 3 to assemble PEP 328 and `LocalModuleIndex` target resolution (`collector-resolver`), and fanning out again in Wave 4 across CLI/isolation/documentation wiring (`cli-scan-and-isolation`) and the static resolution fixture matrix (`collector-fixture-matrix`) with zero overlapping write paths and green `make lint-scanner`, `make test-scanner`, and `make test-fixtures` checks at the end of every unit.

---

## 2. Implementation Units

### `collector-model-and-diagnostics`

- **`task_id`**: `collector-model-and-diagnostics`
- **Title**: Register collection diagnostic IDs and implement immutable collector domain models
- **Ticket & Frozen-Spec Traceability**:
  - Ticket: `[Ticket]`, `[AC-1]`, `[AC-2]`, `[AC-3]`, `[AC-5]`
  - Frozen Spec: `US-1`, `US-2`, `US-3`, `FR-001`, `FR-012`, `FR-013`, `FR-016`, `Key Entities` (`DiscoveredModule`, `LocalModuleIndex`, `ImportEdge`, `CollectionResult`), `SC-002`, `SC-003`, `SC-005`
- **Architecture & Contract Traceability**:
  - Architecture: [design/architecture.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture.md) `§3.1` (*Diagnostic Registry*), `§3.2` (*Collector Domain Model*), `§4` (*Data Model*), `§6` (*Error Taxonomy & Diagnostic Codes*, *Determinism & Idempotency*)
  - Architecture Contracts: [design/architecture_contracts.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture_contracts.md) `IC-3` (`LocalModuleIndex`), `IC-7` (`dogwatch.diagnostics`), `DC-2` (`DiscoveredModule`), `DC-3` (`LocalModuleIndex`), `DC-6` (`ImportEdge`), `DC-7` (`Diagnostic`), `DC-8` (`CollectionResult`), `BI-01`, `BI-02`
- **Files Owned & Write-Scope Hints**:
  - **Modify**:
    - [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py) — add `SOURCE_UNREADABLE: Final[str] = "source-unreadable"` and `IMPORT_UNRESOLVABLE: Final[str] = "import-unresolvable"` alongside [`SOURCE_SYNTAX_INVALID`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L10); keep zero `dogwatch.*` imports (`BI-01`).
    - [scanner/tests/test_diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_diagnostics.py) — extend [`test_scanner_diagnostic_id_constants`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_diagnostics.py#L98-L108) and rendering/sorting assertions to cover `SOURCE_UNREADABLE` and `IMPORT_UNRESOLVABLE`.
  - **Create**:
    - [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) — initial subpackage facade re-exporting `CollectionResult`, `DiscoveredModule`, `ImportEdge`, and `LocalModuleIndex` from `dogwatch.collector.model` (`__all__` extended in Wave 3 by `collector-resolver` with `collect_python_imports`).
    - [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py) — `@dataclass(frozen=True)` definitions for `DiscoveredModule`, `LocalModuleIndex` (`__contains__`, hash-seed-independent sorted `__iter__`, `__len__`, `__bool__`), `ImportEdge`, `CollectionResult`, and canonical sort-key helpers (`(m.module_name)` and `(e.path, e.line, e.column, e.source_module, e.target_module, e.qualified_name, e.type_checking)`).
    - [scanner/tests/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/__init__.py) — empty `0`-byte test package marker matching [scanner/tests/openapi/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/openapi/__init__.py).
    - [scanner/tests/collector/test_model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_model.py) — unit tests for model immutability, canonical sort ordering, `LocalModuleIndex` membership/iteration determinism, and [`Locator`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L30-L37) field compatibility.
  - **Must Not Touch**: [scanner/src/dogwatch/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/__init__.py), [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py), [scanner/src/dogwatch/config.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py), [scanner/src/dogwatch/report.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py), `fixtures/**`, `api/**`, `web/**`.
- **Success Criteria**:
  - `SOURCE_SYNTAX_INVALID`, `SOURCE_UNREADABLE`, and `IMPORT_UNRESOLVABLE` are exported from [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py) with exact kebab-case values `"source-syntax-invalid"`, `"source-unreadable"`, and `"import-unresolvable"`, and `GRAPH["diagnostics"] == set()` holds in [`test_module_structure.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_module_structure.py#L51-L52).
  - `DiscoveredModule`, `LocalModuleIndex`, `ImportEdge`, and `CollectionResult` raise `dataclasses.FrozenInstanceError` on attribute mutation and match every field name and type in `DC-2`, `DC-3`, `DC-6`, and `DC-8` under `mypy --strict`.
  - `LocalModuleIndex` supports `O(1)` `in` checks (returning `False` without raising for non-`str` objects), `len()`, `bool()`, and `list(index)` strictly sorted ascending regardless of `PYTHONHASHSEED`.
  - Canonical sort helpers order `DiscoveredModule` by `module_name` and `ImportEdge` by `(path, line, column, source_module, target_module, qualified_name, type_checking)`.
  - `make lint-scanner`, `make test-scanner`, and `make test-fixtures` pass with exit code `0`.

---

### `collector-discovery`

- **`task_id`**: `collector-discovery`
- **Title**: Implement package filesystem discovery, local module indexing, and bounded source reading
- **Ticket & Frozen-Spec Traceability**:
  - Ticket: `[Ticket]`, `[AC-2]`, `[AC-3]`
  - Frozen Spec: `US-1` (Scenarios 1, 2), `US-2` (Scenarios 1, 3), `US-3` (Scenario 2), `FR-001`, `FR-002`, `FR-003`, `FR-008` (`is_package` detection), `FR-010`, `FR-013`, `FR-016`, `Edge Cases` (package/module disk collisions, excluded broken files, symlinks/non-regular files/stubs/bytecode/hidden dirs/virtualenvs/migrations, empty files), `Assumptions` (bounded `10 MiB` reads), `SC-002`, `SC-003`, `SC-004`, `SC-005`
- **Architecture & Contract Traceability**:
  - Architecture: [design/architecture.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture.md) `§3.3` (*Package Discovery & Bounded Source Reader*), `§4.2` (`DiscoveredModule`), `§4.3` (`LocalModuleIndex`), `§5` (*Interaction Topology*), `§6` (*Trust Boundary, Isolation & Resource Limits*, *Determinism & Idempotency*)
  - Architecture Contracts: [design/architecture_contracts.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture_contracts.md) `IC-4` (`MAX_SOURCE_BYTES`, `SourceFile`, `discover_packages`, `read_source_bytes`), `DC-1`–`DC-4`, `DC-7`, `BI-01`–`BI-05`, `BI-11`
- **Files Owned & Write-Scope Hints**:
  - **Create**:
    - [scanner/src/dogwatch/collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py) — `MAX_SOURCE_BYTES: Final[int] = 10 * 1024 * 1024`, `@dataclass(frozen=True) class SourceFile`, `discover_packages(cfg: DogwatchConfig)`, and `read_source_bytes(source_file: SourceFile)`.
    - [scanner/tests/collector/test_discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_discovery.py) — unit tests for regular and implicit PEP 420 namespace package discovery, exclusion target retention (`BI-05`), disk collision precedence (`DC-2`), built-in skip rules, migration stem retention (`0001_initial.py`), unreadable files/directories, non-regular files (FIFOs), oversize (`> 10 MiB`) files, symlink skipping, and zero host-path leakage.
  - **Read-Only Dependencies**: [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60), [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L48), [`ExclusionDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L15-L17), [`matches`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L66-L67), [`is_identifier`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/_validate.py#L31-L32), [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L18-L22), `SOURCE_UNREADABLE`, and `dogwatch.collector.model`.
  - **Must Not Touch**: [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py), [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py), [scanner/src/dogwatch/collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py), [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py), [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py), `fixtures/**`.
- **Success Criteria**:
  - `discover_packages(cfg)` traverses only non-symlink directories within `<config_dir>/<decl.root>/<decl.name>` via sorted `os.scandir` calls receiving full `str` paths (never `os.listdir` or `dir_fd` basenames), indexing regular packages (`__init__.py`), implicit namespace packages (`path=None, is_package=True, is_excluded=False`), leaf `.py` modules, and single-segment non-identifier `.py` stems (`0001_initial.py`), while silently skipping symlinks, hidden names (`.` prefix), `__pycache__`, `site-packages`, directories containing `pyvenv.cfg`, non-identifier subdirectory names (`*.egg-info`, `*.dist-info`, hyphenated/keyword dirs), `.pyi`/`.pyc`/`.pyo` files, and multi-dot stems (`foo.bar.py`).
  - Paths matched by `cfg.exclusions` via [`dogwatch.exclude.matches`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L66-L67) remain in `LocalModuleIndex` and `DiscoveredModule` (`is_excluded=True`) and are omitted from `source_files` so they are never opened (`BI-05`).
  - Collision precedence (`DC-2`) indexes `pkg.foo` with `is_package=True, path=".../foo/__init__.py"` when both `foo/__init__.py` and `foo.py` exist (emitting `SourceFile` records for both non-excluded `.py` files), and retains `is_package=False, path=".../foo.py"` when `foo.py` coexists with namespace directory `foo/` while still traversing `foo/` for `pkg.foo.<child>`.
  - `read_source_bytes(source_file)` opens via `os.open(fs_path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))`, validates `stat.S_ISREG(st.st_mode)` without blocking on FIFOs, enforces `MAX_SOURCE_BYTES` (`10 MiB`), closes `fd` in `finally`, and returns `Diagnostic(source="dogwatch", id="source-unreadable", severity="error", message=...)` matching `IC-4` templates with zero host-path leakage (`BI-04`, `BI-11`).
  - `make lint-scanner`, `make test-scanner`, and `make test-fixtures` pass with exit code `0`.

---

### `collector-parser`

- **`task_id`**: `collector-parser`
- **Title**: Implement safe static Python source parser and lexically scoped AST import extractor
- **Ticket & Frozen-Spec Traceability**:
  - Ticket: `[Ticket]`, `[AC-1]`, `[AC-3]`, `[AC-4]`, `[AC-5]`
  - Frozen Spec: `US-1` (Scenarios 1, 3, 4, 5), `US-3` (Scenarios 1, 4), `US-4` (Scenario 1), `FR-003`, `FR-004`, `FR-005`, `FR-007`, `FR-010`, `FR-011`, `FR-012`, `FR-016`, `FR-017`, `Edge Cases` (multi-item/multiline coordinates, negative/compound/`else` `TYPE_CHECKING`, PEP 263/BOMs/null bytes across Python 3.11–3.14, empty/comment-only files), `SC-001`, `SC-003`, `SC-004`, `SC-005`
- **Architecture & Contract Traceability**:
  - Architecture: [design/architecture.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture.md) `§3.4` (*Safe Static Source Parser & Scoped AST Extractor*), `§5` (*Interaction Topology*), `§6` (*Error Taxonomy & Diagnostic Codes*, *Trust Boundary, Isolation & Resource Limits*)
  - Architecture Contracts: [design/architecture_contracts.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture_contracts.md) `IC-5` (`RawImportItem`, `parse_static_imports`), `DC-5` (`RawImportItem`), `DC-7` (`Diagnostic`), `BI-01`–`BI-03`, `BI-09`, `BI-10`, `BI-11`
- **Files Owned & Write-Scope Hints**:
  - **Create**:
    - [scanner/src/dogwatch/collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py) — `@dataclass(frozen=True) class RawImportItem` and `parse_static_imports(rel_path: str, raw_bytes: bytes) -> tuple[RawImportItem, ...] | Diagnostic`.
    - [scanner/tests/collector/test_parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_parser.py) — unit tests covering direct/from/wildcard/multi-item/parenthesized-multiline imports, per-alias 1-indexed `(line, column)` coordinates, all statement scopes, positive vs. negative/compound/`else`/shadowed/aliased `TYPE_CHECKING` guards, dynamic import non-guessing, PEP 263 cookies, UTF-16/UTF-32 BOMs, `\x00` bytes, syntax/indentation/recursion/memory faults, and zero code execution.
  - **Read-Only Dependencies**: Python stdlib (`ast`, `io`, `tokenize`), [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L18-L22), `SOURCE_SYNTAX_INVALID`, and `dogwatch.collector.model` (if needed per `BI-01`).
  - **Must Not Touch**: [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py), [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py), [scanner/src/dogwatch/collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py), [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py), [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py), `fixtures/**`.
- **Success Criteria**:
  - `parse_static_imports` rejects UTF-16/UTF-32 BOMs and embedded `\x00` bytes up front, validates PEP 263 cookies and codec decoding via `tokenize.detect_encoding(io.BytesIO(raw_bytes).readline)`, and wraps `ast.parse(raw_bytes, filename=rel_path)` in `(SyntaxError, ValueError, UnicodeError, LookupError, RecursionError, MemoryError)` returning `Diagnostic(source="dogwatch", id="source-syntax-invalid", severity="error", message=...)` per `IC-5` message templates with identical behavior across CPython 3.11–3.14 and zero host-path leakage (`BI-11`).
  - Recursively extracts `RawImportItem` records in lexical encounter order across `Module`, `FunctionDef`, `AsyncFunctionDef`, `ClassDef`, `If`, `For`, `AsyncFor`, `While`, `With`, `AsyncWith`, `Try`, `TryStar`, and `Match`, recording `line = alias.lineno >= 1`, `column = alias.col_offset + 1 >= 1`, `stmt_line = node.lineno >= 1`, `stmt_col = node.col_offset + 1 >= 1`, and canonical `alias.name` (ignoring `alias.asname`) (`FR-017`, `BI-10`).
  - Sets `type_checking = True` iff inside `If.body` of a positive guard resolving through active lexical bindings to `typing.TYPE_CHECKING` or `typing_extensions.TYPE_CHECKING` (including `import typing as t` -> `if t.TYPE_CHECKING:`, `from typing import TYPE_CHECKING as TC` -> `if TC:`, and `from typing import *`), and sets `type_checking = False` in `orelse` (`elif`/`else`), `if not TYPE_CHECKING:`, compound `and`/`or` guards, `if False:`, unimported `TYPE_CHECKING`, or locally shadowed/rebound identifiers (`BI-09`).
  - Emits `0` `RawImportItem` records and `0` diagnostics for `__import__`, `importlib.import_module`, `exec`, `eval`, `__all__`, and string literals, and never executes top-level `raise RuntimeError(...)` statements (`BI-03`, `BI-09`).
  - `make lint-scanner`, `make test-scanner`, and `make test-fixtures` pass with exit code `0`.

---

### `collector-resolver`

- **`task_id`**: `collector-resolver`
- **Title**: Implement PEP 328 / LocalModuleIndex import resolver and public collection coordinator
- **Ticket & Frozen-Spec Traceability**:
  - Ticket: `[Ticket]`, `[AC-1]`, `[AC-2]`, `[AC-3]`, `[AC-5]`
  - Frozen Spec: `US-1` (Scenarios 1–5), `US-2` (Scenarios 1–4), `US-3` (Scenarios 1–4), `FR-001`, `FR-002`, `FR-004`–`FR-010`, `FR-012`, `FR-013`, `FR-016`, `FR-017`, `Edge Cases` (boundary relative imports in `__init__.py` vs. leaf modules, excluded broken target files, duplicate target imports in one module), `SC-001`, `SC-002`, `SC-003`, `SC-005`
- **Architecture & Contract Traceability**:
  - Architecture: [design/architecture.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture.md) `§3.5` (*Import Resolver & Collection Coordinator*), `§4.4` (`ImportEdge`), `§4.5` (`CollectionResult`), `§5` (*Interaction Topology*)
  - Architecture Contracts: [design/architecture_contracts.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture_contracts.md) `IC-2` (`collect_python_imports`), `IC-6` (`resolve_file_imports`), `DC-6` (`ImportEdge`), `DC-7` (`Diagnostic`), `DC-8` (`CollectionResult`), `BI-01`, `BI-02`, `BI-05`–`BI-11`
- **Files Owned & Write-Scope Hints**:
  - **Create**:
    - [scanner/src/dogwatch/collector/resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/resolver.py) — `resolve_file_imports(source_file, items, module_index)` and `collect_python_imports(cfg: DogwatchConfig) -> CollectionResult`.
    - [scanner/tests/collector/test_resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_resolver.py) — unit and full-pipeline tests for `resolve_file_imports` and `collect_python_imports`, verifying submodule vs. attribute vs. excluded submodule vs. external package disambiguation, cross-package discovery order independence (`BI-06`), PEP 328 relative anchors (`__init__.py` vs. `<stem>.py`), single-diagnostic-per-statement `import-unresolvable` emission (`BI-08`), `from __future__` skipping, wildcard imports, duplicate-edge preservation, sibling continuity under mixed read/parse/resolve faults, and subpackage DAG/stdlib-only invariants (`BI-01`, `BI-02`).
  - **Modify (Authorized Sequential Handoff Seam)**:
    - [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) — add `collect_python_imports` import and set `__all__ = ["CollectionResult", "DiscoveredModule", "ImportEdge", "LocalModuleIndex", "collect_python_imports"]` (`IC-2`).
  - **Read-Only Dependencies**: [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60), [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129), [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L18-L22), `IMPORT_UNRESOLVABLE`, `dogwatch.collector.model`, `dogwatch.collector.discovery`, and `dogwatch.collector.parser`.
  - **Must Not Touch**: [scanner/src/dogwatch/collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py), [scanner/src/dogwatch/collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py), [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py), [scanner/src/dogwatch/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/__init__.py), [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py), `fixtures/**`.
- **Success Criteria**:
  - `collect_python_imports(cfg)` completes `discover_packages(cfg)` across all declared `cfg.packages` before resolving imports in any file (`BI-06`), returning `CollectionResult` with canonically sorted `modules`, `edges`, and [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129)-ordered `diagnostics`.
  - Direct `import` items emit `target_module == qualified_name == item.imported_name`; `from __future__ import ...` emits `0` edges and `0` diagnostics; `from <base> import *` emits `target_module == qualified_name == base`; and `from <base> import <name>` emits `target_module == qualified_name == f"{base}.{name}"` when `f"{base}.{name}" in module_index` (including excluded local submodules and implicit namespace packages) and `(target_module=base, qualified_name=f"{base}.{name}")` otherwise (`BI-05`, `BI-07`).
  - Relative `from` imports (`level >= 1`) anchor at `parts` for `__init__.py` (`is_package=True`) and `parts[:-1]` for `<stem>.py` (`is_package=False`); when `keep < 1`, `resolve_file_imports` emits `0` edges and exactly `1` `Diagnostic(source="dogwatch", id="import-unresolvable", severity="error", message=f"{source_file.path}:{item.stmt_line}: relative import climbs above top-level package '{source_file.top_package}'")` per `(stmt_line, stmt_col)` statement while continuing to resolve remaining imports in the file and project (`BI-08`).
  - Every `.py` file under `scanner/src/dogwatch/collector/` imports only `sys.stdlib_module_names | {"dogwatch"}` and respects the internal subpackage DAG in `BI-01` and `BI-02`.
  - `make lint-scanner`, `make test-scanner`, and `make test-fixtures` pass with exit code `0`.

---

### `cli-scan-and-isolation`

- **`task_id`**: `cli-scan-and-isolation`
- **Title**: Wire collector into CLI scan seam, update package-scoped isolation tests, and document V1 Python guarantees
- **Ticket & Frozen-Spec Traceability**:
  - Ticket: `[Ticket]`, `[AC-3]`, `[AC-4]`
  - Frozen Spec: `US-3` (Scenario 5), `US-4` (Scenario 2), `FR-002`, `FR-003`, `FR-009`, `FR-010`, `FR-011`, `FR-015`, `FR-016`, `Clarification Decisions` (`q-cli-scan-integration`, `q-collection-diagnostic-ids`), `SC-003`, `SC-004`, `SC-005`
- **Architecture & Contract Traceability**:
  - Architecture: [design/architecture.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture.md) `§1` (*Summary*), `§3.6` (*CLI Scan Seam*), `§3.7` (*Documentation & Fixture Matrix*), `§5` (*Interaction Topology*), `§6` (*Trust Boundary, Isolation & Resource Limits*, *Documentation & Fixture Matrix*)
  - Architecture Contracts: [design/architecture_contracts.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture_contracts.md) `IC-1` (`dogwatch.cli.scan`), `BI-01`, `BI-03`–`BI-05`, `BI-11`, `BI-12`, `§5` (*Versioning & Compatibility*)
- **Files Owned & Write-Scope Hints**:
  - **Modify**:
    - [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py) — update [`scan(cfg: DogwatchConfig)`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) to call `collect_python_imports(cfg)` and return `((), result.diagnostics)`, preserving exact function signature and module placement.
    - [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py) — update CD-6's pre-collector no-file-open assertions ([`test_minimal_never_opens_lists_or_imports_package_directory`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L84-L102) and [`test_full_surface_lists_only_package_directories_and_opens_no_file_there`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L105-L128)) and add symlink/out-of-package tests enforcing package-scoped read-only isolation (`os.scandir` strictly under declared `<root>/<name>`, `0` `os.listdir` calls, read-only file opens strictly on non-excluded `.py` files under `<root>/<name>`, `0` opens on excluded `src/bookshop/legacy/**` files, `0` symlink traversals/opens, `0` out-of-package opens, `0` imported user modules in `sys.modules`, `0` network connections).
    - [scanner/tests/test_cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py) — add end-to-end `dogwatch check` tests verifying that real `source-syntax-invalid`, `source-unreadable`, and `import-unresolvable` faults write a schema-valid `0.3` JSON report with `status = "inconclusive"`, `findings = []`, canonically sorted `diagnostics`, mirrored `dogwatch:<id>: <message>\n` lines on `stderr`, and exit code `2` while sibling valid files do not crash the scan, plus an automated documentation check against [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md) (`SC-004`).
    - [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md) — document V1 Python static-import scanner guarantees grounded in [7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md) `§2.13` (direct static imports across all lexical scopes including positive `TYPE_CHECKING` blocks are scanned; dynamic imports and runtime module loading such as `importlib.import_module`, `__import__`, `exec`/`eval`, plugin/entry-point loaders, `sys.modules`/`sys.path` mutation, `.pyi` stubs, and imports inside excluded or out-of-package files are unsupported outside the V1 guarantee).
  - **Must Not Touch**: [scanner/src/dogwatch/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/__init__.py), `scanner/src/dogwatch/collector/**`, `scanner/tests/collector/**`, [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml), `fixtures/**` (repo-root golden files must stay byte-identical per `BI-12`), `api/**`, `web/**`.
- **Success Criteria**:
  - [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) preserves `(cfg: DogwatchConfig) -> tuple[tuple[Finding, ...], tuple[Diagnostic, ...]]` ([`test_scan_seam_signature_and_default_result`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py#L1109-L1115) passes) and surfaces collector error diagnostics through `dogwatch check` with `status == "inconclusive"` and exit code `2` (`IC-1`, `US-3.5`).
  - [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py) verifies package-scoped read-only isolation on `minimal`, `full-surface`, symlinked paths, and out-of-package sibling files without opening excluded `src/bookshop/legacy/**` files or importing project modules (`BI-03`–`BI-05`).
  - [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md) explicitly states that dynamic imports and runtime module loading are unsupported outside the V1 guarantee and that static `TYPE_CHECKING` imports are scanned (`AC-4`, `FR-011`, `SC-004`).
  - Peak child RSS in [`test_resources.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_resources.py#L16-L38) stays `<= 200 MB`, and `git diff --exit-code fixtures/` confirms [fixtures/minimal/expected-report.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/minimal/expected-report.json) and [fixtures/full-surface/expected-report.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/full-surface/expected-report.json) are byte-for-byte unchanged (`BI-12`).
  - `make lint-scanner`, `make test-scanner`, and `make test-fixtures` pass with exit code `0`.

---

### `collector-fixture-matrix`

- **`task_id`**: `collector-fixture-matrix`
- **Title**: Build deterministic Python import-resolution fixture matrix and cross-variant golden harness
- **Ticket & Frozen-Spec Traceability**:
  - Ticket: `[Ticket]`, `[AC-1]`, `[AC-2]`, `[AC-4]`, `[AC-5]`
  - Frozen Spec: `US-1` (Scenarios 1–5), `US-2` (Scenarios 1–4), `US-4` (Scenario 1), `US-5` (Scenario 1), `FR-002`, `FR-004`–`FR-008`, `FR-011`, `FR-013`, `FR-014`, `FR-017`, `Assumptions` (*Fixture suite location for AC-5*, *Zero new runtime dependencies*), `SC-001`, `SC-002`, `SC-004`, `SC-005`
- **Architecture & Contract Traceability**:
  - Architecture: [design/architecture.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture.md) `§2` (*Technology Choices*), `§3.7` (*Documentation & Fixture Matrix*), `§6` (*Determinism & Idempotency*, *Documentation & Fixture Matrix*)
  - Architecture Contracts: [design/architecture_contracts.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture_contracts.md) `IC-2` (`collect_python_imports`), `DC-2`, `DC-3`, `DC-6`, `DC-7`, `DC-8`, `BI-02`, `BI-05`–`BI-12`
- **Files Owned & Write-Scope Hints**:
  - **Modify**:
    - [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml) — configure tool-only exclusions (`[tool.ruff] extend-exclude = ["tests/collector/fixtures"]`, `[tool.mypy] exclude = ["^tests/collector/fixtures/"]`, and `[tool.pytest.ini_options] norecursedirs = ["fixtures"]`) so static `.py` fixture trees containing intentional wildcards, multi-item `import a, b`, unused aliases, exact multiline coordinates, and excluded broken syntax files are never reformatted, lint-rejected, typecheck-imported, or collected by `pytest`; keep `[project] dependencies = ["pyyaml==6.0.3"]` unchanged (`BI-02`).
  - **Create**:
    - `scanner/tests/collector/fixtures/README.md` — documents the Python import-resolution fixture matrix layout, pinned expected JSON schema, and determinism guarantees (mirroring [scanner/tests/openapi/fixtures/README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/openapi/fixtures/README.md)).
    - `scanner/tests/collector/fixtures/**` — static Python fixture trees (`dogwatch.toml`, package `.py` trees, and pinned canonical expected JSON outputs for `module_index`, `modules`, `edges`, and `diagnostics`) covering every supported resolution form in `FR-014` / `AC-5`: top-level absolute module/submodule imports, multi-item `import a, b`, parenthesized multiline `from ... import (...)`, single-dot and multi-dot relative imports across regular modules, `__init__.py`, and implicit PEP 420 namespace subpackages, `import ... as` and `from ... import ... as` aliases, `from <package> import <submodule>` vs. `<attribute>` disambiguation (including excluded local submodules with broken syntax and external stdlib/third-party symbols), wildcard `from ... import *`, `from __future__ import annotations`, nested lexical scopes (`def`, `async def`, `class`, `if`/`elif`/`else`, loops, `with`, `try`/`except`/`finally`, `match`/`case`), positive vs. negative/compound/`else` static `TYPE_CHECKING` blocks (including `typing_extensions` and local aliases), duplicate target imports in one file, dynamic-import non-guessing (`importlib.import_module`, `__import__`, `exec`, `eval`, `__all__`), and `import-unresolvable` / `source-syntax-invalid` diagnostics.
    - [scanner/tests/collector/test_fixture_matrix.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_fixture_matrix.py) — runs both an unmarked in-process verification pass (executed by `make test-scanner` across CPython 3.11, 3.12, 3.13, and 3.14 in CI) and `@pytest.mark.golden` subprocess sweeps (executed by `make test-fixtures`) invoking `collect_python_imports` across all 5 `(TZ, LC_ALL, LANG, HOME, PYTHONHASHSEED, cwd)` environment variants from [`scanner/tests/golden/harness.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/harness.py#L20-L26), asserting byte-exact match against pinned fixture JSONs, zero fixture mutation (`st_mtime_ns` and content snapshot), and zero host-path leaks (`cwd`, `HOME`, hostname, username).
  - **Must Not Touch**: `scanner/src/**`, [scanner/tests/test_cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py), [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py), [scanner/tests/golden/harness.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/harness.py), [scanner/tests/golden/test_fixture_goldens.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/test_fixture_goldens.py), [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md), [scanner/uv.lock](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/uv.lock), `fixtures/**` (`BI-12`).
- **Success Criteria**:
  - Every resolution form enumerated in `AC-5` and `FR-014` is represented by static `.py` fixture files on disk under `scanner/tests/collector/fixtures/` and verified against pinned expected `(source_module, target_module, qualified_name, path, line, column, type_checking)` records with `0` mismatches (`SC-001`, `SC-002`).
  - Repeated subprocess runs across all 5 [`VARIANTS`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/harness.py#L20-L26) (`TZ`, `LC_ALL`, `LANG`, `HOME`, randomized `PYTHONHASHSEED`, and isolated `cwd`) produce 100% byte-identical serialized `CollectionResult` outputs with `0` host-path leaks and `0` mutations to fixture files on disk (`SC-005`, `BI-12`).
  - [`test_only_approved_yaml_runtime_dependency`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_isolation.py#L35-L39) passes (`pyproject["project"]["dependencies"] == ["pyyaml==6.0.3"]`), and `git diff --exit-code fixtures/` confirms repo-root goldens remain untouched.
  - `make lint-scanner`, `make test-scanner`, and `make test-fixtures` pass with exit code `0`.

---

## 3. Dependency Graph

All edges below are **hard blocking dependencies**; there are zero advisory dependencies and zero hidden cross-unit couplings.

```mermaid
graph TD
    U1["collector-model-and-diagnostics"]
    U2["collector-discovery"]
    U3["collector-parser"]
    U4["collector-resolver"]
    U5["cli-scan-and-isolation"]
    U6["collector-fixture-matrix"]

    U1 -->|blocking: Diagnostic IDs & model types| U2
    U1 -->|blocking: Diagnostic IDs & model package| U3
    U2 -->|blocking: SourceFile, discover_packages, read_source_bytes| U4
    U3 -->|blocking: RawImportItem, parse_static_imports| U4
    U4 -->|blocking: collect_python_imports public API| U5
    U4 -->|blocking: collect_python_imports public API| U6
```

| Upstream `task_id` | Downstream `task_id` | Kind | Contract / Handoff Artifact |
|---|---|---|---|
| `collector-model-and-diagnostics` | `collector-discovery` | **Blocking** | `SOURCE_UNREADABLE` in [diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py); `DiscoveredModule`, `LocalModuleIndex` in [collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py) (`IC-3`, `IC-7`, `DC-2`, `DC-3`, `DC-7`). |
| `collector-model-and-diagnostics` | `collector-parser` | **Blocking** | `SOURCE_SYNTAX_INVALID` & subpackage scaffold in [collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) / [tests/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/__init__.py) (`IC-7`, `DC-7`, `BI-01`). |
| `collector-discovery` | `collector-resolver` | **Blocking** | `SourceFile`, `discover_packages`, `read_source_bytes` in [collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py) (`IC-4`, `DC-4`). |
| `collector-parser` | `collector-resolver` | **Blocking** | `RawImportItem`, `parse_static_imports` in [collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py) (`IC-5`, `DC-5`). |
| `collector-resolver` | `cli-scan-and-isolation` | **Blocking** | `collect_python_imports(cfg: DogwatchConfig) -> CollectionResult` exported from [collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) (`IC-1`, `IC-2`, `DC-8`). |
| `collector-resolver` | `collector-fixture-matrix` | **Blocking** | `collect_python_imports`, `CollectionResult`, `DiscoveredModule`, `ImportEdge`, `LocalModuleIndex` exported from [collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) (`IC-2`, `DC-2`, `DC-3`, `DC-6`–`DC-8`). |

---

## 4. Parallelization Plan

With `team_work=True` and `max_concurrency=3`, execution proceeds in **four deterministic waves**. Concurrent units within any wave own **100% disjoint file sets**, eliminating merge conflicts.

### Wave Schedule

1. **Wave 1 (1 active worker): `collector-model-and-diagnostics`**
   - *Ownership boundary*: [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py), [scanner/tests/test_diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_diagnostics.py), [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py), [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py), [scanner/tests/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/__init__.py), [scanner/tests/collector/test_model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_model.py).
   - *Checkpoint 1*: `make lint-scanner && make test-scanner && make test-fixtures` passes; `IC-3`, `IC-7`, `DC-2`, `DC-3`, `DC-6`, `DC-8` contracts are frozen on disk before Wave 2 branches.

2. **Wave 2 (2 concurrent workers): `collector-discovery` || `collector-parser`**
   - *Worker A (`collector-discovery`) ownership boundary*: [scanner/src/dogwatch/collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py), [scanner/tests/collector/test_discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_discovery.py).
   - *Worker B (`collector-parser`) ownership boundary*: [scanner/src/dogwatch/collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py), [scanner/tests/collector/test_parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_parser.py).
   - *Disjointness guarantee*: Zero shared files; neither worker touches `collector/__init__.py`, `collector/model.py`, `diagnostics.py`, or `cli.py`.
   - *Checkpoint 2*: Both branches merge cleanly with zero conflicts; `make lint-scanner && make test-scanner && make test-fixtures` passes; `IC-4` (`SourceFile`, `discover_packages`, `read_source_bytes`) and `IC-5` (`RawImportItem`, `parse_static_imports`) signatures match `Architecture Contracts` verbatim.

3. **Wave 3 (1 active worker): `collector-resolver`**
   - *Ownership boundary*: [scanner/src/dogwatch/collector/resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/resolver.py), [scanner/tests/collector/test_resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_resolver.py), plus the **sole sequential integration seam** on [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) to export `collect_python_imports` (`IC-2`).
   - *Checkpoint 3*: `make lint-scanner && make test-scanner && make test-fixtures` passes; `dogwatch.collector.collect_python_imports` is complete and public, while `dogwatch.cli.scan` remains untouched until Wave 4 so CD-6 CLI tests stay green.

4. **Wave 4 (2 concurrent workers): `cli-scan-and-isolation` || `collector-fixture-matrix`**
   - *Worker A (`cli-scan-and-isolation`) ownership boundary*: [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py), [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py), [scanner/tests/test_cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py), [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md).
   - *Worker B (`collector-fixture-matrix`) ownership boundary*: [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml), `scanner/tests/collector/fixtures/**`, [scanner/tests/collector/test_fixture_matrix.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/collector/test_fixture_matrix.py).
   - *Disjointness guarantee*: Zero shared files (`cli-scan-and-isolation` touches CLI/root-test/README files; `collector-fixture-matrix` touches `scanner/pyproject.toml` tool exclusions and `scanner/tests/collector/{fixtures,test_fixture_matrix.py}`).
   - *Final Integration Checkpoint*: Both Wave 4 branches merge cleanly; `make lint-scanner`, `make test-scanner`, `make test-fixtures`, and `git diff --exit-code fixtures/` all succeed with exit code `0`.

### Explicit Integration Seams & Cross-Worker Contracts

- **Seam 1 (`collector/__init__.py` sequential handoff)**: `collector-model-and-diagnostics` creates [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) exporting the four model classes; Wave 2 workers (`collector-discovery`, `collector-parser`) MUST NOT edit `collector/__init__.py`; `collector-resolver` in Wave 3 adds `collect_python_imports` to `collector/__init__.py`.
- **Seam 2 (`os.scandir` / `os.open` path-argument contract — `IC-4`, `BI-04`)**: `collector-discovery` MUST pass full `str` paths (`SourceFile.fs_path` / directory path) to `os.scandir` and `os.open` (never `dir_fd`-relative basenames) so `cli-scan-and-isolation`'s monkeypatched [`_record`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L51-L67) instrumentation in [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py) accurately resolves every opened/listed path under `_isolated_cwd`.
- **Seam 3 (Top-level module graph acyclicity — `BI-01`)**: No unit may modify [scanner/src/dogwatch/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/__init__.py); [`test_module_structure.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_module_structure.py#L12-L42) resolves subpackage imports in [`cli.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py) (`from dogwatch.collector import collect_python_imports`) to `"__init__"`, requiring `GRAPH["__init__"] == set()`.
- **Seam 4 (Tool exclusion scoping in `scanner/pyproject.toml`)**: `collector-fixture-matrix` scopes `extend-exclude` / `exclude` / `norecursedirs` strictly to `tests/collector/fixtures` so `ruff`, `mypy --strict`, and `pytest` continue checking 100% of `src/` and all `tests/**/test_*.py` files without invalidating [scanner/uv.lock](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/uv.lock).

---

## 5. Risks & Open Questions

### Ticket Requirement Coverage Audit

- **Unserved Ticket Requirements**: **None.** Every acceptance criterion on Jira ticket **CD-7** (`[AC-1]`, `[AC-2]`, `[AC-3]`, `[AC-4]`, `[AC-5]`) and the overall `[Ticket]` collector objective are served by the six implementation units above.

### Open Questions

- **None.** All upstream specification questions (`q-cli-scan-integration`, `q-collection-diagnostic-ids`, and `q-import-edge-location`) were resolved in `Frozen Spec §Clarification Decisions` and codified in `FR-015`–`FR-017` and [design/architecture_contracts.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/design/architecture_contracts.md).

### Implementation Risks & Mitigations

1. **Linter, Formatter, Typechecker, and Pytest Interference on Static `.py` Fixtures (`collector-fixture-matrix`)**:
   - *Risk*: [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L28-L44) runs `ruff format --check .`, `ruff check .`, `mypy --strict` (`files = ["src", "tests"]`), and `pytest` (`testpaths = ["tests"]`). Static `.py` fixture files under `scanner/tests/collector/fixtures/` intentionally include `import os, sys`, `from pkg import *`, unused aliases, multiline parenthesized coordinates, unresolvable relative imports, and excluded syntax-invalid `.py` files that would fail `ruff`/`mypy`/`pytest` or have their line numbers rewritten by `format-scanner`.
   - *Mitigation*: `collector-fixture-matrix` owns [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml) to exclude `tests/collector/fixtures` in `[tool.ruff]`, `[tool.mypy]`, and `[tool.pytest.ini_options]` while leaving `[project.dependencies]` untouched (`BI-02`).

2. **Cross-Version CPython 3.11–3.14 Parser Error & Encoding Parity (`collector-parser`, `collector-fixture-matrix`)**:
   - *Risk*: CPython 3.11 raises `ValueError` on embedded `\x00` bytes while CPython 3.12–3.14 raise `SyntaxError`, and CI ([.github/workflows/ci.yml](file:///Users/iliaglushkov/Documents/sandbox/contractor/.github/workflows/ci.yml#L24)) gates `make test-scanner` on CPython `3.11`, `3.12`, `3.13`, and `3.14` and `make test-fixtures` on `{ubuntu-24.04, macos-15} x {3.11, 3.14}` (remote CI results are outside this workspace).
   - *Mitigation*: `collector-parser` validates UTF-16/UTF-32 BOMs and `\x00` bytes before invoking `tokenize.detect_encoding` and `ast.parse` (`IC-5`, `BI-11`), and `collector-fixture-matrix` runs both unmarked tests (`make test-scanner`) and `@pytest.mark.golden` variant sweeps (`make test-fixtures`); workers can also test installed local interpreters via `UV_PYTHON=3.11`..`3.14`.

3. **Root-User Permission Bypass & Platform FIFO/Symlink Semantics in Fault Tests (`collector-discovery`, `cli-scan-and-isolation`)**:
   - *Risk*: `chmod(0o000)` unreadable-file/directory tests do not fail with `EACCES` when `os.geteuid() == 0` (e.g., containerized root runners), and opening a FIFO without `O_NONBLOCK` blocks indefinitely.
   - *Mitigation*: Always include `getattr(os, "O_NONBLOCK", 0)` alongside `os.O_RDONLY | os.O_NOFOLLOW` in `read_source_bytes` (`IC-4`), format `OSError` messages strictly from `exc.strerror` (never `str(exc)`), and guard `chmod`-based permission tests with `os.geteuid() == 0` skips (matching [`read_only_dir`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py#L403-L410)) plus deterministic `monkeypatch` coverage for `OSError` branches.
