# Architecture: Collect and Resolve Direct Python Import Edges (CD-7)

## 1. Summary

CD-7 introduces Dogwatch's V1 static-import collector as a pure-stdlib Python subpackage (`dogwatch.collector`) inside `scanner/`, wired into [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) (`FR-001`–`FR-017`, `Clarification Decisions`). Following the coordinator-and-model subpackage pattern established by [`dogwatch.openapi`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/openapi/coordinator.py#L42-L74) and the parse-only trust boundary from [9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md) (§2.4) and [7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md) (§§2.2, 2.4, 2.6, 2.7, 2.13), collection executes a deterministic four-stage synchronous pipeline: (1) non-symlink filesystem discovery across declared [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L48) roots to populate an immutable `LocalModuleIndex` (retaining excluded local modules as valid import targets while excluding them as scan sources), (2) bounded regular-file raw-byte reads (`<= 10 MiB`) using `O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, (3) cross-version CPython 3.11–3.14 encoding/null-byte validation and `ast.parse` lexical traversal across all statement scopes and positive `TYPE_CHECKING` guards without importing or executing user code, and (4) PEP 328 lexical relative-import and `LocalModuleIndex`-backed `from <base> import <name>` resolution into canonically ordered `ImportEdge` and [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L17-L22) tuples. Until Python policy evaluation lands in a subsequent ticket, [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) returns empty Python [`Finding`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L67-L76) tuples alongside the collector's error diagnostics, preserving byte-exact outputs for valid projects while failing closed (`status = "inconclusive"`, exit code `2`) on unreadable, syntactically invalid, or unresolvable source imports (`FR-015`, `US-3.5`).

---

## 2. Technology Choices

