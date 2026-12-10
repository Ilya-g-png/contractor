# Implementation Plan: Collect and Resolve Direct Python Import Edges (CD-7)

## 1. Summary

This plan implements Dogwatch's V1 static Python import collector (`AC-1`–`AC-5`, `FR-001`–`FR-017`) inside the [`scanner/`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner) package using only the Python 3.11–3.14 standard library. Following the subpackage pattern established by [`dogwatch.openapi`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/openapi/__init__.py), a new [`dogwatch.python`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/__init__.py) subpackage discovers first-party modules and packages under declared [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L46-L48) roots via non-symlink `os.scandir` walks to build an immutable `LocalModuleIndex` (retaining files matched by [`ExclusionDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L16-L17) as resolvable targets while skipping them as scan sources), reads non-excluded `.py` files via bounded non-blocking `O_NOFOLLOW` descriptors without importing or executing project code, walks the `ast` syntax tree across all lexical scopes and positive `TYPE_CHECKING` blocks to extract per-item 1-indexed `(line, column)` coordinates, resolves direct `import` and `from ... import` forms (including PEP 328 relative anchors, PEP 420 namespace packages, aliases, wildcards, and `<package>.<submodule>` disambiguation), emits deterministic [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L18-L22) entries (`source-syntax-invalid`, `source-unreadable`, `import-unresolvable`) wired into [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84), documents V1 static-import guarantees in [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md), and verifies every supported resolution form against deterministic static fixtures under [`scanner/tests/python/fixtures/`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/fixtures).

---

## 2. Technical Context

