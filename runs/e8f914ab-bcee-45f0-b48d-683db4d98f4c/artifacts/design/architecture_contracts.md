# Architecture Contracts: Collect and Resolve Direct Python Import Edges (CD-7)

## 1. Interface Contracts

HTTP, REST, GraphQL, and network RPC endpoints are not called for by CD-7 (`Architecture §§2, 5, 6`; `SC-004`). All surfaces introduced or updated by CD-7 are synchronous, in-process Python call contracts inside `scanner/src/dogwatch/`.

---

### IC-1: CLI Scan Seam (`dogwatch.cli.scan`)

- **Traces to**: `Architecture §§1, 3.6, 5`; `FR-015`, `US-3.5`, `q-cli-scan-integration`, [`test_scan_seam_signature_and_default_result`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py#L1109-L1115).
- **Invocation Verb / Pattern**: Synchronous in-process Python function call invoked by [`dogwatch.cli.main`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L64) during `dogwatch check [--config PATH] [--output PATH] [--baseline-ref REF]`.
- **Module Path & Signature**:
  - Module: [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84)
  ```python
  def scan(
      cfg: DogwatchConfig,
  ) -> tuple[tuple[Finding, ...], tuple[Diagnostic, ...]]: ...
  ```
- **Request Schema**:
  - `cfg`: [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60) validated by [`load_policy`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L70-L120) (`len(cfg.packages) >= 1`).
- **Response Schema**:
  - Returns `((), result.diagnostics)` where `result = collect_python_imports(cfg)`:
    - Element `0`: `tuple[Finding, ...]` — always `()` in CD-7 (Python policy rule evaluation lands in a subsequent ticket; `FR-015`).
    - Element `1`: `tuple[Diagnostic, ...]` — canonically sorted collector error diagnostics (`result.diagnostics`).
- **Error Codes & CLI Mapping**:
  - Never raises an exception for scan-time source or import errors (`SC-003`).
  - Pre-scan config errors (`config-not-found`, `config-invalid`, `exclude-unmatched`) continue to raise [`DogwatchError`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L25-L30) inside [`load_policy`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L70-L120) before `scan` is called (exit code `2`, no report written).
  - When `result.diagnostics` is non-empty, every collector diagnostic has `severity == "error"`, causing [`derive_status`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L79-L86) to set `report["status"] = "inconclusive"`, [`main`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L77-L78) to render `dogwatch:<id>: <message>\n` lines to `stderr` in [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129) order, and the process to exit with [`EXIT_ERROR`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L14) (`2`).
- **Idempotency Rules**:
  - Purely read-only over `cfg` and declared package trees; repeated calls against an unchanged filesystem tree return equal `((), tuple[Diagnostic, ...])` values regardless of `cwd`, `HOME`, `TZ`, `LC_*`, or `PYTHONHASHSEED` (`SC-005`).

---

### IC-2: Public Collector Coordinator (`dogwatch.collector.collect_python_imports`)

- **Traces to**: `Architecture §§3.5, 4.5, 5`; `AC-1`–`AC-5`, `FR-001`–`FR-017`.
- **Invocation Verb / Pattern**: Synchronous in-process Python function call.
- **Module Path & Signature**:
  - Implemented in [scanner/src/dogwatch/collector/resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/resolver.py) and re-exported in [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) (`__all__ = ["CollectionResult", "DiscoveredModule", "ImportEdge", "LocalModuleIndex", "collect_python_imports"]`).
  ```python
  def collect_python_imports(cfg: DogwatchConfig) -> CollectionResult: ...
  ```
- **Request Schema**:
  - `cfg`: [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60) (`cfg.path_arg` anchors `<config_dir> = os.path.dirname(cfg.path_arg) or "."`; `cfg.packages` supplies declared [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L48) roots; `cfg.exclusions` supplies [`ExclusionDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L15-L17) patterns).
- **Response Schema**:
  - `CollectionResult` (`DC-8`) containing:
    - `module_index`: `LocalModuleIndex` (`DC-3`) populated across **all** `cfg.packages` prior to resolving imports in any file.
    - `modules`: `tuple[DiscoveredModule, ...]` sorted ascending by `module_name`.
    - `edges`: `tuple[ImportEdge, ...]` sorted ascending by `(path, line, column, source_module, target_module, qualified_name, type_checking)`.
    - `diagnostics`: `tuple[Diagnostic, ...]` sorted ascending by `(source, id, message)` via [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129).
- **Error Codes**:
  - Never raises on scan-time filesystem, encoding, syntax, or import-resolution faults; returns `Diagnostic` records (`DC-7`) with `source = "dogwatch"`, `severity = "error"`, and `id` in `{"source-unreadable", "source-syntax-invalid", "import-unresolvable"}`.
- **Idempotency Rules**:
  - Side-effect-free, read-only, deterministic; never mutates `sys.modules`, `sys.path`, environment variables, or filesystem state (`FR-003`, `FR-013`, `SC-005`).

---

### IC-3: Local Module Index Lookup & Iteration (`dogwatch.collector.model.LocalModuleIndex`)

- **Traces to**: `Architecture §§3.2, 4.3`; `AC-2`, `FR-001`, `FR-002`, `FR-006`, `FR-013`.
- **Invocation Verb / Pattern**: Synchronous in-memory value-object methods (`in`, `iter`, `len`, `bool`).
- **Module Path & Signature**:
  - Module: [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py)
  ```python
  @dataclass(frozen=True)
  class LocalModuleIndex:
      modules: frozenset[str]

      def __contains__(self, module_name: object) -> bool: ...
      def __iter__(self) -> Iterator[str]: ...
      def __len__(self) -> int: ...
      def __bool__(self) -> bool: ...
  ```
- **Request / Response Schema**:
  - `module_name in index` (`__contains__`): returns `True` in `O(1)` average time iff `isinstance(module_name, str)` and `module_name in self.modules`.
  - `iter(index)` (`__iter__`): yields `str` module names in strictly ascending lexicographical order (`iter(sorted(self.modules))`), independent of `PYTHONHASHSEED`.
  - `len(index)` (`__len__`): returns `len(self.modules)`.
  - `bool(index)` (`__bool__`): returns `bool(self.modules)`.
- **Error Codes**: None (never raises).
- **Idempotency Rules**: Immutable `@dataclass(frozen=True)`; repeated lookups and iterations yield identical results.

---

### IC-4: Package Discovery & Bounded Source Reader (`dogwatch.collector.discovery`)

- **Traces to**: `Architecture §§3.3, 4.2, 5, 6`; `FR-001`–`FR-003`, `FR-010`, `FR-013`, `FR-016`, `Assumptions`, `Edge Cases`.
- **Invocation Verb / Pattern**: Synchronous internal subpackage functions called by `collect_python_imports`.
- **Module Path & Signatures**:
  - Module: [scanner/src/dogwatch/collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py)
  ```python
  MAX_SOURCE_BYTES: Final[int] = 10 * 1024 * 1024  # 10,485,760 bytes

  @dataclass(frozen=True)
  class SourceFile:
      module_name: str
      path: str
      fs_path: str
      is_package: bool
      top_package: str

  def discover_packages(
      cfg: DogwatchConfig,
  ) -> tuple[
      LocalModuleIndex,
      tuple[DiscoveredModule, ...],
      tuple[SourceFile, ...],
      tuple[Diagnostic, ...],
  ]: ...

  def read_source_bytes(source_file: SourceFile) -> bytes | Diagnostic: ...
  ```
- **Request Schema**:
  - `discover_packages(cfg)`: [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60). Computes `config_dir = os.path.dirname(cfg.path_arg)` and traverses `os.path.join(config_dir, decl.root, decl.name)` for each `decl` in `cfg.packages`.
  - `read_source_bytes(source_file)`: `SourceFile` (`DC-4`) produced for a non-excluded `.py` entry on disk.
- **Response Schema**:
  - `discover_packages` returns `(module_index, modules, source_files, diagnostics)`:
    - `module_index`: `LocalModuleIndex` containing every `m.module_name` for `m` in `modules` (including excluded modules and implicit namespace packages).
    - `modules`: `tuple[DiscoveredModule, ...]` sorted ascending by `module_name` (`1` entry per unique `module_name`).
    - `source_files`: `tuple[SourceFile, ...]` sorted ascending by `path`, containing every non-excluded `.py` non-symlink, non-directory entry discovered on disk (including both files when `pkg/foo/__init__.py` and `pkg/foo.py` coexist, and non-regular special entries such as FIFOs/sockets/devices so `read_source_bytes` emits `source-unreadable`).
    - `diagnostics`: `tuple[Diagnostic, ...]` emitted when `os.lstat` or `os.scandir` fails on a non-symlink package directory.
  - `read_source_bytes` returns raw `bytes` (`len <= MAX_SOURCE_BYTES`) on success, or a single `Diagnostic` (`id = "source-unreadable"`) on failure.
- **Traversal, Skip & Read Rules**:
  - Directory listing uses `os.scandir(fs_dir)` with entries sorted ascending by `entry.name` before processing. Full filesystem paths (`str`) are always passed to `os.scandir` and `os.open` (never `dir_fd`-relative basenames) to preserve compatibility with [`test_trust_boundary.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L51-L67).
  - Package root check: `os.lstat(package_fs_dir)` — if `stat.S_ISLNK(st.st_mode)`, skip silently without traversal; if `not stat.S_ISDIR(st.st_mode)`, emit `source-unreadable`.
  - Entry skip rules (silent, zero diagnostics):
    1. Symlinks (`entry.is_symlink()`).
    2. Hidden names (`entry.name.startswith(".")`).
    3. Subdirectories named `"__pycache__"` or `"site-packages"`.
    4. Subdirectories containing a `pyvenv.cfg` entry (`os.lstat(os.path.join(entry_fs_path, "pyvenv.cfg"))` succeeds).
    5. Subdirectories failing [`is_identifier(entry.name)`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/_validate.py#L31-L32) (also skips `*.egg-info`, `*.dist-info`, hyphenated dirs, and keyword dirs).
    6. Non-directory entries where `not entry.name.endswith(".py")` (skips `.pyi`, `.pyc`, `.pyo`, etc.) or where `stem = entry.name[:-3]` is empty or contains `"."` (skips multi-dot `foo.bar.py`), while retaining single-segment non-identifier `.py` stems (such as `0001_initial.py`).
  - Bounded regular-file read: opens `source_file.fs_path` via `os.open(source_file.fs_path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))`, checks `stat.S_ISREG(st.st_mode)` and `st.st_size <= MAX_SOURCE_BYTES` via `os.fstat(fd)`, reads in `64 KiB` chunks up to `MAX_SOURCE_BYTES + 1` bytes, and closes `fd` in `finally`.
- **Error Codes & Message Templates** (`source = "dogwatch"`, `severity = "error"`, `id = SOURCE_UNREADABLE`):
  - Directory `lstat` / `scandir` `OSError`: `f"{rel_dir_path}: cannot read directory: {exc.strerror or 'I/O error'}"`
  - Package root not a directory: `f"{rel_dir_path}: package path is not a directory"`
  - File `open` / `fstat` / `read` `OSError`: `f"{source_file.path}: cannot read source file: {exc.strerror or 'I/O error'}"`
  - Non-regular file (`not stat.S_ISREG(st.st_mode)`): `f"{source_file.path}: source path is not a regular file"`
  - Size `> MAX_SOURCE_BYTES`: `f"{source_file.path}: source file exceeds the 10 MiB raw-byte limit"`
  - Note: `str(exc)` MUST NOT be interpolated for `OSError` because `OSError.__str__` includes `exc.filename` (host path).
- **Idempotency Rules**: Read-only (`O_RDONLY`), non-blocking on FIFOs (`O_NONBLOCK`), never follows symlinks (`O_NOFOLLOW`), never opens excluded paths (`FR-002`).

---

### IC-5: Safe Static Source Parser (`dogwatch.collector.parser.parse_static_imports`)

- **Traces to**: `Architecture §§3.4, 5, 6`; `AC-1`, `AC-3`, `AC-4`, `FR-003`, `FR-004`, `FR-010`, `FR-011`, `FR-012`, `FR-016`, `FR-017`, `Edge Cases`.
- **Invocation Verb / Pattern**: Pure synchronous in-memory function (`(str, bytes) -> tuple[RawImportItem, ...] | Diagnostic`).
- **Module Path & Signature**:
  - Module: [scanner/src/dogwatch/collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py)
  ```python
  @dataclass(frozen=True)
  class RawImportItem:
      is_from: bool
      module: str | None
      level: int
      imported_name: str
      line: int
      column: int
      stmt_line: int
      stmt_col: int
      type_checking: bool

  def parse_static_imports(
      rel_path: str,
      raw_bytes: bytes,
  ) -> tuple[RawImportItem, ...] | Diagnostic: ...
  ```
- **Request Schema**:
  - `rel_path`: normalized config-relative POSIX path (`str`, e.g. `"src/bookshop/ui/views.py"`).
  - `raw_bytes`: raw file contents (`bytes`, `len <= MAX_SOURCE_BYTES`).
- **Response Schema**:
  - On valid Python syntax: `tuple[RawImportItem, ...]` (`DC-5`) in lexical AST statement/alias encounter order.
  - On encoding, null-byte, syntax, or parser resource error: a single `Diagnostic` (`id = "source-syntax-invalid"`).
- **Parsing & Scoped Extraction Semantics**:
  1. **Cross-version BOM & null-byte check (before `tokenize` / `ast.parse`)**:
     - Rejects UTF-16 (`\xff\xfe`, `\xfe\xff`) and UTF-32 (`\xff\xfe\x00\x00`, `\x00\x00\xfe\xff`) BOM prefixes immediately.
     - Rejects embedded `\x00` bytes (`b"\x00" in raw_bytes`) immediately so CPython 3.11 and CPython 3.12–3.14 emit identical diagnostics.
  2. **PEP 263 cookie & codec validation + AST parse**:
     - Detects encoding via `tokenize.detect_encoding(io.BytesIO(raw_bytes).readline)`, decodes `raw_bytes` with the detected codec to catch invalid byte sequences and unknown/BOM-conflicting PEP 263 cookies, and invokes `ast.parse(raw_bytes, filename=rel_path)` inside `except (SyntaxError, ValueError, UnicodeError, LookupError, RecursionError, MemoryError)`.
  3. **Scoped recursive statement walk**:
     - Walks statements in source order across `Module`, `FunctionDef`, `AsyncFunctionDef`, `ClassDef`, `If`, `For`, `AsyncFor`, `While`, `With`, `AsyncWith`, `Try` (`body`, `handlers[*].body`, `orelse`, `finalbody`), `TryStar` (`body`, `handlers[*].body`, `orelse`, `finalbody`), and `Match` (`cases[*].body`).
     - Tracks per-lexical-scope sets `(typing_module_aliases: set[str], type_checking_aliases: set[str])`:
       - `import typing [as a]` / `import typing_extensions [as a]` binds `a` (or module name) in `typing_module_aliases` (and removes it from `type_checking_aliases`).
       - `from typing import TYPE_CHECKING [as a]` / `from typing_extensions import TYPE_CHECKING [as a]` (and `from typing import *` / `from typing_extensions import *` for `"TYPE_CHECKING"`) binds `a` (or `"TYPE_CHECKING"`) in `type_checking_aliases` (and removes it from `typing_module_aliases`).
       - Any local rebinding (`Assign`, `AnnAssign` target, `AugAssign`, `TypeAlias`, `For`/`AsyncFor` target, `With`/`AsyncWith` `optional_vars`, `ExceptHandler.name`, `FunctionDef`/`AsyncFunctionDef`/`ClassDef` name, function parameter names on entering child function scope, `MatchAs`/`MatchStar`/`MatchMapping` bindings, `Delete`, or `Import`/`ImportFrom` binding the same local identifier to any other target) removes that identifier from both alias sets in the active scope.
       - Entering `FunctionDef`, `AsyncFunctionDef`, or `ClassDef` copies the enclosing scope's alias sets so inner mutations do not leak outward.
     - For `ast.If(test, body, orelse)`: `is_positive_tc_guard` is `True` iff:
       - `isinstance(test, ast.Name) and test.id in scope.type_checking_aliases`, or
       - `isinstance(test, ast.Attribute) and isinstance(test.value, ast.Name) and test.value.id in scope.typing_module_aliases and test.attr == "TYPE_CHECKING"`.
       `body` is walked with `in_type_checking = enclosing_in_type_checking or is_positive_tc_guard`; `orelse` (`elif`/`else`) is walked with `in_type_checking = enclosing_in_type_checking` (so `else`, negated `not`, compound `and`/`or`, `if False:`, unimported `TYPE_CHECKING`, and runtime-assigned `TYPE_CHECKING = True` all evaluate `is_positive_tc_guard = False`).
     - Emits one `RawImportItem` per `alias` in `ast.Import.names` and `ast.ImportFrom.names` with `line = alias.lineno`, `column = alias.col_offset + 1`, `stmt_line = node.lineno`, `stmt_col = node.col_offset + 1`.
     - Ignores dynamic imports (`__import__`, `importlib.import_module`, `exec`, `eval`), `__all__`, and string literals (`AC-4`, `FR-011`).
- **Error Codes & Message Templates** (`source = "dogwatch"`, `severity = "error"`, `id = SOURCE_SYNTAX_INVALID`):
  - UTF-16 / UTF-32 BOM: `f"{rel_path}: unsupported UTF-16/UTF-32 byte order mark"`
  - Embedded `\x00`: `f"{rel_path}: source code cannot contain null bytes"`
  - `SyntaxError` with `isinstance(exc.lineno, int) and exc.lineno >= 1`: `f"{rel_path}:{exc.lineno}: {exc.msg}"`
  - `SyntaxError` without positive `lineno`: `f"{rel_path}: {exc.msg}"`
  - `UnicodeDecodeError`: `f"{rel_path}: invalid {exc.encoding} byte sequence"`
  - `UnicodeError` (other): `f"{rel_path}: invalid source encoding"`
  - `LookupError`: `f"{rel_path}: unknown source encoding"`
  - `RecursionError`: `f"{rel_path}: maximum AST nesting depth exceeded"`
  - `MemoryError`: `f"{rel_path}: out of memory while parsing source"`
  - `ValueError`: `f"{rel_path}: invalid Python source"`
- **Idempotency Rules**: Pure function of `(rel_path, raw_bytes)`; performs zero I/O and retains no AST references after returning (`Architecture §6`).

---

### IC-6: File-Level Import Resolver (`dogwatch.collector.resolver.resolve_file_imports`)

- **Traces to**: `Architecture §§3.5, 4.4, 5`; `AC-1`, `AC-2`, `FR-005`–`FR-009`, `FR-012`, `FR-016`, [7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md) (§2.4).
- **Invocation Verb / Pattern**: Pure synchronous in-memory function called per successfully parsed `SourceFile`.
- **Module Path & Signature**:
  - Module: [scanner/src/dogwatch/collector/resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/resolver.py)
  ```python
  def resolve_file_imports(
      source_file: SourceFile,
      items: Sequence[RawImportItem],
      module_index: LocalModuleIndex,
  ) -> tuple[tuple[ImportEdge, ...], tuple[Diagnostic, ...]]: ...
  ```
- **Request Schema**:
  - `source_file`: `SourceFile` (`DC-4`).
  - `items`: `Sequence[RawImportItem]` (`DC-5`) from `parse_static_imports`.
  - `module_index`: complete `LocalModuleIndex` (`DC-3`) across all declared packages.
- **Response Schema**:
  - `(file_edges, file_diagnostics)` for `source_file`.
- **Resolution Algorithm**:
  1. **Direct `import` (`not item.is_from`)**:
     - `target_module = item.imported_name`, `qualified_name = item.imported_name`.
  2. **`from __future__ import ...` (`item.is_from and item.level == 0 and item.module == "__future__"`)**:
     - Skipped (`0` edges, `0` diagnostics; `FR-007`).
  3. **Absolute `from <base> import ...` (`item.is_from and item.level == 0 and item.module is not None`)**:
     - Let `base = item.module`. Proceed to Step 5.
  4. **Relative `from <dots>[module] import ...` (`item.is_from and item.level >= 1`)**:
     - Compute PEP 328 anchor segments `parts = source_file.module_name.split(".")`:
       `anchor_parts = parts if source_file.is_package else parts[:-1]`.
     - Compute `keep = len(anchor_parts) - (item.level - 1)`.
     - If `keep < 1` (climbs above `source_file.top_package`):
       - Emit **at most one** `Diagnostic` per unique `(item.stmt_line, item.stmt_col)` statement in `source_file`, emit `0` edges for that statement, and continue resolving subsequent items in `items` (`FR-009`, `US-3.3`).
     - Else (`keep >= 1`):
       - `prefix = ".".join(anchor_parts[:keep])`
       - `base = f"{prefix}.{item.module}" if item.module else prefix`. Proceed to Step 5.
  5. **`from <base> import <imported_name>` Target Disambiguation (`AC-2`, `FR-006`, `FR-007`)**:
     - If `item.imported_name == "*"`:
       - `target_module = base`, `qualified_name = base`.
     - Else:
       - `candidate = f"{base}.{item.imported_name}"`
       - If `candidate in module_index`:
         - `target_module = candidate`, `qualified_name = candidate`
       - Else:
         - `target_module = base`, `qualified_name = candidate`
  6. Emit `ImportEdge(source_module=source_file.module_name, target_module=target_module, qualified_name=qualified_name, path=source_file.path, line=item.line, column=item.column, type_checking=item.type_checking)`.
- **Error Codes & Message Template** (`source = "dogwatch"`, `severity = "error"`, `id = IMPORT_UNRESOLVABLE`):
  - `f"{source_file.path}:{item.stmt_line}: relative import climbs above top-level package '{source_file.top_package}'"`
- **Idempotency Rules**: Pure function of immutable inputs; never mutates arguments or [redacted-secret] state.

---

### IC-7: Scanner Diagnostic Registry (`dogwatch.diagnostics`)

- **Traces to**: `Architecture §§3.1, 6`; `FR-016`, `q-collection-diagnostic-ids`, [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L7-L11).
- **Module Path & Constants**:
  - Module: [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py)
  ```python
  CONFIG_NOT_FOUND: Final[str] = "config-not-found"
  CONFIG_INVALID: Final[str] = "config-invalid"
  EXCLUDE_UNMATCHED: Final[str] = "exclude-unmatched"
  SOURCE_SYNTAX_INVALID: Final[str] = "source-syntax-invalid"
  SOURCE_UNREADABLE: Final[str] = "source-unreadable"
  IMPORT_UNRESOLVABLE: Final[str] = "import-unresolvable"
  ```
- **Formatting Surface**:
  - Existing [`render_diagnostics(diagnostics: Sequence[Diagnostic]) -> str`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L33-L34) renders each diagnostic as `f"dogwatch:{d.id}: {d.message}\n"`.
- **Idempotency Rules**: Pure constants and pure string-formatting function; [diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py) imports zero `dogwatch` modules.

---

## 2. Event & Queue Contracts

Asynchronous event streams, message brokers, queues, and background jobs are not called for by CD-7's frozen specification; all component interactions execute as synchronous, in-process function calls (`Architecture §§2, 5, 6`).

---

## 3. Data Contracts

All collector domain and handoff entities are `@dataclass(frozen=True)` value types typed under `mypy --strict` (`Architecture §4`; [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L34-L37)).

### DC-1: Consumed Upstream Policy Entities (`DogwatchConfig`, `PackageDecl`, `ExclusionDecl`)

- **Traces to**: `Architecture §§3.3, 4.1`; `FR-001`, `FR-002`.
- **Source of Truth**: [scanner/src/dogwatch/config.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L60) and [scanner/src/dogwatch/exclude.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L15-L17) (existing, unchanged).

| Entity.Field | Type | Nullable | Validation / Invariant | Source-of-Truth Component |
|---|---|---|---|---|
| `DogwatchConfig.path_arg` | `str` | No | Path passed to [`load_policy`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L70-L120); `os.path.dirname(path_arg)` defines `config_dir` for resolving `PackageDecl.root`. | [`dogwatch.config`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60) |
| `DogwatchConfig.packages` | `tuple[PackageDecl, ...]` | No | `len(packages) >= 1`; non-duplicate `name`, non-split, and non-nested on disk. | [`dogwatch.config`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L55) |
| `DogwatchConfig.exclusions` | `tuple[ExclusionDecl, ...]` | No | Validated config-relative POSIX glob patterns (`*` and `**` only; no `?`, `[`, `\`, `.`, `..`, leading `/`, or empty segments). | [`dogwatch.exclude`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L28-L53) |
| `PackageDecl.name` | `str` | No | Top-level Python identifier satisfying [`is_identifier(name)`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/_validate.py#L31-L32). | [`dogwatch.config`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L48) |
| `PackageDecl.root` | `str` | No | Directory path relative to `config_dir` containing `<name>/`. | [`dogwatch.config`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L48) |
| `ExclusionDecl.pattern` | `str` | No | Non-empty relative POSIX glob matched via [`dogwatch.exclude.matches(pattern, rel_path)`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L66-L67). | [`dogwatch.exclude`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L15-L17) |

---

### DC-2: `DiscoveredModule`

- **Traces to**: `Architecture §§3.2, 3.3, 4.2`; `Key Entities`, `FR-001`, `FR-002`, `FR-013`, `Edge Cases`.
- **Module**: [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py) *(new)*.

| Field | Type | Nullable | Validation / Invariant | Source-of-Truth Component |
|---|---|---|---|---|
| `module_name` | `str` | No | Non-empty dotted module identity (`segments = module_name.split(".")`; `segments[0] == decl.name`; `all(is_identifier(s) for s in segments[:-1])`; `segments[-1]` is non-empty and contains no `.`). Unique across `CollectionResult.modules`. | `dogwatch.collector.discovery` |
| `path` | `str \| None` | Yes | When `not None`: normalized config-relative POSIX path (`posixpath.normpath(f"{decl.root}/{decl.name}/...")`, `/` separators, no `\`, no leading `/` or `./`, ending in `.py`). `None` iff the module is an implicit PEP 420 namespace package directory lacking `__init__.py` (and not shadowed by a sibling `<name>.py` file). | `dogwatch.collector.discovery` |
| `is_package` | `bool` | No | `True` when `path is None` (implicit namespace package) or `path.endswith("/__init__.py")`; `False` when `path` ends in `/<stem>.py` (`stem != "__init__"`). | `dogwatch.collector.discovery` |
| `is_excluded` | `bool` | No | `False` whenever `path is None`; otherwise `any(matches(excl.pattern, path) for excl in cfg.exclusions)`. | `dogwatch.collector.discovery` |

- **Collision Precedence Rules** (`Architecture §4.2`, `Edge Cases`):
  1. Regular package vs. module collision (`pkg/foo/__init__.py` and `pkg/foo.py` both exist as non-symlinks): `DiscoveredModule` for `"pkg.foo"` has `path = ".../foo/__init__.py"`, `is_package = True`, and `is_excluded = matches_any(".../foo/__init__.py")` (Python import precedence), while **both** non-excluded `.py` files emit `SourceFile` records (`DC-4`) for outgoing-import scanning.
  2. Leaf module vs. implicit namespace directory collision (`pkg/foo.py` coexists with directory `pkg/foo/` containing no `__init__.py`): `DiscoveredModule` for `"pkg.foo"` has `path = ".../foo.py"`, `is_package = False`, and `is_excluded = matches_any(".../foo.py")`, while `pkg/foo/` is still traversed so `pkg.foo.<child>` descendants are discovered and indexed.
- **Canonical Sort Key**: `module.module_name` (ascending).

---

### DC-3: `LocalModuleIndex`

- **Traces to**: `Architecture §§3.2, 4.3`; `AC-2`, `Key Entities`, `FR-001`, `FR-002`, `FR-006`, `FR-013`.
- **Module**: [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py) *(new)*.

| Field | Type | Nullable | Validation / Invariant | Source-of-Truth Component |
|---|---|---|---|---|
| `modules` | `frozenset[str]` | No | Exact set `{m.module_name for m in discovered_modules}` across all declared `cfg.packages`, including regular packages, implicit PEP 420 namespace packages, leaf modules, and modules with `is_excluded == True`. | `dogwatch.collector.discovery` (constructed), `dogwatch.collector.model` (owned) |

---

### DC-4: `SourceFile` (Internal Discovery-to-Reader/Resolver Record)

- **Traces to**: `Architecture §§3.3, 5`; `FR-001`–`FR-003`, `FR-008`, `FR-009`, `Edge Cases`.
- **Module**: [scanner/src/dogwatch/collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py) *(new)*.

| Field | Type | Nullable | Validation / Invariant | Source-of-Truth Component |
|---|---|---|---|---|
| `module_name` | `str` | No | Dotted module identity of the file (`"pkg.foo"` for both `pkg/foo/__init__.py` and `pkg/foo.py`); always present in `LocalModuleIndex`. | `dogwatch.collector.discovery` |
| `path` | `str` | No | Normalized config-relative POSIX `.py` path (`/` separators, never matched by `cfg.exclusions`). Unique across `source_files`. | `dogwatch.collector.discovery` |
| `fs_path` | `str` | No | Filesystem path `os.path.join(config_dir, ...)` passed directly to `os.open`; never included in `ImportEdge` or `Diagnostic.message`. | `dogwatch.collector.discovery` |
| `is_package` | `bool` | No | `True` iff `os.path.basename(path) == "__init__.py"`; `False` for all `<stem>.py` files (`len(module_name.split(".")) >= 2` whenever `is_package is False`). Selects PEP 328 anchor (`parts` vs. `parts[:-1]`). | `dogwatch.collector.discovery` |
| `top_package` | `str` | No | `decl.name` (`module_name.partition(".")[0]`); bounds relative import climb depth (`keep >= 1`). | `dogwatch.collector.discovery` |

- **Canonical Sort Key**: `source_file.path` (ascending).

---

### DC-5: `RawImportItem` (Internal Parser-to-Resolver Record)

- **Traces to**: `Architecture §§3.4, 5`; `FR-004`–`FR-009`, `FR-011`, `FR-012`, `FR-017`.
- **Module**: [scanner/src/dogwatch/collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py) *(new)*.

| Field | Type | Nullable | Validation / Invariant | Source-of-Truth Component |
|---|---|---|---|---|
| `is_from` | `bool` | No | `False` for `ast.Import`; `True` for `ast.ImportFrom`. | `dogwatch.collector.parser` |
| `module` | `str \| None` | Yes | `None` when `not is_from` or for bare relative `from . import x`; non-empty dotted `str` (`node.module`) otherwise. When `is_from and level == 0`, `module is not None`. | `dogwatch.collector.parser` |
| `level` | `int` | No | `0` when `not is_from` or absolute `ast.ImportFrom`; `>= 1` for relative `ast.ImportFrom`. | `dogwatch.collector.parser` |
| `imported_name` | `str` | No | Raw `alias.name` (`"*"` allowed only when `is_from` is `True`; never contains local `alias.asname`). | `dogwatch.collector.parser` |
| `line` | `int` | No | `alias.lineno` (`>= 1`, 1-indexed line of the individual `ast.alias` token). | `dogwatch.collector.parser` |
| `column` | `int` | No | `alias.col_offset + 1` (`>= 1`, 1-indexed start column of the individual `ast.alias` token). | `dogwatch.collector.parser` |
| `stmt_line` | `int` | No | `node.lineno` (`>= 1`, 1-indexed line of the enclosing `ast.Import` / `ast.ImportFrom` statement). | `dogwatch.collector.parser` |
| `stmt_col` | `int` | No | `node.col_offset + 1` (`>= 1`); `(stmt_line, stmt_col)` uniquely identifies an `ast.ImportFrom` statement within a file for single-diagnostic `import-unresolvable` emission. | `dogwatch.collector.parser` |
| `type_checking` | `bool` | No | `True` iff statement is lexically inside the `body` of a positive static `TYPE_CHECKING` guard. | `dogwatch.collector.parser` |

---

### DC-6: `ImportEdge`

- **Traces to**: `Architecture §§3.2, 4.4`; `AC-1`, `AC-2`, `AC-4`, `AC-5`, `Key Entities`, `FR-005`–`FR-008`, `FR-011`–`FR-013`, `FR-017`, [`Locator`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L30-L37), [`report-0.3.schema.json` `standardLocator`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/schemas/report-0.3.schema.json#L61-L70).
- **Module**: [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py) *(new)*.

| Field | Type | Nullable | Validation / Invariant | Source-of-Truth Component |
|---|---|---|---|---|
| `source_module` | `str` | No | Non-empty canonical dotted module name of the importing file (`minLength: 1`; always in `LocalModuleIndex`). Compatible with [`Locator.source_module`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L34). | `dogwatch.collector.resolver` (from `SourceFile.module_name`) |
| `target_module` | `str` | No | Non-empty resolved module identity `R` (`minLength: 1`; never contains `*` or `as` alias). Equals `qualified_name` for `import ...`, `from <base> import *`, and `from <base> import <name>` when `f"{base}.{name}" in module_index`; equals `<base>` otherwise. Compatible with [`Locator.target_module`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L35). | `dogwatch.collector.resolver` |
| `qualified_name` | `str` | No | Non-empty qualified target identity `Q` (`minLength: 1`; never contains `*` or `as` alias). Satisfies `qualified_name == target_module or qualified_name.startswith(target_module + ".")`. | `dogwatch.collector.resolver` |
| `path` | `str` | No | Non-empty normalized config-relative POSIX source file path (`minLength: 1`, `/` separators, no leading `/` or `./`). Compatible with [`Locator.path`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L31). | `dogwatch.collector.resolver` (from `SourceFile.path`) |
| `line` | `int` | No | Integer `>= 1` (`alias.lineno`). Compatible with [`Locator.line`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L32) and `standardLocator.line` (`minimum: 1`). | `dogwatch.collector.parser` |
| `column` | `int` | No | Integer `>= 1` (`alias.col_offset + 1`). Compatible with [`Locator.column`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L33) and `standardLocator.column` (`minimum: 1`). | `dogwatch.collector.parser` |
| `type_checking` | `bool` | No | `True` iff statement is inside the `body` of a positive static `TYPE_CHECKING` guard; `False` otherwise. | `dogwatch.collector.parser` |

- **Multiplicity & Canonical Sort Key**: Duplicate imports of the same target within a file are preserved (`1` `ImportEdge` per resolved `ast.alias`, excluding `from __future__ import ...` and unresolvable relative imports). Sorted ascending by `(edge.path, edge.line, edge.column, edge.source_module, edge.target_module, edge.qualified_name, edge.type_checking)`.

---

### DC-7: `Diagnostic` (Collector Error Records)

- **Traces to**: `Architecture §§3.1, 4.5, 6`; `AC-3`, `FR-009`, `FR-010`, `FR-015`, `FR-016`, `q-collection-diagnostic-ids`, [scanner/schemas/report-0.3.schema.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/schemas/report-0.3.schema.json#L110-L119).
- **Source of Truth**: [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L17-L22) (dataclass existing; two new ID constants added).

| Field | Type | Nullable | Validation / Invariant (for Collector Emissions) | Source-of-Truth Component |
|---|---|---|---|---|
| `source` | `str` | No | Constant `"dogwatch"` (`minLength: 1`). | `dogwatch.collector.{discovery,parser,resolver}` |
| `id` | `str` | No | One of `{"source-unreadable", "source-syntax-invalid", "import-unresolvable"}`; matches `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`. | [`dogwatch.diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L7-L11) |
| `severity` | `Severity` (`Literal["error", "warning", "info"]`) | No | Constant `"error"` for all CD-7 collector diagnostics (`derive_status` -> `"inconclusive"`). | `dogwatch.collector.{discovery,parser,resolver}` |
| `message` | `str` | No | Starts with normalized config-relative POSIX `path` (and `:{line}` where line >= 1 is known); contains no `\n`, `cwd`, `HOME`, or resolved host path. | `dogwatch.collector.{discovery,parser,resolver}` |

- **Canonical Sort Key**: `(d.source, d.id, d.message)` via [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129).

---

### DC-8: `CollectionResult`

- **Traces to**: `Architecture §§3.2, 3.5, 4.5`; `Key Entities`, `FR-013`, `FR-015`, `FR-016`.
- **Module**: [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py) *(new)*.

| Field | Type | Nullable | Validation / Invariant | Source-of-Truth Component |
|---|---|---|---|---|
| `module_index` | `LocalModuleIndex` | No | `module_index.modules == frozenset(m.module_name for m in modules)`. | `dogwatch.collector.resolver` |
| `modules` | `tuple[DiscoveredModule, ...]` | No | Strictly ascending by `m.module_name` (`[m.module_name for m in modules] == sorted({m.module_name for m in modules})`). | `dogwatch.collector.discovery` |
| `edges` | `tuple[ImportEdge, ...]` | No | Sorted ascending by `(path, line, column, source_module, target_module, qualified_name, type_checking)`. | `dogwatch.collector.resolver` |
| `diagnostics` | `tuple[Diagnostic, ...]` | No | Sorted ascending by `(source, id, message)` (`list(diagnostics) == sort_diagnostics(diagnostics)`). | `dogwatch.collector.resolver` |

---

## 4. Boundary Invariants

Every invariant below is a falsifiable predicate enforced across module and process boundaries:

- **BI-01 (Top-Level Module DAG & Validator Isolation — `Architecture §3`; [`test_module_structure.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_module_structure.py#L41-L77))**:
  - [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py) imports `0` `dogwatch.*` modules (`GRAPH["diagnostics"] == set()`).
  - [scanner/src/dogwatch/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/__init__.py) does NOT import `dogwatch.collector` (`GRAPH["__init__"] == set()`), ensuring [`cli.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py)'s import of `dogwatch.collector` keeps the top-level module graph strictly acyclic (`graphlib.TopologicalSorter(GRAPH).static_order()` succeeds).
  - Inside `dogwatch.collector`, dependency direction is strictly acyclic: `model` -> `{diagnostics}`; `parser` -> `{model, diagnostics}`; `discovery` -> `{config, exclude, _validate, model, diagnostics}`; `resolver` / `__init__` -> `{config, discovery, parser, model, report, diagnostics}`.

- **BI-02 (Stdlib-Only Collector & Zero New Runtime Dependencies — `Architecture §2`; `Assumptions`; [`test_isolation.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_isolation.py#L20-L39))**:
  - For every `.py` file under `scanner/src/dogwatch/collector/`, every imported top-level module name belongs to `sys.stdlib_module_names | {"dogwatch"}` (never `yaml` or third-party packages), and `pyproject["project"]["dependencies"] == ["pyyaml==6.0.3"]` in [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L6-L8).

- **BI-03 (Zero User Code Execution & Zero Network Access — `Architecture §6`; `FR-003`, `SC-004`; [`test_trust_boundary.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L39-L48), [9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md) §2.4)**:
  - Before, during, and after `collect_python_imports(cfg)` and `dogwatch check`, no module rooted at any declared `PackageDecl.name` or located under `<config_dir>/<root>/<name>` is added to `sys.modules`, `sys.path` is unchanged, `importlib.import_module` / `__import__` / `exec` / `eval` are never called on scanned content, and `0` `socket.socket.connect` calls occur.

- **BI-04 (Package-Scoped, Non-Symlink, Read-Only Filesystem Boundary — `Architecture §§3.3, 6`; `FR-001`–`FR-003`, `FR-015`; [`test_trust_boundary.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L51-L128))**:
  - Every `os.scandir` call during `scan(cfg)` receives a `str` path resolving (`os.path.realpath`) inside `<config_dir>/<decl.root>/<decl.name>` for some `decl` in `cfg.packages`; `os.listdir` is never called (`0` calls).
  - Every `os.open` call during `scan(cfg)` receives a `str` path (never a `dir_fd`-relative basename), includes `os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)`, targets a non-symlink `.py` entry inside a declared package directory whose normalized config-relative path satisfies `not any(matches(excl.pattern, rel_path) for excl in cfg.exclusions)`, verifies `stat.S_ISREG(os.fstat(fd).st_mode)`, and reads at most `10 * 1024 * 1024 + 1` bytes before closing `fd`.

- **BI-05 (Excluded Modules Remain Indexed Targets, Never Scanned Sources — `Architecture §§3.3, 4.2, 4.3`; `AC-2`, `FR-002`, `US-2.3`)**:
  - For every non-symlink `.py` file under a declared package matched by `cfg.exclusions`:
    1. Its `module_name` IS present in `result.module_index` (`module_name in result.module_index` is `True`) and in `result.modules` (with `is_excluded == True` unless superseded by a non-excluded colliding `__init__.py`).
    2. Its filesystem path is NEVER opened (`0` `open` / `os.open` calls), `0` `ImportEdge` records have `edge.path == excluded_rel_path`, and `0` `Diagnostic` records reference `excluded_rel_path` (even if the excluded file is unreadable `0o000` or contains invalid Python syntax).
    3. Any non-excluded module importing `from <parent> import <excluded_submodule>` resolves `target_module == qualified_name == "<parent>.<excluded_submodule>"`.

- **BI-06 (Complete Discovery Before Import Resolution — `Architecture §5`; `AC-2`, `FR-001`, `FR-006`)**:
  - `discover_packages(cfg)` completes indexing across **all** `PackageDecl` entries in `cfg.packages` before `resolve_file_imports` executes for any `SourceFile`, so cross-package `from <later_pkg> import <submodule>` imports resolve identically regardless of the declaration order in `[[python.packages]]`.

- **BI-07 (Submodule Disambiguation & Alias Stripping — `Architecture §§3.5, 4.4`; `AC-1`, `AC-2`, `FR-005`–`FR-008`)**:
  - For every `ImportEdge` `e` in `result.edges`:
    - Neither `e.target_module` nor `e.qualified_name` ever contains a local `as <alias>` identifier or `"*"`.
    - For `from <base> import <name> [as <alias>]` (`name != "*"`), `(e.target_module == f"{base}.{name}" and e.qualified_name == f"{base}.{name}")` iff `f"{base}.{name}" in result.module_index`, and `(e.target_module == base and e.qualified_name == f"{base}.{name}")` iff `f"{base}.{name}" not in result.module_index`.

- **BI-08 (PEP 328 Relative Anchor & Unresolvable Boundary — `Architecture §§3.5, 5`; `AC-1`, `FR-008`, `FR-009`, `US-3.3`)**:
  - For `from <dots>[mod] import ...` (`level >= 1`) in `source_file`:
    - `anchor_parts = source_file.module_name.split(".")` when `source_file.is_package` is `True` (`__init__.py`), and `source_file.module_name.split(".")[:-1]` when `source_file.is_package` is `False` (`<stem>.py`).
    - When `len(anchor_parts) - (level - 1) < 1`, `resolve_file_imports` emits `0` `ImportEdge` records for that statement, emits exactly `1` `Diagnostic(source="dogwatch", id="import-unresolvable", severity="error", message=...)` per `ast.ImportFrom` statement (even when `node.names` has multiple aliases), and resolves all remaining valid import statements in the same file and project.

- **BI-09 (Positive Static `TYPE_CHECKING` Guard Precision & Dynamic Import Non-Guessing — `Architecture §§3.4, 3.7`; `AC-4`, `FR-004`, `FR-011`)**:
  - `edge.type_checking is True` iff the import statement lies inside `If.body` of a guard whose `test` resolves through active lexical bindings in that scope to `typing.TYPE_CHECKING` or `typing_extensions.TYPE_CHECKING` (including `import typing as t` -> `if t.TYPE_CHECKING:` and `from typing import TYPE_CHECKING as TC` -> `if TC:`).
  - Imports inside `If.orelse` (`elif` non-TC / `else`), `if not TYPE_CHECKING:`, `if TYPE_CHECKING and X:`, `if TYPE_CHECKING or X:`, `if False:`, unimported `if TYPE_CHECKING:`, or after a shadowing assignment (`TYPE_CHECKING = True`) satisfy `edge.type_checking is False`.
  - Calls to `__import__(...)`, `importlib.import_module(...)`, `exec(...)`, `eval(...)`, `__all__`, and string literals emit `0` `ImportEdge` records and `0` `Diagnostic` records.

- **BI-10 (1-Indexed Per-Alias Source Coordinates — `Architecture §§3.4, 4.4`; `AC-5`, `FR-012`, `FR-017`)**:
  - Every `ImportEdge` satisfies `edge.line == alias.lineno >= 1` and `edge.column == alias.col_offset + 1 >= 1` for the specific `ast.alias` node that produced it (so multi-item `from pkg import a, b` and multi-line parenthesized imports record distinct `(line, column)` coordinates per imported item).

- **BI-11 (Cross-Version CPython 3.11–3.14 Fault Isolation & Zero Host-Path Leakage — `Architecture §§3.4, 5, 6`; `AC-3`, `FR-010`, `FR-016`, `SC-001`, `SC-003`, `SC-005`)**:
  - Unreadable directories/files, non-regular `.py` entries (FIFOs, sockets, devices), files `> 10 MiB`, invalid UTF-8, invalid/conflicting PEP 263 cookies, UTF-16/UTF-32 BOMs, embedded `\x00` bytes, `SyntaxError`, `IndentationError`, `RecursionError`, and `MemoryError` never raise an uncaught exception out of `collect_python_imports` or `cli.scan`, never halt collection of sibling valid files, produce identical `Diagnostic` tuples across CPython 3.11, 3.12, 3.13, and 3.14, and never include `os.getcwd()`, `os.path.realpath(os.getcwd())`, `os.path.expanduser("~")`, or `SourceFile.fs_path` in any `ImportEdge` or `Diagnostic.message`.

- **BI-12 (Memory Budget, Total Determinism & Existing Golden Preservation — `Architecture §§3.7, 6`; `AC-5`, `FR-013`–`FR-015`, `SC-005`; [`test_resources.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_resources.py#L8-L38), [`test_fixture_goldens.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/test_fixture_goldens.py#L58-L128))**:
  - Peak child RSS during `dogwatch check` stays `<= 200_000_000` bytes (`PEAK_RSS_LIMIT_BYTES`).
  - `CollectionResult` and `dogwatch check` outputs are byte-identical across repeated runs and across all 5 `(TZ, LC_ALL, LANG, HOME, PYTHONHASHSEED, cwd)` variants in [`scanner/tests/golden/harness.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/harness.py#L20-L26).
  - [fixtures/minimal/expected-report.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/minimal/expected-report.json) and [fixtures/full-surface/expected-report.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/full-surface/expected-report.json) remain byte-for-byte unchanged (`git diff --exit-code fixtures/`).

---

## 5. Versioning & Compatibility

- **Report JSON Schema (`SCHEMA_VERSION = "0.3"` — Backward & Forward Compatible within `0.3`)**
  - *Traces to*: `Architecture §§4.4, 4.5, 6`; `FR-015`, `FR-016`, [scanner/schemas/report-0.3.schema.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/schemas/report-0.3.schema.json#L1-L121).
  - [`SCHEMA_VERSION`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L17) remains `"0.3"` (`$id: "urn:dogwatch:schema:report:0.3"`). No schema bump or JSON Schema file edit is performed in CD-7.
  - The new diagnostic IDs `"source-unreadable"` and `"import-unresolvable"` (alongside existing `"source-syntax-invalid"`) conform to `#/$defs/diagnostic` (`id` pattern `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, `source: "dogwatch"`, `severity: "error"`).
  - `ImportEdge` fields (`path`, `line >= 1`, `column >= 1`, `source_module`, `target_module`) are pre-aligned 1:1 with `#/$defs/standardLocator` (`lines 61–70`) so the downstream Python policy-evaluation ticket can construct [`Locator`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L30-L37) instances directly without schema migration.

- **Policy Configuration (`dogwatch.toml` — Zero Schema Changes)**
  - *Traces to*: `Architecture §§2, 4.1`; [scanner/src/dogwatch/config.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L24-L40).
  - Accepted TOML keys (`python.packages`, `python.exclude`, `python.rules`, `openapi.*`) and [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60) fields are unchanged. Existing valid `dogwatch.toml` files remain valid; unknown keys continue to fail closed with `config-invalid`.

- **CLI Surface & Exit Code Contract (`dogwatch check` & `dogwatch.cli.scan`)**
  - *Traces to*: `Architecture §§1, 3.6, 5`; `FR-015`, `US-3.5`, [`test_cli.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py#L1109-L1115).
  - CLI flags (`--version`, `check --config PATH --output PATH --baseline-ref REF`), exit codes (`0` pass, `1` fail, `2` error/inconclusive), and `dogwatch.cli.scan(cfg: DogwatchConfig) -> tuple[tuple[Finding, ...], tuple[Diagnostic, ...]]` signature are preserved without breaking changes.
  - Behavioral evolution: projects whose non-excluded `.py` files under declared packages are readable, syntactically valid, and free of above-root relative imports continue to produce identical reports (`status = "pass"` when no OpenAPI errors exist); projects with unreadable, syntactically invalid, or above-root relative imports now transition from no-op `pass` (`0`) to fail-closed `inconclusive` (`2`) with deterministic `dogwatch:<id>: <message>` diagnostics (`FR-015`, `AC-3`).

- **Python Runtime & Dependency Compatibility**
  - *Traces to*: `Architecture §2`; `SC-001`, [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L5-L16), [.github/workflows/ci.yml](file:///Users/iliaglushkov/Documents/sandbox/contractor/.github/workflows/ci.yml#L24).
  - Supported across CPython `3.11`, `3.12`, `3.13`, and `3.14` on Linux and macOS with `ruff` `target-version = "py311"` and `mypy` `python_version = "3.11"`, `strict = true`. No deprecation policy applies because `dogwatch.collector` (`0.1.0`) is newly introduced in CD-7.

- **Collector Subpackage Public API (`dogwatch.collector`)**
  - *Traces to*: `Architecture §§3.2, 3.5, 4`; `Key Entities`, `FR-012`–`FR-017`.
  - [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py) exports `collect_python_imports`, `CollectionResult`, `DiscoveredModule`, `ImportEdge`, and `LocalModuleIndex` as the stable internal contract consumed by the downstream Python policy-evaluation ticket (`forbid` / `layers` rules in [`dogwatch.rules`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/rules.py)). Underscore-prefixed helpers inside `collector/{discovery,parser,resolver,model}.py` are module-private and subject to refactoring without deprecation notice.
