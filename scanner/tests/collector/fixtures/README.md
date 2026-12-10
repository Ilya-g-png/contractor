# Collector Fixture Matrix

Static Python fixture trees and pinned `CollectionResult` goldens for the V1 static-import collector (`scanner/tests/collector/test_fixture_matrix.py`).

## Layout

Each fixture is one directory `scanner/tests/collector/fixtures/<kebab-name>/` containing:

- `dogwatch.toml` - the validated Dogwatch policy declaring `[python]` packages and optional exclusions.
- `src/...` - static `.py` source files (never imported, installed, or executed).
- `expected-collection.json` - canonical UTF-8 JSON serialization of `CollectionResult` (`module_index`, `modules`, `edges`, `diagnostics`), pinning `(source_module, target_module, qualified_name, path, line, column, type_checking)` for every collected edge.

## Fixture Cases

- `absolute-and-aliases/` - top-level absolute module and submodule imports (`import os`, `import urllib.parse`, `import app.core`, `import app.domain.service`, `import __future__`), multi-item imports, parenthesized multiline imports, `as` aliases, `from __future__` skipping, and duplicate target imports.
- `relative-and-namespaces/` - single-dot and multi-dot relative imports across regular modules, `__init__.py` packages, and implicit namespace subpackages (`pkg.ns`, `pkg.ns.deep`), plus absolute, relative, and external wildcard `*` imports.
- `disambiguation-and-exclusions/` - `from <package> import <submodule>` vs. `<attribute>` disambiguation via `LocalModuleIndex`, including an excluded syntactically invalid local submodule (`src/shop/legacy/broken.py`) that is skipped for parsing while remaining indexed to prevent boundary bypass, plus external symbols.
- `scopes-type-checking-and-dynamic/` - nested lexical scopes (`def`, `async def`, `class`, methods, `if`/`else`, `for`/`else`, `while`, `with`, `try`/`except`/`else`/`finally`, `match`/`case`), positive vs. negative/compound/else/shadowed `TYPE_CHECKING` blocks (`typing` and `typing_extensions` aliases), duplicate target imports across runtime and `TYPE_CHECKING` blocks, and dynamic-import non-guessing (`importlib.import_module`, `__import__`, `exec`, `eval`).
- `diagnostics-unresolvable-and-syntax/` - `import-unresolvable` diagnostics for relative imports climbing above the top-level package (including single diagnostic per multi-item statement) and `source-syntax-invalid` diagnostics for unexcluded invalid Python files while sibling valid modules continue collecting.

## Tooling Exclusions

`scanner/pyproject.toml` excludes `tests/collector/fixtures` from `ruff`, `mypy`, and `pytest` collection because fixtures intentionally include syntactically invalid `.py` files and unformatted import layouts.

## Verification

- `make test-scanner` runs in-process verification against `expected-collection.json`, checking schema fields, zero fixture mutations, and zero host-path leaks.
- `make test-fixtures` runs `@pytest.mark.golden` subprocess sweeps across all 5 `(TZ, LC_ALL, LANG, HOME, PYTHONHASHSEED, cwd)` environment variants from `scanner/tests/golden/harness.py`.