| Dimension | Specification | Source / Evidence |
|---|---|---|
| **Language & Runtime** | CPython `>=3.11` (3.11, 3.12, 3.13, 3.14) | [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L5-L16), [.github/workflows/ci.yml](file:///Users/iliaglushkov/Documents/sandbox/contractor/.github/workflows/ci.yml#L24), `SC-001` |
| **Frameworks & Libraries** | Python standard library only (`ast`, `collections.abc`, `dataclasses`, `errno`, `os`, `pathlib`, `posixpath`, `stat`, `typing`); zero new runtime dependencies (`pyyaml==6.0.3` remains the sole runtime dependency for OpenAPI) | [test_isolation.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_isolation.py#L20-L39), Frozen Spec `Assumptions` |
| **Storage & I/O** | Read-only POSIX filesystem access strictly beneath `<config_dir>/<root>/<name>` via `os.scandir` (`follow_symlinks=False`) and `os.open` (`O_RDONLY \| O_NOFOLLOW \| O_NONBLOCK`) + `os.fstat` / `stat.S_ISREG`; atomic JSON report output unchanged via [`write_report`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/output.py) | `FR-003`, `FR-010`, `FR-015`, [preflight.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/openapi/preflight.py#L132-L160) |
| **Testing & Quality Gates** | `pytest` (`make test-scanner` for `-m "not golden"`, `make test-fixtures` for `-m golden`), `ruff format --check .`, `ruff check .`, `mypy` (`strict = true`, `python_version = "3.11"`) via `make lint-scanner` | [Makefile](file:///Users/iliaglushkov/Documents/sandbox/contractor/Makefile#L25-L41), [scanner/pyproject.toml](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/pyproject.toml#L28-L53) |
| **Target Platform** | macOS and Linux (POSIX); Windows explicitly unsupported | [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md#L9), [.github/workflows/ci.yml](file:///Users/iliaglushkov/Documents/sandbox/contractor/.github/workflows/ci.yml#L84) |
| **Performance & Memory Budget** | Peak child RSS `<= 200 MB` (`200 * 10**6` bytes); defensive per-file raw-byte cap of `10 MiB` (`10 * 1024 * 1024` bytes) before AST parsing | `SC-005`, [test_resources.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_resources.py#L8), Frozen Spec `Assumptions` |
| **Determinism & Scale Constraints** | 100% deterministic ordering of `LocalModuleIndex`, `DiscoveredModule`, `ImportEdge`, and `Diagnostic` outputs across `TZ`, `LC_ALL`, `LANG`, `HOME`, `cwd`, and randomized `PYTHONHASHSEED`; zero host path leaks | `FR-013`, `SC-005`, [harness.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/harness.py#L20-L26) |
| **Unresolved Unknowns** | None (`0` `NEEDS CLARIFICATION` items remain; `q-cli-scan-integration`, `q-collection-diagnostic-ids`, and `q-import-edge-location` are closed in the frozen specification) | Frozen Spec `Clarification Decisions` |

---

## 3. Constitution Check

| Gate / Principle | Status | Evidence & Rationale |
|---|---|---|
| **G-1: Evidence Over Assertion & Spec Traceability** | **PASS** | Every component, entity, diagnostic ID, and test traces directly to `AC-1`–`AC-5`, `FR-001`–`FR-017`, `SC-001`–`SC-005`, the CD-3 ADR ([7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md) §§2.2, 2.4, 2.6, 2.7, 2.12, 2.13), and the CD-2 ADR ([9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/9c37b285-b35d-4dc2-be1c-2347272422e0-research-paper.md) §2.4). |
| **G-2: Zero Unresolved Ambiguity (`NEEDS CLARIFICATION`)** | **PASS** | All three upstream ambiguities (`q-cli-scan-integration`, `q-collection-diagnostic-ids`, `q-import-edge-location`) are resolved in `FR-015`, `FR-016`, and `FR-017`. Zero open questions block execution. |
| **G-3: Right-Sizing & Scope Discipline** | **PASS** | Delivers static Python discovery, import resolution, collection diagnostics in [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) (with empty Python [`Finding`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L68-L76) tuples until policy evaluation lands), static resolution fixtures, and [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md) scope documentation. Does not implement rule evaluation, waivers, baselines, `api/` changes, or `web/` changes. |
| **G-4: Reuse First & Zero New Dependencies** | **PASS** | Reuses [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60), [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L46-L48), [`ExclusionDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L16-L17), [`matches`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L66-L67), [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L18-L22), [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129), and [`Locator`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L30-L37) conventions; preserves [`test_isolation.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_isolation.py#L20-L39) stdlib-only allow-list. |
| **G-5: Stable Entity & Contract Names** | **PASS** | Preserves exact entity names (`PackageDecl`, `DiscoveredModule`, `LocalModuleIndex`, `ImportEdge`, `CollectionResult`, `Diagnostic`) and diagnostic IDs (`source-syntax-invalid`, `source-unreadable`, `import-unresolvable`) from the frozen specification without renaming. |
| **G-6: Parse-Only Trust Boundary & Symlink Isolation** | **PASS** | Never imports or executes scanned Python modules (`sys.modules` untouched), never follows file or directory symlinks, skips excluded files before `open()`, restricts directory listing and file reads to `<config_dir>/<root>/<name>`, and enforces a 10 MiB per-file read cap (`FR-003`, `FR-010`, `FR-015`, `SC-004`, `SC-005`). |
| **G-7: Acyclic Module Graph & Golden Report Preservation** | **PASS** | Placing collector modules under [`scanner/src/dogwatch/python/`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/__init__.py) mirrors [`scanner/src/dogwatch/openapi/`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/openapi/__init__.py), keeps top-level and subpackage import graphs strictly acyclic per [`test_module_structure.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_module_structure.py#L73-L77), and preserves byte-exact goldens in [fixtures/minimal/expected-report.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/minimal/expected-report.json) and [fixtures/full-surface/expected-report.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/full-surface/expected-report.json). |
| **G-8: Bundle Scope Borders & Workspace-Only Verification** | **PASS** | Respects `web-development` bundle borders (no forbidden vocabulary or sections) and relies exclusively on local workspace commands (`make lint-scanner`, `make test-scanner`, `make test-fixtures`). |

---

## 4. Project Structure

```text
contractor/
├── README.md                                                     # MODIFIED: Document V1 Python static-import scope, TYPE_CHECKING, and unsupported dynamic constructs (FR-011, US-4.2)
└── scanner/
    ├── src/
    │   └── dogwatch/
    │       ├── cli.py                                            # MODIFIED: Wire dogwatch.cli.scan(cfg) to collect_imports(cfg) returning (), result.diagnostics (FR-015)
    │       ├── diagnostics.py                                    # MODIFIED: Add SOURCE_UNREADABLE and IMPORT_UNRESOLVABLE constants alongside SOURCE_SYNTAX_INVALID (FR-016)
    │       └── python/                                           # NEW: Python static-import discovery & resolution subpackage
    │           ├── __init__.py                                   # NEW: Public exports (DiscoveredModule, LocalModuleIndex, ImportEdge, CollectionResult, collect_imports, discover_modules)
    │           ├── model.py                                      # NEW: Immutable dataclasses, LocalModuleIndex lookup/precedence, AST intermediate types, sort_import_edges (FR-001, FR-012, FR-013)
    │           ├── discovery.py                                  # NEW: Non-symlink os.scandir walker, built-in skips, exclude tagging, collision rules, LocalModuleIndex builder (FR-001–FR-003, FR-010)
    │           ├── parser.py                                     # NEW: Bounded O_NOFOLLOW|O_NONBLOCK file reader, ast.parse(bytes) error mapping, recursive AST + TYPE_CHECKING walker (FR-003, FR-004, FR-010, FR-011, FR-017)
    │           ├── resolver.py                                   # NEW: Direct/from/wildcard/__future__/relative PEP 328 anchor & LocalModuleIndex disambiguation + IMPORT_UNRESOLVABLE (FR-005–FR-009, FR-016, FR-017)
    │           └── collector.py                                  # NEW: Coordinator collect_imports(cfg, *, config_dir=None, max_source_bytes=MAX_SOURCE_BYTES) -> CollectionResult (FR-013, FR-015)
    └── tests/
        ├── test_diagnostics.py                                   # MODIFIED: Assert SOURCE_UNREADABLE and IMPORT_UNRESOLVABLE kebab-case constants (FR-016)
        ├── test_module_structure.py                              # MODIFIED: Extend DAG checks to assert dogwatch.python internal module acyclicity
        ├── test_trust_boundary.py                                # MODIFIED: Replace CD-6 no-open assertions with package-scoped read-only & exclusion isolation checks (FR-015, SC-004)
        ├── test_cli.py                                           # MODIFIED: Add end-to-end check tests for collection diagnostics (status="inconclusive", exit 2, stderr mirror) & isolation (FR-015, US-3.5)
        └── python/                                               # NEW: Unit, fault-injection, documentation, and golden fixture-matrix tests for Python import collection
            ├── __init__.py                                       # NEW: Test subpackage marker
            ├── test_model.py                                     # NEW: Immutability, LocalModuleIndex precedence, canonical ordering tests (FR-012, FR-013)
            ├── test_discovery.py                                 # NEW: Regular/namespace packages, exclusions, symlinks, pyvenv.cfg/hidden/__pycache__/stubs/multi-dot skips, collisions (FR-001–FR-003)
            ├── test_parser.py                                    # NEW: All lexical scopes, TYPE_CHECKING positive/negative/alias guards, dynamic-import ignoring, per-alias line/column (FR-004, FR-011, FR-017)
            ├── test_resolver.py                                  # NEW: Absolute, relative (__init__.py vs leaf), alias, wildcard, __future__, submodule vs attribute, import-unresolvable (FR-005–FR-009)
            ├── test_collector.py                                 # NEW: End-to-end multi-package collection, duplicate-target retention, determinism (FR-013)
            ├── test_faults.py                                    # NEW: Fault injection for syntax, encoding/PEP 263, null bytes, chmod 000 files/dirs, FIFOs, oversize >10 MiB, deep AST recursion (FR-010, SC-003)
            ├── test_docs_scope.py                                # NEW: Verify README.md documents unsupported dynamic imports and scanned TYPE_CHECKING imports (FR-011, SC-004)
            ├── fixture_harness.py                                # NEW: Subprocess & in-process fixture runner across harness.py VARIANTS (FR-013, FR-014, SC-005)
            ├── regenerate_fixtures.py                            # NEW: Explicit maintainer script to regenerate expected-collection.json snapshots
            ├── test_fixture_matrix.py                            # NEW: @pytest.mark.golden + unit verification across static resolution fixtures and 5 env variants (AC-5, FR-014, SC-001, SC-005)
            └── fixtures/                                         # NEW: Static Python fixture trees + dogwatch.toml + expected-collection.json (AC-5, FR-014)
                ├── README.md                                     # NEW: Fixture matrix layout & regeneration guide
                ├── absolute-and-aliases/                         # NEW: Absolute, multi-item, multiline parenthesized, aliases, wildcard, __future__, duplicate target lines
                ├── relative-and-namespace/                       # NEW: Single/multi-dot relative from __init__.py, leaf modules, PEP 420 namespace packages, multi-package roots
                ├── submodule-disambiguation/                     # NEW: from pkg import submod vs attr, excluded local submodules, external symbols, foo.py+foo/__init__.py collision, 0001_initial.py
                ├── scoped-and-type-checking/                     # NEW: def/async def/class/if/try/try*/with/for/match local imports, positive/alias/negative TYPE_CHECKING, dynamic imports ignored
                └── collection-diagnostics/                       # NEW: Invalid syntax + out-of-bounds relative import alongside valid sibling module
```

*Untouched workspace areas*: [fixtures/minimal/](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/minimal/dogwatch.toml), [fixtures/full-surface/](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/full-surface/dogwatch.toml), [`scanner/schemas/`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/schemas/report-0.3.schema.json), [`api/`](file:///Users/iliaglushkov/Documents/sandbox/contractor/api), and [`web/`](file:///Users/iliaglushkov/Documents/sandbox/contractor/web) remain unmodified.

---

## 5. Research Notes

Zero `NEEDS CLARIFICATION` items remain open. Below are the three operator-resolved clarification decisions from `frozen_spec.md` together with the CPython 3.11–3.14 and POSIX verification findings (gathered via codebase inspection, prior CD-2/CD-3 ADRs, and live web search) that govern implementation details.

### RN-1: CLI `dogwatch check` Scan Integration (`q-cli-scan-integration` → `FR-015`)
- **Decision**: Wire [`collect_imports`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/collector.py) into [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) in CD-7, preserving the exact function module (`dogwatch.cli`) and parameter signature `(cfg: DogwatchConfig) -> tuple[tuple[Finding, ...], tuple[Diagnostic, ...]]` asserted by [`test_scan_seam_signature_and_default_result`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py#L1109-L1116). Return `((), result.diagnostics)` and update [`test_trust_boundary.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py) and [`test_cli.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py) to assert package-scoped read-only isolation.
- **Rationale**: Ensures collection errors (`source-syntax-invalid`, `source-unreadable`, `import-unresolvable`) immediately flow into `dogwatch check` reports (`status = "inconclusive"`, exit code `2`, `stderr` mirror) while clean projects ([fixtures/minimal](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/minimal/expected-report.json), [fixtures/full-surface](file:///Users/iliaglushkov/Documents/sandbox/contractor/fixtures/full-surface/expected-report.json), [`minimal_project`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py#L41-L48)) continue to return `((), ())` and keep existing golden files byte-identical.
- **Alternatives Rejected**: Leaving [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84) as a no-op stub until policy evaluation lands (rejected: fails `US-3.5` and leaves collection diagnostics disconnected from CLI verification).

### RN-2: Collection Failure Diagnostic Taxonomy (`q-collection-diagnostic-ids` → `FR-016`)
- **Decision**: Emit three distinct kebab-case diagnostic IDs (`source = "dogwatch"`, `severity = "error"`) defined in [`diagnostics.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py): [`SOURCE_SYNTAX_INVALID`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L10) (`"source-syntax-invalid"`), `SOURCE_UNREADABLE` (`"source-unreadable"`), and `IMPORT_UNRESOLVABLE` (`"import-unresolvable"`).
- **Rationale**: Distinguishes broken Python syntax/encoding from OS/permission/oversize/non-regular file failures and PEP 328 top-level package escapes, aligning with CD-3 ADR §2.12 ([7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md#L404-L415)) and existing [`SOURCE_SYNTAX_INVALID`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L10).
- **Alternatives Rejected**: Collapsing all collection errors into `"source-syntax-invalid"` (rejected: mislabels `chmod 000` files and valid-syntax out-of-bounds relative imports as syntax errors).

### RN-3: Per-Item `ast.alias` Token Coordinates (`q-import-edge-location` → `FR-017`)
- **Decision**: Record `line = alias.lineno` and `column = alias.col_offset + 1` from each `ast.alias` node in `ast.Import.names` and `ast.ImportFrom.names` rather than from the enclosing statement keyword.
- **Rationale**: Verified via CPython 3.11–3.14 `Parser/Python.asdl` and `Grammar/python.gram` (per web search): since Python 3.10 (`bpo-43798`), every `ast.alias` carries 1-indexed `lineno` and 0-indexed `col_offset` pointing strictly to the imported target token (`sub_b` on its own line in `from pkg import (\n    sub_a,\n    sub_b as b,\n)`, and `*` in `from pkg import *` via `_PyPegen_alias_for_star`), invariant across CPython 3.11–3.14. Adding `1` to `col_offset` satisfies [`Locator`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L30-L37) / [report-0.3.schema.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/schemas/report-0.3.schema.json#L65-L66) (`minimum: 1`).
- **Alternatives Rejected**: Using `stmt.lineno` / `stmt.col_offset + 1` (rejected: collapses multiline parenthesized imports onto the `from` line and multi-target `import a, b` onto identical coordinates).

### RN-4: Raw-Byte `ast.parse` & Cross-Version Error Normalization (CPython 3.11–3.14)
- **Decision**: Pass raw `bytes` directly to `ast.parse(raw_bytes, filename=rel_posix_path)` and catch `(SyntaxError, ValueError, UnicodeDecodeError, LookupError, RecursionError, MemoryError)` to emit `SOURCE_SYNTAX_INVALID` with normalized, host-independent messages (`f"{path}:{lineno}: {msg}"` when `lineno` is an `int >= 1`, else `f"{path}: {msg}"`).
- **Rationale**: Verified via CPython 3.11–3.14 release notes and parser behavior (per web search):
  1. Passing `str` to `ast.parse()` sets `PyCF_SOURCE_IS_UTF8` and raises `SyntaxError: encoding declaration in Unicode string` on valid PEP 263 `# -*- coding: latin-1 -*-` files, whereas passing `bytes` natively honors UTF-8 BOMs and PEP 263 encoding cookies (`Edge Cases`).
  2. Embedded `\x00` bytes raised `ValueError` in CPython `<= 3.11.3` and `SyntaxError` in `>= 3.11.4` / `3.12`–`3.14` (`gh-96670`), with slight wording differences (`"source code string cannot contain null bytes"` vs `"source code cannot contain null bytes"`). Detecting `b"\x00" in raw_bytes` (or normalizing null-byte `ValueError`/`SyntaxError` messages to `f"{path}: source code cannot contain null bytes"`) guarantees byte-identical diagnostics across every CPython 3.11–3.14 point release (`FR-010`, `FR-013`).
  3. Deeply nested expressions can raise `RecursionError`, `MemoryError`, or `SyntaxError` depending on interpreter stack limits; catching all six exception classes prevents unhandled crashes (`SC-003`).
- **Alternatives Rejected**: Pre-decoding with `bytes.decode("utf-8")` (rejected: breaks valid PEP 263 non-UTF-8 Python files) or `tokenize.open()` (rejected: opens files by path without `O_NOFOLLOW | O_NONBLOCK` regular-file checks).

### RN-5: Non-Blocking Symlink-Safe File Reads & `test_trust_boundary.py` Compatibility
- **Decision**: During discovery, skip any `os.DirEntry` where `entry.is_symlink()` is `True` (and verify no segment of `<root>/<name>` under `config_dir` is a symlink). When reading a selected non-excluded source file, call `os.open(fs_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))` using the concrete filesystem path `fs_path` (not bare basename + `dir_fd`), inspect `os.fstat(fd)` to require `stat.S_ISREG(st.st_mode)`, read in bounded chunks up to `MAX_SOURCE_BYTES + 1` (`10 MiB + 1`), and map any `OSError`, non-regular inode, or `> 10 MiB` payload to `SOURCE_UNREADABLE` with deterministic non-localized error messages.
- **Rationale**:
  1. Per POSIX web search verification, opening a FIFO without `O_NONBLOCK` blocks indefinitely waiting for a writer; `O_NONBLOCK` + `os.fstat(fd)` + `stat.S_ISREG` immediately rejects FIFOs, sockets, directories, and device nodes without blocking or TOCTOU races (`Edge Cases`, `FR-010`). `O_NOFOLLOW` atomically rejects trailing symlinks (`ELOOP` on Linux/macOS, `EMLINK` on FreeBSD).
  2. Passing the concrete `fs_path` to `os.open` preserves compatibility with [`test_trust_boundary.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L57-L61), whose monkeypatched opener recorder resolves `os.path.realpath(os.fsdecode(args[0]))` against `cwd`.
  3. Formatting `SOURCE_UNREADABLE` messages from `errno` categories / deterministic English reasons (rather than raw libc `strerror` when locale varies) guarantees 100% identical diagnostic messages across all 5 `LC_ALL` variants in [`harness.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/golden/harness.py#L20-L26) (`FR-013`, `SC-005`).
- **Alternatives Rejected**: `Path.read_bytes()` or `builtins.open()` (rejected: follows trailing symlinks, blocks on FIFOs, and allocates unbounded buffers before size check); `dir_fd`-relative `os.open("leaf.py", ..., dir_fd=...)` (rejected: `args[0]` is a bare segment that resolves against `tmp_path` CWD in `test_trust_boundary.py` recorders).

### RN-6: Positive `TYPE_CHECKING` Guard & Module-Local Alias Detection
- **Decision**: Walk compound AST statement lists sequentially in source order, maintaining lexical sets `typing_modules` (initially `{"typing", "typing_extensions"}`) and `type_checking_names` (initially `{"TYPE_CHECKING"}`). Update alias sets when encountering `import typing as <alias>`, `import typing_extensions as <alias>`, `from typing import TYPE_CHECKING as <alias>`, `from typing_extensions import TYPE_CHECKING as <alias>`, or simple alias assignment `X = <positive_tc_expr>`. Mark `in_type_checking = True` strictly while descending `stmt.body` of a non-`elif` `ast.If` whose `stmt.test` is either `ast.Name(id in type_checking_names)` or `ast.Attribute(value=ast.Name(id in typing_modules), attr="TYPE_CHECKING")` (propagating `in_type_checking = True` into nested statements inside that positive `body`, while keeping `stmt.orelse`, `elif` clauses, `not TYPE_CHECKING`, compound `and`/`or` expressions, and `if False:` at the enclosing `in_type_checking` value).
- **Rationale**: Matches `FR-011`, `US-1.4`, `Edge Cases`, and CD-3 ADR §2.6 ([7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-research-paper.md#L193-L207)), avoiding `grimp`/`ruff`'s `else`-branch false-exemption quirk documented in [7ee72c98-20e3-41ff-9321-386775b7a72e-2e60f382-import-linter-semantics-verification-3a91c4e7.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/.am/reports/7ee72c98-20e3-41ff-9321-386775b7a72e-2e60f382-import-linter-semantics-verification-3a91c4e7.md#L128-L131).
- **Alternatives Rejected**: `ast.walk(tree)` (rejected: loses lexical parent/branch context needed to distinguish `if TYPE_CHECKING:` `body` from `orelse` and nested scopes).

---

## 6. Data Model

All entities use `@dataclass(frozen=True)` in [`scanner/src/dogwatch/python/model.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/model.py) (reusing existing [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L46-L48), [`ExclusionDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/exclude.py#L16-L17), and [`Diagnostic`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L18-L22)) and preserve the exact names in `frozen_spec.md`.

### 6.1 `DiscoveredModule`
Represents a first-party Python module or package discovered beneath a declared [`PackageDecl`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L46-L48) (`FR-001`, `FR-002`, `FR-013`).

| Field | Type | Validation / Invariants |
|---|---|---|
| `module_name` | `str` | Non-empty canonical dotted name starting with `<PackageDecl.name>` (e.g., `"bookshop"`, `"bookshop.domain.catalog"`, `"bookshop.migrations.0001_initial"`). |
| `path` | `str \| None` | Config-relative POSIX path (`/` separators, normalized via `posixpath.normpath`, no leading `./` or `/`, e.g., `"src/bookshop/domain/catalog.py"`) for regular packages (`__init__.py`) and `.py` modules; `None` strictly for implicit PEP 420 namespace package directories lacking `__init__.py`. |
| `is_package` | `bool` | `True` for `__init__.py` files and implicit namespace package directories (`path is None`); `False` for all non-`__init__.py` `.py` module files. |
| `is_excluded` | `bool` | `True` when `path is not None` and `any(matches(excl.pattern, path) for excl in cfg.exclusions)`; always `False` when `path is None`. |

- **Canonical Ordering**: Sorted by `(module_name, path is None, path or "", not is_package)` — deterministic across OS `scandir` order; when `pkg/foo/__init__.py` and `pkg/foo.py` collide on disk, both `DiscoveredModule` entries are retained and non-excluded `.py` files are scanned in deterministic `path` order (`Edge Cases`).
- **State Transitions**:
  1. `Discovered on Disk` (via non-symlink `os.scandir` beneath `<config_dir>/<root>/<name>`, after built-in directory/extension filters)
  2. `Indexed in LocalModuleIndex` (all discovered modules, regardless of `is_excluded`)
  3. `Selected for Source Scan` (strictly when `path is not None and not is_excluded`)
  4. `Parsed` (yielding zero or more `ImportEdge` records and/or `Diagnostic` records)

### 6.2 `LocalModuleIndex`
Immutable lookup structure of all discovered first-party `module_name` entries across all declared `[[python.packages]]` entries (`FR-001`, `FR-002`, `FR-006`, `FR-013`).

| Field / Accessor | Type | Validation / Invariants |
|---|---|---|
| `modules` | `tuple[str, ...]` | Canonically sorted unique dotted `module_name` strings across all `DiscoveredModule` entries. |
| `packages` | `frozenset[str]` | Subset of `modules` indexed as packages (`is_package = True` under Python import precedence: regular `foo/__init__.py` > module `foo.py` > namespace `foo/`). |
| `__contains__(name: object) -> bool` | `bool` | O(1) membership test backed by an internal `frozenset[str]` over `modules`. |
| `is_package(name: str) -> bool` | `bool` | Returns `name in self.packages`. |

- **Collision Precedence Rule (`Edge Cases`)**:
  - Regular package `pkg/foo/__init__.py` + module `pkg/foo.py`: `"pkg.foo"` is in `modules` and `is_package("pkg.foo")` is `True` (regular package wins).
  - Module `pkg/foo.py` + namespace directory `pkg/foo/` (no `__init__.py`): `"pkg.foo"` and all `"pkg.foo.<child>"` entries are in `modules` (`"pkg.foo" in index` is `True`).

### 6.3 `ImportEdge`
Immutable evidence record representing a single resolved static import item in a scanned `.py` file (`FR-005`–`FR-008`, `FR-011`–`FR-013`, `FR-017`).

| Field | Type | Validation / Invariants |
|---|---|---|
| `source_module` | `str` | Non-empty `module_name` of the importing `DiscoveredModule`. |
| `target_module` | `str` | Non-empty resolved target module `R` (`<base>.<name>` if in `LocalModuleIndex`, else `<base>` for `from` imports; canonical module name for `import`; `<base>` for `*`). |
| `qualified_name` | `str` | Non-empty qualified target `Q` (`<base>.<name>` for `from <base> import <name>`; `<base>` for `*`; canonical module name for `import`). Either `target_module == qualified_name` or `qualified_name` starts with `target_module + "."`. |
| `path` | `str` | Non-empty config-relative POSIX path (`/` separators, no leading `./` or `/`), directly compatible with [`Locator.path`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L31). |
| `line` | `int` | `>= 1` (1-indexed line of the individual `ast.alias` token). |
| `column` | `int` | `>= 1` (1-indexed column `alias.col_offset + 1` of the individual `ast.alias` token). |
| `type_checking` | `bool` | `True` iff the statement resides inside the positive `body` of a recognized `TYPE_CHECKING` guard; `False` otherwise. |

- **Canonical Ordering (`sort_import_edges`)**: Sorted by `(path, line, column, source_module, target_module, qualified_name, type_checking)`. Duplicate target imports at distinct positions are preserved without deduplication (`Edge Cases`, `Assumptions`).

### 6.4 `CollectionResult`
Immutable aggregate output of a collection pass (`FR-013`, `FR-015`, `FR-016`).

| Field | Type | Validation / Invariants |
|---|---|---|
| `module_index` | `LocalModuleIndex` | Complete index of discovered local modules and packages. |
| `discovered_modules` | `tuple[DiscoveredModule, ...]` | Canonically ordered discovered module records. |
| `edges` | `tuple[ImportEdge, ...]` | Canonically ordered resolved import edges via `sort_import_edges`. |
| `diagnostics` | `tuple[Diagnostic, ...]` | Canonically ordered via [`sort_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/report.py#L128-L129); every emitted collection diagnostic has `source = "dogwatch"`, `severity = "error"`, and `id` in `{"source-syntax-invalid", "source-unreadable", "import-unresolvable"}`. |

### 6.5 Internal Seam Value Types (Parser ↔ Resolver)
Defined in [`scanner/src/dogwatch/python/model.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/model.py) so `parser.py` and `resolver.py` have zero circular or ad-hoc tuple coupling:
- `ParsedImportItem(name: str, asname: str | None, line: int, column: int)` — 1-indexed `line >= 1` and `column >= 1` extracted from `ast.alias`.
- `ParsedImportStatement(is_from: bool, module: str | None, level: int, items: tuple[ParsedImportItem, ...], statement_line: int, type_checking: bool)` — extracted static `import` (`is_from = False`, `level = 0`, `module = None`) or `from ... import` (`is_from = True`, `level >= 0`).

---

## 7. Interface Contracts

No HTTP endpoints, WebSocket streams, event topics, or message-queue protocols apply to CD-7 (the `api/` and `web/` services are untouched). Below are the binding internal Python module contracts and the CLI/report contract governing CD-7 execution and downstream policy evaluation.

### 7.1 `IC-PY-1`: Python Static-Import Collector Entry Point
- **Callable / Path**: `dogwatch.python.collector.collect_imports` (re-exported at `dogwatch.python.collect_imports`)
- **Signature**:
  ```python
  MAX_SOURCE_BYTES: Final[int] = 10 * 1024 * 1024

  def collect_imports(
      cfg: DogwatchConfig,
      *,
      config_dir: str | os.PathLike[str] | None = None,
      max_source_bytes: int = MAX_SOURCE_BYTES,
  ) -> CollectionResult: ...
  ```
- **Request / Input Schema**:
  - `cfg`: Validated [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60) containing `path_arg`, `packages: tuple[PackageDecl, ...]`, and `exclusions: tuple[ExclusionDecl, ...]`.
  - `config_dir`: Optional override directory; defaults to `os.path.dirname(cfg.path_arg) or "."`.
  - `max_source_bytes`: Defensive raw-byte cap per source file (`> 0`, default `10_485_760`).
- **Response Schema**: `CollectionResult` (never raises on broken/unreadable/unresolvable user source files).
- **Error / Diagnostic Codes** (`Diagnostic.source = "dogwatch"`, `Diagnostic.severity = "error"`):
  - `"source-syntax-invalid"` ([`SOURCE_SYNTAX_INVALID`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L10)): syntax error, indentation/tab error, embedded `\x00` byte, invalid UTF-8 / PEP 263 codec / UTF-8 BOM conflict / UTF-16 or UTF-32 byte stream, or AST recursion/memory exhaustion.
  - `"source-unreadable"` (`SOURCE_UNREADABLE`): `OSError` / permission denied on file or traversed package subdirectory, non-regular `.py` inode (FIFO, socket, device, directory), or file size `> max_source_bytes`.
  - `"import-unresolvable"` (`IMPORT_UNRESOLVABLE`): explicit relative import (`level >= 1`) whose dot count climbs above the importing module's declared top-level package (`level > len(anchor_parts)`).

### 7.2 `IC-PY-2`: Local Module Discovery Seam (`discovery.py`)
- **Callable / Path**: `dogwatch.python.discovery.discover_modules`
- **Signature**:
  ```python
  @dataclass(frozen=True)
  class DiscoveryResult:
      module_index: LocalModuleIndex
      discovered_modules: tuple[DiscoveredModule, ...]
      fs_paths: Mapping[tuple[str, str], str]  # (module_name, rel_posix_path) -> concrete fs path for scannable files
      diagnostics: tuple[Diagnostic, ...]

  def discover_modules(
      packages: Sequence[PackageDecl],
      exclusions: Sequence[ExclusionDecl],
      config_dir: str | os.PathLike[str],
  ) -> DiscoveryResult: ...
  ```
- **Contract Guarantees**:
  - Lists directories strictly beneath non-symlink `<config_dir>/<root>/<name>` via `os.scandir` (`follow_symlinks=False`).
  - Skips symlinks (`entry.is_symlink()`), hidden entries (`name.startswith(".")`), `__pycache__`, `site-packages`, subdirectories containing `pyvenv.cfg`, subdirectories containing `"."`, non-`.py` files (`.pyi`, `.pyc`, `.pyo`, etc.), and multi-dot stems (`"." in stem`).
  - Indexes single-segment non-identifier `.py` stems (e.g., `0001_initial.py`) and excluded `.py` files/subpackages in `LocalModuleIndex` (`FR-001`, `FR-002`, `Edge Cases`).
  - Emits `"source-unreadable"` diagnostics when `os.scandir` fails on a traversed directory without aborting sibling traversal (`FR-010`).

### 7.3 `IC-PY-3`: Safe Source Parser & Lexical/Index Resolver Seams (`parser.py`, `resolver.py`)
- **Parser Callable**: `dogwatch.python.parser.parse_source_file`
  ```python
  @dataclass(frozen=True)
  class ParseResult:
      statements: tuple[ParsedImportStatement, ...]
      diagnostics: tuple[Diagnostic, ...]

  def parse_source_file(
      fs_path: str,
      rel_path: str,
      *,
      max_source_bytes: int = MAX_SOURCE_BYTES,
  ) -> ParseResult: ...
  ```
  - Opens `fs_path` with `O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, validates `stat.S_ISREG(os.fstat(fd).st_mode)` and size `<= max_source_bytes` (else returns `("source-unreadable",)`), parses `raw_bytes` via `ast.parse(raw_bytes, filename=rel_path)` (mapping parse/encoding/null-byte/recursion/memory errors to `("source-syntax-invalid",)`), and extracts `ParsedImportStatement` items in lexical order with 1-indexed `(alias.lineno, alias.col_offset + 1)` and `type_checking` flags while ignoring dynamic constructs (`FR-003`, `FR-004`, `FR-010`, `FR-011`, `FR-017`).
- **Resolver Callable**: `dogwatch.python.resolver.resolve_module_imports`
  ```python
  def resolve_module_imports(
      importing: DiscoveredModule,
      statements: Sequence[ParsedImportStatement],
      module_index: LocalModuleIndex,
  ) -> tuple[tuple[ImportEdge, ...], tuple[Diagnostic, ...]]: ...
  ```
  - Requires `importing.path is not None`. Ignores `from __future__ import ...`; resolves direct `import`, wildcard `*`, PEP 328 relative anchors (`__init__.py` vs leaf `.py`), and `<base>.<name>` lookups in `module_index`; emits `"import-unresolvable"` (`message = f"{importing.path}:{stmt.statement_line}: relative import climbs above top-level package '{top_pkg}'"`) when `stmt.level > len(anchor_parts)` and continues resolving subsequent statements (`FR-005`–`FR-009`, `FR-016`, `FR-017`).

### 7.4 `IC-CLI-1`: `dogwatch check` / `dogwatch.cli.scan` Contract
- **Command / Function**: `dogwatch check [--config PATH] [--output PATH|-] [--baseline-ref REF]` → [`dogwatch.cli.scan(cfg: DogwatchConfig)`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84)
- **Request**: Validated [`DogwatchConfig`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/config.py#L51-L60).
- **Response**:
  - `dogwatch.cli.scan(cfg)` returns `((), result.diagnostics)`.
  - JSON report conforms to [report-0.3.schema.json](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/schemas/report-0.3.schema.json): `findings` contains `[]` for Python (plus any OpenAPI findings if `policy.contracts` is non-empty); `diagnostics` contains canonically sorted `Diagnostic` objects.
  - `stderr`: Mirrors `dogwatch:<id>: <message>\n` in exact report `diagnostics` order via [`render_diagnostics`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L33-L34).
- **Exit Codes**:
  - `0` ([`EXIT_OK`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L12)): `status = "pass"` (zero error diagnostics and zero unwaived error findings).
  - `2` ([`EXIT_ERROR`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py#L14)): `status = "inconclusive"` whenever any collection error diagnostic (`source-syntax-invalid`, `source-unreadable`, `import-unresolvable`) is present (`US-3.5`, `FR-015`).

---

## 8. Parallelization Strategy

Designed for `team_work=True` and `max_concurrency=3` with strict dependency gates and zero overlapping file write scopes within any concurrent wave.

### 8.1 Wave Topology & Ownership Boundaries

```text
Wave 0: [F0: Foundation Models & Diagnostic IDs]  (1 worker)
              │
              ├──────────────────────────────┬──────────────────────────────┐
              ▼                              ▼                              ▼
Wave 1: [W1-A: Discovery & Index]   [W1-B: Safe Parser & AST]    [W1-C: Resolver Engine]   (3 concurrent workers)
              │                              │                              │
              └──────────────────────────────┼──────────────────────────────┘
                                             ▼
                          ── Integration Checkpoint 1 ──
                                             │
                                             ▼
Wave 2:          [W2: Collector Coordinator & CLI scan() Seam]                             (1 worker)
                                             │
              ┌──────────────────────────────┼──────────────────────────────┐
              ▼                              ▼                              ▼
Wave 3: [W3-A: Static Fixture Matrix] [W3-B: CLI & Trust Isolation] [W3-C: Docs & Scope]   (3 concurrent workers)
              │                              │                              │
              └──────────────────────────────┼──────────────────────────────┘
                                             ▼
                          ── Integration Checkpoint 2 ──
```

| Stream ID | Wave | Write Scope (Exclusive Ownership) | Upstream Dependencies | Spec Coverage |
|---|---|---|---|---|
| **F0** (`foundation-models-and-diagnostics`) | 0 | [scanner/src/dogwatch/diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py), [scanner/src/dogwatch/python/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/__init__.py), [scanner/src/dogwatch/python/model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/model.py), [scanner/tests/test_diagnostics.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_diagnostics.py), [scanner/tests/python/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/__init__.py), [scanner/tests/python/test_model.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_model.py) | None | `FR-001`, `FR-012`, `FR-013`, `FR-016` |
| **W1-A** (`discovery-and-index`) | 1 | [scanner/src/dogwatch/python/discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/discovery.py), [scanner/tests/python/test_discovery.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_discovery.py) | `F0` | `AC-2`, `FR-001`–`FR-003`, `FR-010`, `FR-013`, `FR-016` |
| **W1-B** (`safe-parser-and-ast`) | 1 | [scanner/src/dogwatch/python/parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/parser.py), [scanner/tests/python/test_parser.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_parser.py) | `F0` | `AC-1`, `AC-3`, `AC-4`, `FR-003`, `FR-004`, `FR-010`–`FR-012`, `FR-016`, `FR-017` |
| **W1-C** (`lexical-and-index-resolver`) | 1 | [scanner/src/dogwatch/python/resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/resolver.py), [scanner/tests/python/test_resolver.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_resolver.py) | `F0` | `AC-1`, `AC-2`, `FR-004`–`FR-009`, `FR-012`, `FR-016`, `FR-017` |
| **W2** (`collector-and-cli-seam`) | 2 | [scanner/src/dogwatch/python/collector.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/collector.py), [scanner/src/dogwatch/python/__init__.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/__init__.py), [scanner/src/dogwatch/cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py), [scanner/tests/python/test_collector.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_collector.py), [scanner/tests/python/test_faults.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_faults.py) | `W1-A`, `W1-B`, `W1-C` | `AC-3`, `FR-010`, `FR-013`, `FR-015`, `FR-016`, `US-3.5` |
| **W3-A** (`static-fixture-matrix`) | 3 | [scanner/tests/python/fixtures/](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/fixtures) (`README.md` + 5 fixture cases), [scanner/tests/python/fixture_harness.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/fixture_harness.py), [scanner/tests/python/regenerate_fixtures.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/regenerate_fixtures.py), [scanner/tests/python/test_fixture_matrix.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_fixture_matrix.py) | `W2` | `AC-5`, `FR-013`, `FR-014`, `US-5`, `SC-001`, `SC-002`, `SC-005` |
| **W3-B** (`cli-and-trust-isolation`) | 3 | [scanner/tests/test_trust_boundary.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py), [scanner/tests/test_cli.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_cli.py), [scanner/tests/test_module_structure.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_module_structure.py) | `W2` | `FR-003`, `FR-015`, `US-3.5`, `SC-003`, `SC-004` |
| **W3-C** (`docs-and-v1-scope`) | 3 | [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md), [scanner/tests/python/test_docs_scope.py](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/python/test_docs_scope.py) | `W2` | `AC-4`, `FR-011`, `US-4.2`, `SC-004` |

### 8.2 Integration Seams & Cross-Worker Handoffs

1. **`F0` → Wave 1 (`model.py` & `diagnostics.py` Freeze)**: Wave 1 workers (`W1-A`, `W1-B`, `W1-C`) must treat [`model.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/model.py) and [`diagnostics.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/diagnostics.py) as read-only. Neither `W1-A`, `W1-B`, nor `W1-C` may edit [`scanner/src/dogwatch/python/__init__.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/python/__init__.py) during Wave 1; `W2` updates `__init__.py` to re-export `collect_imports` and `discover_modules`.
2. **Acyclic Subpackage Rule**: Inside `dogwatch.python`, imports must strictly follow the topological order `model` ← `{discovery, parser, resolver}` ← `collector` ← `dogwatch.cli`. `discovery`, `parser`, and `resolver` must not import one another.
3. **`W2` → `W3-B` (`dogwatch.cli.scan` Seam)**: Because `W2` activates source collection inside [`dogwatch.cli.scan`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/src/dogwatch/cli.py#L81-L84), CD-6's pre-collector assertions in [`test_trust_boundary.py`](file:///Users/iliaglushkov/Documents/sandbox/contractor/scanner/tests/test_trust_boundary.py#L84-L128) (which previously asserted zero file opens under `packages`) are expected to transition in `W3-B` to package-scoped read-only assertions before `Integration Checkpoint 2`.
4. **Integration Checkpoint 1 (after Wave 1)**: Run `cd scanner && uv run --locked ruff check src/dogwatch/python tests/python && uv run --locked mypy && uv run --locked pytest tests/python/test_model.py tests/python/test_discovery.py tests/python/test_parser.py tests/python/test_resolver.py`.
5. **Integration Checkpoint 2 (after Wave 3)**: Run full workspace verification matrix below.

### 8.3 Workspace Verification Matrix

All verification steps execute locally in this workspace without remote CI, network access, pull requests, or deployments:

| Requirement / Criterion | Verification Target | Workspace Command |
|---|---|---|
| **Formatting, Lint & Strict Typing** (`mypy --strict`, `ruff`) | All new and modified files under `scanner/src` and `scanner/tests` | `make lint-scanner` |
| **`AC-1`, `SC-001` (Resolution Form Accuracy)** | Absolute, multi-item, multiline parenthesized, single/multi-dot relative, namespace packages, aliases, wildcards, `__future__`, nested scopes, per-item 1-indexed `(line, column)` | `make test-scanner` and `make test-fixtures` |
| **`AC-2`, `SC-002` (Submodule Bypass Prevention)** | `LocalModuleIndex` disambiguation for regular modules, subpackages, namespace subpackages, and `python.exclude` local submodules vs. attributes/externals | `make test-scanner` and `make test-fixtures` |
| **`AC-3`, `FR-009`, `FR-010`, `FR-015`, `FR-016`, `SC-003` (Fault Resilience & CLI Diagnostics)** | `source-syntax-invalid`, `source-unreadable`, `import-unresolvable` diagnostics, sibling continuity, `dogwatch check` `status = "inconclusive"` & exit `2` | `make test-scanner` (specifically `tests/python/test_faults.py` and `tests/test_cli.py`) |
| **`AC-4`, `FR-003`, `FR-011`, `FR-015`, `SC-004` (Dynamic Imports, Docs & Trust-Boundary Isolation)** | Zero edges/diagnostics on dynamic imports; `TYPE_CHECKING` positive/alias scanning; zero imported user modules; zero excluded/symlinked/out-of-package opens; [README.md](file:///Users/iliaglushkov/Documents/sandbox/contractor/README.md) scope docs | `make test-scanner` (specifically `tests/test_trust_boundary.py`, `tests/test_isolation.py`, `tests/test_module_structure.py`, `tests/python/test_docs_scope.py`) |
| **`AC-5`, `FR-013`, `FR-014`, `SC-005` (Static Fixtures, Cross-Env Determinism & RSS Budget)** | 5 static fixture suites across all 5 `VARIANTS` (`TZ`, `LC_ALL`, `LANG`, `HOME`, `cwd`, `PYTHONHASHSEED`); peak child RSS `<= 200 MB`; untouched root goldens | `make test-fixtures`, `make test-scanner` (`tests/test_resources.py`), and `git diff --exit-code fixtures/` |
| **Cross-Interpreter Matrix (CPython 3.11–3.14)** | Parser, encoding, null-byte, and AST coordinate parity across supported CPython versions | `for py in 3.11 3.12 3.13 3.14; do UV_PYTHON=$py make test-scanner test-fixtures; done` |