| Concern | Choice | Justification (Frozen Spec & Codebase Grounding) |
|---|---|---|
| Language & Runtime | Python `>=3.11` (CPython 3.11, 3.12, 3.13, 3.14) | Mandated by [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L5-L16), [.github/workflows/ci.yml](file:///Users/iliaglushkov/Documents/sandbox/contractor/.github/workflows/ci.yml#L24), `US-5`, `SC-001`, and `Edge Cases` (cross-version 3.11–3.14 parser and encoding parity). |
| Source Parsing & Lexical Encoding Detection | Python stdlib `ast` (`ast.parse`) + `tokenize` (`tokenize.detect_encoding`) + `io.BytesIO` | Required by `FR-003`, `FR-004`, `FR-010`, `FR-017`, and `Assumptions` (*Zero new runtime dependencies*). Parses raw source bytes statically with exact 1-indexed `lineno` and 0-indexed `col_offset` per `ast.alias` node without importing or executing project code. |
| Filesystem Traversal & Bounded I/O | Python stdlib `os` (`os.scandir`, `os.lstat`, `os.open`, `os.fstat`, `os.read`), `stat`, and `posixpath` | Required by `FR-001`–`FR-003`, `FR-010`, `FR-012`, `Edge Cases`, and `Assumptions` (*Bounded source file reads*). Matches existing `os.scandir(..., follow_symlinks=False)` and `posixpath.normpath` patterns in [scanner/src/dogwatch/exclude.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L100-L108) and `O_NOFOLLOW` / `S_ISREG` checks in [scanner/src/dogwatch/openapi/preflight.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/openapi/preflight.py#L132-L159). |
| Exclusion Glob Matching | Existing [`dogwatch.exclude.matches`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L66-L67) / [`ExclusionDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L15-L17) | Required by `FR-002` and `US-2.3`. Reuses validated config-relative POSIX glob matching rather than introducing a second glob implementation. |
| External Runtime Dependencies | None added (`pyyaml==6.0.3` remains sole runtime dependency for OpenAPI) | Enforced by `Assumptions` (*Zero new runtime dependencies*) and [scanner/tests/test_isolation.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_isolation.py#L20-L39). |
| Storage & Message Bus | In-memory immutable `@dataclass(frozen=True)` tuples; no database, cache files, or message bus | CD-7 operates strictly in-memory inside the single-process CLI scanner (`Key Entities`, `FR-003`, `SC-005`). Persistent storage and messaging are not called for by the specification. |
| Test, Lint & Typecheck Tooling | `pytest` (`make test-scanner`, `make test-fixtures`), `ruff`, `mypy --strict` (`make lint-scanner`) | Mandated by [Makefile](file:///Users/iliaglushkov/Documents/sandbox/contractor/Makefile#L25-L40), [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L28-L53), and `SC-001`–`SC-005`. |

---

## 3. Component Decomposition

To mirror [`dogwatch.openapi`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/openapi/__init__.py) and preserve every top-level dependency invariant enforced by [scanner/tests/test_module_structure.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_module_structure.py#L41-L77) (where [`diagnostics.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py) imports nothing, [`_validate.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/_validate.py) imports only `diagnostics`, validators import only `{"_validate", "diagnostics"}`, and top-level modules form a strict DAG), the collector is organized into `scanner/src/dogwatch/collector/` alongside narrow updates to [`diagnostics.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py), [`cli.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py), [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md), and `scanner/tests/`.

```mermaid
graph TD
    CLI["dogwatch.cli (cli.py)<br/>main() / scan()"]
    CFG["dogwatch.config (config.py)<br/>DogwatchConfig, PackageDecl"]
    EXCL["dogwatch.exclude (exclude.py)<br/>ExclusionDecl, matches()"]
    VAL["dogwatch._validate (_validate.py)<br/>is_identifier()"]
    REP["dogwatch.report (report.py)<br/>sort_diagnostics(), build_report()"]
    DIAG["dogwatch.diagnostics (diagnostics.py)<br/>Diagnostic, SOURCE_SYNTAX_INVALID,<br/>SOURCE_UNREADABLE, IMPORT_UNRESOLVABLE"]

    COORD["dogwatch.collector (collector/__init__.py & resolver.py)<br/>collect_python_imports(), resolve_file_imports()"]
    DISC["dogwatch.collector.discovery (collector/discovery.py)<br/>discover_packages(), read_source_bytes()"]
    PARSE["dogwatch.collector.parser (collector/parser.py)<br/>parse_static_imports()"]
    MODEL["dogwatch.collector.model (collector/model.py)<br/>DiscoveredModule, LocalModuleIndex,<br/>ImportEdge, CollectionResult"]

    CLI --> CFG
    CLI --> COORD
    CLI --> REP
    CLI --> DIAG

    COORD --> DISC
    COORD --> PARSE
    COORD --> MODEL
    COORD --> REP
    COORD --> DIAG

    DISC --> CFG
    DISC --> EXCL
    DISC --> VAL
    DISC --> MODEL
    DISC --> DIAG

    PARSE --> MODEL
    PARSE --> DIAG

    MODEL --> DIAG
```

### Component Responsibilities and Ownership Boundaries

1. **Diagnostic Registry — [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py)** (`FR-016`, `q-collection-diagnostic-ids`)
   - *Responsibilities*: Owns [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L17-L22), [`Severity`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L5), [`render_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L33-L34), and public scanner diagnostic ID constants. Registers `SOURCE_UNREADABLE: Final[str] = "source-unreadable"` and `IMPORT_UNRESOLVABLE: Final[str] = "import-unresolvable"` alongside existing [`SOURCE_SYNTAX_INVALID`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L10).
   - *Boundary*: Zero imports from any other `dogwatch` module ([`test_diagnostics_imports_no_dogwatch_module`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_module_structure.py#L51-L52)).

2. **Collector Domain Model — [scanner/src/dogwatch/collector/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/model.py)** *(new)* (`Key Entities`, `FR-001`, `FR-012`, `FR-013`)
   - *Responsibilities*: Owns the immutable value types `DiscoveredModule`, `LocalModuleIndex`, `ImportEdge`, and `CollectionResult`, plus canonical sort-key helpers.
   - *Boundary*: Pure data structures and O(1) membership lookup (`module_name in index`); performs no filesystem I/O, AST parsing, or CLI formatting.

3. **Package Discovery & Bounded Source Reader — [scanner/src/dogwatch/collector/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/discovery.py)** *(new)* (`FR-001`–`FR-003`, `FR-010`, `FR-013`, `Edge Cases`, `Assumptions`)
   - *Responsibilities*:
     - Traverses strictly within `<config_dir>/<decl.root>/<decl.name>` for each [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L48) using sorted `os.scandir` entries without following symlinks.
     - Applies built-in skip rules: skips symlinked files/directories, hidden entries (`name.startswith(".")`), `__pycache__`, `site-packages`, virtualenv directories containing `pyvenv.cfg`, non-identifier subdirectory names (via [`is_identifier`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/_validate.py#L31-L32), which also skips `.egg-info`/`.dist-info`), `.pyi` stubs, `.pyc`/`.pyo` bytecode, and multi-dot `.py` stems (`foo.bar.py`), while retaining single-segment non-identifier `.py` stems (such as `0001_initial.py`) as scannable sources (`Edge Cases`).
     - Evaluates [`dogwatch.exclude.matches`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L66-L67) against normalized config-relative POSIX paths (`posixpath.normpath`), keeping excluded modules in `LocalModuleIndex` and `DiscoveredModule` (`is_excluded = True`) while omitting them from the source-read queue (`FR-002`, `US-2.3`).
     - Reconciles disk naming collisions (`foo/__init__.py` alongside `foo.py`, and `foo.py` alongside implicit namespace directory `foo/`) per Python import precedence while preserving all non-excluded `.py` files on disk for outgoing-import scanning in deterministic `path` order (`Edge Cases`).
     - Reads non-excluded `.py` files via `os.open(fs_path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0))`, verifying `stat.S_ISREG(os.fstat(fd).st_mode)` (preventing FIFO/socket/device blocking and symlink traversal) and enforcing the `10 MiB` (`10 * 1024 * 1024` bytes) raw-byte ceiling (`Assumptions`), emitting `source-unreadable` [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L17-L22) records on any read failure (`FR-010`, `FR-016`). Passing full filesystem paths to `os.open` and `os.scandir` also preserves compatibility with the path-recording instrumentation in [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L51-L67).
   - *Boundary*: Owns all filesystem contact for Python collection; never parses Python syntax or resolves import targets.

4. **Safe Static Source Parser & Scoped AST Extractor — [scanner/src/dogwatch/collector/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/parser.py)** *(new)* (`FR-003`, `FR-004`, `FR-010`, `FR-011`, `FR-016`, `FR-017`, `Edge Cases`)
   - *Responsibilities*:
     - Rejects embedded `\x00` bytes and UTF-16/UTF-32 BOM streams up front with normalized `source-syntax-invalid` diagnostics so CPython 3.11 (`ValueError`) and CPython 3.12–3.14 (`SyntaxError`) produce identical diagnostic output (`Edge Cases`, `SC-005`).
     - Validates PEP 263 `# -*- coding: <codec> -*-` cookies and UTF-8 BOM consistency via `tokenize.detect_encoding` and parses static ASTs via `ast.parse(raw_bytes, filename=rel_path)` inside a `(SyntaxError, ValueError, UnicodeError, LookupError, RecursionError, MemoryError)` boundary, converting any failure to a `source-syntax-invalid` [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L17-L22) (`FR-010`, `FR-016`).
     - Recursively walks statements in source order across all Python lexical scopes (`Module`, `FunctionDef`, `AsyncFunctionDef`, `ClassDef`, `If`, `For`, `AsyncFor`, `While`, `With`, `AsyncWith`, `Try`, `TryStar`, `Match`), tracking lexically scoped aliases of `typing`, `typing_extensions`, and `TYPE_CHECKING` to set `type_checking = True` strictly inside positive `if` guards (and `False` for `else`/`elif`, negated `not`, compound `and`/`or`, `if False:`, or runtime-shadowed `TYPE_CHECKING = True` assignments) (`FR-004`, `FR-011`, `Edge Cases`).
     - Extracts intermediate raw import items carrying each individual `ast.alias` token's 1-indexed `line = alias.lineno` and `column = alias.col_offset + 1`, while ignoring dynamic import calls (`__import__`, `importlib.import_module`, `exec`, `eval`), string literals, and `__all__` (`FR-011`, `FR-017`, `US-4.1`).
   - *Boundary*: Pure `bytes -> (raw_items, diagnostics)` function; performs no filesystem I/O and does not consult `LocalModuleIndex`.

5. **Import Resolver & Collection Coordinator — [scanner/src/dogwatch/collector/resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/resolver.py) & [scanner/src/dogwatch/collector/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/collector/__init__.py)** *(new)* (`FR-005`–`FR-009`, `FR-012`, `FR-013`, `FR-016`)
   - *Responsibilities*:
     - Orchestrates `discover_packages` -> per-file `read_source_bytes` -> `parse_static_imports` -> target resolution -> canonical sorting, exposing `collect_python_imports(cfg: DogwatchConfig) -> CollectionResult`.
     - Resolves direct `import` items (`FR-005`), skips `from __future__ import ...` (`FR-007`), resolves wildcard `from <base> import *` (`FR-007`), computes PEP 328 lexical anchors (`__init__.py` package name vs. leaf parent package name) and emits `import-unresolvable` error diagnostics when `level` climbs above the declared top-level package (`FR-008`, `FR-009`, `FR-016`), and disambiguates `from <base> import <name>` against `LocalModuleIndex` (`FR-006`, `AC-2`).
   - *Boundary*: Owns resolution semantics and `CollectionResult` assembly; does not evaluate `forbid`/`layers` policy rules (`FR-015`).

6. **CLI Scan Seam — [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84)** (`FR-015`, `US-3.5`, `q-cli-scan-integration`)
   - *Responsibilities*: [`scan(cfg: DogwatchConfig)`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) invokes `collect_python_imports(cfg)` and returns `((), result.diagnostics)`, preserving its existing signature `tuple[tuple[Finding, ...], tuple[Diagnostic, ...]]` tested by [`test_scan_seam_signature_and_default_result`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py#L1109-L1115).

7. **Documentation & Fixture Matrix — [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md) & `scanner/tests/`** (`FR-011`, `FR-014`, `FR-015`, `AC-4`, `AC-5`, `Assumptions`)
   - *Responsibilities*: Documents V1 Python static-import guarantees (dynamic imports unsupported; static `TYPE_CHECKING` imports scanned) in [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md); provides static import-resolution fixtures under `scanner/tests/` (mirroring [scanner/tests/openapi/fixtures/README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/openapi/fixtures/README.md)) while keeping repo-root [fixtures/minimal/](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/minimal/dogwatch.toml) and [fixtures/full-surface/](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/full-surface/dogwatch.toml) report goldens untouched; updates pre-collector assertions in [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L83-L128) and [scanner/tests/test_cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py) to enforce package-scoped read-only isolation.

---

## 4. Data Model

All entities use the exact names and attributes specified in `Frozen Spec §Key Entities` and `FR-012`–`FR-017`, implemented as `@dataclass(frozen=True)` immutable value types compatible with `mypy --strict`.

### Entities and Relationships

```mermaid
classDiagram
    class DogwatchConfig {
        +str path_arg
        +bytes raw
        +tuple~PackageDecl~ packages
        +tuple~ExclusionDecl~ exclusions
    }
    class PackageDecl {
        +str name
        +str root
    }
    class DiscoveredModule {
        +str module_name
        +str | None path
        +bool is_package
        +bool is_excluded
    }
    class LocalModuleIndex {
        +frozenset~str~ modules
        +contains(module_name: str) bool
    }
    class ImportEdge {
        +str source_module
        +str target_module
        +str qualified_name
        +str path
        +int line
        +int column
        +bool type_checking
    }
    class Diagnostic {
        +str source
        +str id
        +Severity severity
        +str message
    }
    class CollectionResult {
        +LocalModuleIndex module_index
        +tuple~DiscoveredModule~ modules
        +tuple~ImportEdge~ edges
        +tuple~Diagnostic~ diagnostics
    }

    DogwatchConfig *-- PackageDecl
    CollectionResult *-- LocalModuleIndex
    CollectionResult *-- DiscoveredModule
    CollectionResult *-- ImportEdge
    CollectionResult *-- Diagnostic
```

### Entity Specifications & Validation Invariants

1. **`PackageDecl`** (existing in [scanner/src/dogwatch/config.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L45-L48))
   - `name: str` — validated top-level Python identifier (`is_identifier(name)`).
   - `root: str` — directory relative to `dogwatch.toml`'s parent directory; `<config_dir>/<root>/<name>` is validated by [`load_policy`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L70-L120) as existing, directory, non-duplicate, non-split, and non-nested.

2. **`DiscoveredModule`** (`Key Entities`, `FR-001`, `FR-002`, `FR-013`, `Edge Cases`)
   - `module_name: str` — non-empty canonical dotted name rooted at `<decl.name>` (e.g., `"bookshop"`, `"bookshop.domain.catalog"`, `"acme.migrations.0001_initial"`).
   - `path: str | None` — config-relative POSIX file path (`/` separators, normalized via `posixpath.normpath` with no leading `./` or host prefix, e.g., `"src/bookshop/domain/catalog.py"`), or `None` for an implicit PEP 420 namespace package directory lacking `__init__.py`.
   - `is_package: bool` — `True` for regular packages (`__init__.py`) and implicit namespace packages (`path is None`); `False` for leaf `.py` modules. When both `pkg/foo/__init__.py` and `pkg/foo.py` exist on disk, `pkg.foo` is indexed with `is_package = True` and `path = ".../foo/__init__.py"` per Python import precedence, while both non-excluded `.py` files on disk remain scheduled for outgoing-import scanning; when `pkg/foo.py` coexists with namespace directory `pkg/foo/` (no `__init__.py`), `pkg.foo` retains `path = ".../foo.py"` (`is_package = False`) while `pkg/foo/` is still traversed so `pkg.foo.<child>` descendants are discovered (`Edge Cases`).
   - `is_excluded: bool` — `True` iff `path is not None` and `any(matches(excl.pattern, path) for excl in cfg.exclusions)`; always `False` when `path is None`.
   - *Canonical Ordering*: Ordered by `module_name` across `CollectionResult.modules` (`FR-013`).
   - *State Transitions* (`Key Entities`):
     `Discovered on Disk` → `Indexed in LocalModuleIndex` (all discovered modules, including excluded and implicit namespace packages) → `Selected for Source Scan` (every non-excluded `.py` file on disk where `path is not None and not is_excluded`) → `Parsed` (emitting `ImportEdge` and/or [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L17-L22) records).

3. **`LocalModuleIndex`** (`Key Entities`, `FR-001`, `FR-002`, `FR-006`)
   - `modules: frozenset[str]` (with deterministic sorted iteration via `__iter__` returning `iter(sorted_modules: tuple[str, ...])` so all exposed views obey `FR-013`, and O(1) `__contains__(module_name: str) -> bool` backed by `frozenset[str]`).
   - Contains every discovered first-party `module_name` across all declared `[[python.packages]]`, including regular packages, implicit namespace packages, leaf modules, and modules matched by `python.exclude` (`FR-002`).

4. **`ImportEdge`** (`Key Entities`, `FR-005`–`FR-008`, `FR-011`–`FR-013`, `FR-017`)
   - `source_module: str` — non-empty dotted identity of the importing file (e.g., `"bookshop.ui.views"`).
   - `target_module: str` — resolved module identity `R` (e.g., `"bookshop.domain.catalog"` when `catalog` is in `LocalModuleIndex` for `from bookshop.domain import catalog`, or `"bookshop.domain.catalog"` for `from bookshop.domain.catalog import Book`, or `"requests"` for `from requests import Session`).
   - `qualified_name: str` — qualified target identity `Q` (equals `target_module` for `import ...`, `from <base> import *`, and `from <base> import <local_submodule>`; equals `"<base>.<name>"` when `<base>.<name>` is absent from `LocalModuleIndex`). Local `as <alias>` identifiers are never recorded in `target_module` or `qualified_name` (`FR-005`, `FR-006`, `US-1.3`).
   - `path: str` — config-relative POSIX source file path (`/` separators, no leading `./` or host prefix), directly compatible with [`Locator.path`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L30-L37) and [`standardLocator`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/schemas/report-0.3.schema.json#L61-L70).
   - `line: int` — 1-indexed (`>= 1`) line of the individual imported item's `ast.alias` token (`FR-012`, `FR-017`).
   - `column: int` — 1-indexed (`>= 1`) start column (`alias.col_offset + 1`) of the individual imported item's `ast.alias` token (`FR-012`, `FR-017`, `Assumptions`).
   - `type_checking: bool` — `True` iff the statement resides inside the body of a positive static `TYPE_CHECKING` guard (`FR-011`).
   - *Multiplicity & Canonical Ordering*: Multiple imports of the same target in one file are all preserved (`Assumptions`, `Edge Cases`), sorted canonically by `(path, line, column, source_module, target_module, qualified_name, type_checking)` (`Key Entities`, `FR-013`).

5. **`CollectionResult`** (`Key Entities`, `FR-013`, `FR-015`, `FR-016`)
   - `module_index: LocalModuleIndex`
   - `modules: tuple[DiscoveredModule, ...]` (sorted by `module_name`)
   - `edges: tuple[ImportEdge, ...]` (sorted by canonical `ImportEdge` tuple key)
   - `diagnostics: tuple[Diagnostic, ...]` — canonically sorted via [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129) (`(source, id, message)`), with `source = "dogwatch"`, `severity = "error"`, and `id` in `{"source-syntax-invalid", "source-unreadable", "import-unresolvable"}`.

---

## 5. Interaction Topology

All interactions are **in-process, synchronous function calls** operating on immutable inputs and returning immutable result tuples without raising exceptions on scan-time faults (`FR-009`, `FR-010`, `FR-015`, `SC-003`). There are no async tasks, background workers, queues, or network calls (`SC-004`).

```mermaid
sequenceDiagram
    participant CLI as dogwatch.cli.main / scan
    participant Co as collector.collect_python_imports
    participant Di as collector.discovery
    participant Pa as collector.parser
    participant Re as collector.resolver
    participant Rep as dogwatch.report

    CLI->>Co: collect_python_imports(cfg)
    Co->>Di: discover_packages(cfg)
    Di-->>Co: (module_index, modules, source_files, discovery_diagnostics)
    loop Each non-excluded _SourceFile in path order
        Co->>Di: read_source_bytes(source_file)
        alt OSError / non-regular / > 10 MiB
            Di-->>Co: Diagnostic(id="source-unreadable")
        else Valid raw bytes
            Di-->>Co: raw_bytes
            Co->>Pa: parse_static_imports(path, raw_bytes)
            alt Null byte / BOM-cookie conflict / SyntaxError / RecursionError
                Pa-->>Co: Diagnostic(id="source-syntax-invalid")
            else Valid AST
                Pa-->>Co: raw_import_items
                Co->>Re: resolve_file_imports(source_file, raw_import_items, module_index)
                Re-->>Co: (file_edges, unresolvable_diagnostics)
            end
        end
    end
    Co->>Rep: sort_diagnostics(all_diagnostics)
    Rep-->>Co: sorted_diagnostics
    Co-->>CLI: CollectionResult(module_index, modules, sorted_edges, sorted_diagnostics)
    CLI-->>CLI: scan() returns ((), result.diagnostics)
```

### Per-Edge Call & Failure Semantics

| Caller → Callee | Pattern | Input → Output | Failure Semantics |
|---|---|---|---|
| [`cli.main`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L51-L78) → [`config.load_policy`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L70-L120) | Sync (existing) | `config_arg: str` → [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60) | Raises `DogwatchError` (`config-not-found`, `config-invalid`, `exclude-unmatched`) before `scan()` runs; writes no report and exits `2`. |
| [`cli.main`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L64) → [`cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) → `collect_python_imports` | Sync | `DogwatchConfig` → `CollectionResult` → `((), tuple[Diagnostic, ...])` | Never raises on source/import faults (`SC-003`). Any collection error diagnostic causes [`build_report`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L93-L109) / [`derive_status`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L79-L86) to emit `status = "inconclusive"`, mirror sorted `dogwatch:<id>: <message>` lines to `stderr`, and exit `2` (`US-3.5`, `FR-015`). |
| `collect_python_imports` → `discover_packages` | Sync | `DogwatchConfig` → `(LocalModuleIndex, tuple[DiscoveredModule, ...], tuple[_SourceFile, ...], tuple[Diagnostic, ...])` | Symlinks are silently skipped without traversal (`FR-001`, `FR-003`). Unreadable subdirectories or `lstat` failures emit `source-unreadable` diagnostics and continue discovering sibling directories (`FR-010`). |
| `collect_python_imports` → `read_source_bytes` | Sync | `_SourceFile` → `bytes \| Diagnostic` | `OSError` (`EACCES`, `ENOENT`, `ELOOP`), non-regular files (`!S_ISREG`: FIFOs, sockets, devices), and files `> 10 MiB` emit `source-unreadable` with only config-relative POSIX path + `strerror` (no host path leak) and continue to sibling files (`FR-010`, `FR-016`, `SC-003`, `SC-005`). |
| `collect_python_imports` → `parse_static_imports` | Sync | `(rel_path: str, raw_bytes: bytes)` → `tuple[_RawImportItem, ...] \| Diagnostic` | Embedded `\x00`, UTF-16/UTF-32 BOMs, invalid UTF-8, invalid/conflicting PEP 263 cookies, `SyntaxError`, `IndentationError`, `ValueError`, `LookupError`, `RecursionError`, and `MemoryError` emit `source-syntax-invalid` and continue to sibling files (`FR-010`, `FR-016`, `Edge Cases`). |
| `collect_python_imports` → `resolve_file_imports` | Sync | `(_SourceFile, tuple[_RawImportItem, ...], LocalModuleIndex)` → `(list[ImportEdge], list[Diagnostic])` | Relative `ImportFrom` statements whose `level` climbs above `<decl.name>` (`keep < 1`) emit one `import-unresolvable` diagnostic (`{path}:{stmt_line}: ...`) while continuing to resolve all remaining imports in the same file and project (`FR-009`, `US-3.3`, `SC-003`). |

---

## 6. Cross-Cutting Concerns

- **Error Taxonomy & Diagnostic Codes (`error_taxonomy_and_codes` — `FR-009`, `FR-010`, `FR-016`, `US-3`)**:
  All collection failures emit [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L17-L22) records with `source = "dogwatch"` and `severity = "error"`, registered in [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py):
  - `SOURCE_SYNTAX_INVALID` (`"source-syntax-invalid"`): syntax errors, indentation errors, invalid UTF-8, unknown or BOM-conflicting PEP 263 encoding cookies, UTF-16/UTF-32 byte streams, embedded `\x00` null bytes, and parser `RecursionError` / `MemoryError`.
  - `SOURCE_UNREADABLE` (`"source-unreadable"`): `OSError` / permission errors on traversed package directories or non-excluded `.py` files, non-regular `.py` entries (FIFOs, sockets, devices), and source files exceeding the `10 MiB` raw-byte cap.
  - `IMPORT_UNRESOLVABLE` (`"import-unresolvable"`): relative `from` imports whose leading dot count climbs above the importing file's declared top-level package.
  Messages include only the config-relative POSIX path (and 1-indexed line number for syntax/relative-import errors where known), never leaking `cwd`, `HOME`, or resolved host paths (`SC-005`).

- **Trust Boundary, Isolation & Resource Limits (`scaling_and_resource_limits` — `FR-003`, `FR-015`, `SC-004`, `SC-005`, `Assumptions`)**:
  - Zero user code execution: `sys.modules`, `sys.path`, `importlib`, `exec`, and `eval` are never invoked on target repositories; dynamic import constructs emit 0 edges and 0 diagnostics (`FR-003`, `FR-011`, [9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md) §2.4).
  - Filesystem boundary: directory listing (`os.scandir`) is restricted to non-symlink directories within `<config_dir>/<root>/<name>`, and read-only file opens (`O_RDONLY | O_NOFOLLOW | O_NONBLOCK`) are restricted strictly to non-excluded `.py` entries inside `<config_dir>/<root>/<name>` (`FR-002`, `FR-003`, `FR-015`). Pre-collector assertions in [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L83-L128) and [scanner/tests/test_cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py) are updated to verify package-scoped read-only isolation while prohibiting opens on excluded paths (such as `src/bookshop/legacy/**` in [fixtures/full-surface/dogwatch.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/full-surface/dogwatch.toml#L1-L7)), symlinks, and out-of-package paths.
  - Memory budget: each `.py` source buffer and AST is ephemeral per file (discarded immediately after extracting `_RawImportItem` tuples) and capped at `10 MiB` raw bytes, keeping child peak RSS well within the `<= 200 MB` budget enforced by [scanner/tests/test_resources.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_resources.py#L8-L38) (`SC-005`).

- **Determinism & Idempotency (`FR-013`, `US-5`, `SC-005`)**:
  Collection is side-effect-free and read-only (`dogwatch check` never mutates scanned trees or fixtures). Sorting `os.scandir` entries by filename prior to recursion, normalizing paths with `posixpath.normpath`, normalizing cross-version CPython 3.11–3.14 null-byte errors, and sorting `modules`, `edges`, and `diagnostics` by total deterministic tuple keys guarantees byte-identical outputs across all 5 environment variants (`TZ`, `LC_ALL`, `LANG`, `HOME`, randomized `PYTHONHASHSEED`, and arbitrary `cwd`) in [scanner/tests/golden/harness.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/harness.py#L20-L26).

- **Documentation & Fixture Matrix (`FR-011`, `FR-014`, `AC-4`, `AC-5`, `Assumptions`)**:
  [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md) documents that V1 Python scanning inspects direct static imports (including static `TYPE_CHECKING` blocks) and does not guess at dynamic imports or runtime module loading ([7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md) §2.13). Static resolution fixtures live under `scanner/tests/` (following [scanner/tests/openapi/fixtures/README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/openapi/fixtures/README.md)) so repo-root end-to-end report goldens validated by [scanner/tests/golden/test_fixture_goldens.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/test_fixture_goldens.py#L100-L128) remain unchanged.

- **Non-Applicable Web/Ops Bundle Sections**:
  HTTP API surface/versioning, authentication/identity/sessions/CSRF, database schemas/migrations/retention/backups, background jobs/events, rate limiting, browser rendering/routing/state/theming/accessibility/i18n/analytics/asset bundling, and container/IaC/rollout/cloud observability concerns from the `web-development` bundle are not called for by CD-7's CLI-local specification and require no design here.

---

## 7. Open Questions

None — all specification ambiguities affecting CD-7's architecture (CLI `scan` integration behavior, collection error diagnostic ID taxonomy, and per-item AST `line`/`column` coordinate granularity) were resolved in `Frozen Spec §Clarification Decisions` and codified in `FR-015`–`FR-017` and `Assumptions`.
