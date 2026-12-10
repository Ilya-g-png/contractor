import ast
import graphlib
import sys
from pathlib import Path

import pytest

import dogwatch.collector as collector_pkg
import dogwatch.collector.resolver as resolver_mod
from dogwatch.collector import (
    CollectionResult,
    DiscoveredModule,
    ImportEdge,
    LocalModuleIndex,
    collect_python_imports,
)
from dogwatch.collector.discovery import (
    SourceFile,
    discover_packages,
    read_source_bytes,
)
from dogwatch.collector.model import sort_import_edges, sort_modules
from dogwatch.collector.parser import RawImportItem, parse_static_imports
from dogwatch.collector.resolver import resolve_file_imports
from dogwatch.config import DogwatchConfig, PackageDecl
from dogwatch.diagnostics import (
    IMPORT_UNRESOLVABLE,
    SOURCE_SYNTAX_INVALID,
    SOURCE_UNREADABLE,
    Diagnostic,
)
from dogwatch.exclude import ExclusionDecl
from dogwatch.report import sort_diagnostics

COLLECTOR_DIR = Path(__file__).resolve().parents[2] / "src" / "dogwatch" / "collector"


def _source_file(
    module_name: str,
    path: str,
    *,
    is_package: bool = False,
    top_package: str | None = None,
) -> SourceFile:
    return SourceFile(
        module_name=module_name,
        path=path,
        fs_path=f"/abs/{path}",
        is_package=is_package,
        top_package=top_package or module_name.partition(".")[0],
    )


def _resolve_source(
    source_file: SourceFile,
    code: str,
    module_index: LocalModuleIndex,
) -> tuple[tuple[ImportEdge, ...], tuple[Diagnostic, ...]]:
    parsed = parse_static_imports(source_file.path, code.encode("utf-8"))
    assert not isinstance(parsed, Diagnostic)
    return resolve_file_imports(source_file, parsed, module_index)


def _make_config(
    tmp_path: Path,
    packages: tuple[PackageDecl, ...],
    exclusions: tuple[ExclusionDecl, ...] = (),
) -> DogwatchConfig:
    cfg_path = tmp_path / "dogwatch.toml"
    cfg_path.write_text("", encoding="utf-8")
    return DogwatchConfig(
        path_arg=str(cfg_path),
        raw=b"",
        packages=packages,
        exclusions=exclusions,
        rules=(),
        contracts=(),
    )


def test_public_collector_reexports_and_all() -> None:
    assert collector_pkg.__all__ == [
        "CollectionResult",
        "DiscoveredModule",
        "ImportEdge",
        "LocalModuleIndex",
        "collect_python_imports",
    ]
    assert collect_python_imports is resolver_mod.collect_python_imports


def test_resolve_direct_imports_and_aliases() -> None:
    sf = _source_file("app.ui", "src/app/ui.py")
    code = (
        "import os\n"
        "import app.domain.service as svc\n"
        "import json, app.core as core\n"
        "import __future__\n"
    )
    edges, diagnostics = _resolve_source(
        sf, code, LocalModuleIndex(frozenset({"app", "app.ui", "app.core"}))
    )

    assert diagnostics == ()
    assert edges == (
        ImportEdge("app.ui", "os", "os", "src/app/ui.py", 1, 8, False),
        ImportEdge(
            "app.ui",
            "app.domain.service",
            "app.domain.service",
            "src/app/ui.py",
            2,
            8,
            False,
        ),
        ImportEdge("app.ui", "json", "json", "src/app/ui.py", 3, 8, False),
        ImportEdge("app.ui", "app.core", "app.core", "src/app/ui.py", 3, 14, False),
        ImportEdge("app.ui", "__future__", "__future__", "src/app/ui.py", 4, 8, False),
    )


def test_resolve_skips_from_future_imports_with_zero_edges_and_diagnostics() -> None:
    sf = _source_file("app.ui", "src/app/ui.py")
    code = (
        "from __future__ import annotations, division\nfrom .__future__ import helper\n"
    )
    edges, diagnostics = _resolve_source(
        sf,
        code,
        LocalModuleIndex(frozenset({"app", "app.ui", "app.__future__"})),
    )

    assert diagnostics == ()
    assert edges == (
        ImportEdge(
            "app.ui",
            "app.__future__",
            "app.__future__.helper",
            "src/app/ui.py",
            2,
            25,
            False,
        ),
    )


def test_resolve_star_imports_absolute_and_relative() -> None:
    sf = _source_file("app.sub.mod", "src/app/sub/mod.py", is_package=False)
    code = "from app.domain import *\nfrom . import *\nfrom ..other import *\n"
    edges, diagnostics = _resolve_source(
        sf,
        code,
        LocalModuleIndex(frozenset({"app", "app.sub", "app.sub.mod", "app.domain"})),
    )

    assert diagnostics == ()
    assert edges == (
        ImportEdge(
            "app.sub.mod",
            "app.domain",
            "app.domain",
            "src/app/sub/mod.py",
            1,
            24,
            False,
        ),
        ImportEdge(
            "app.sub.mod", "app.sub", "app.sub", "src/app/sub/mod.py", 2, 15, False
        ),
        ImportEdge(
            "app.sub.mod", "app.other", "app.other", "src/app/sub/mod.py", 3, 21, False
        ),
    )


def test_resolve_from_import_disambiguates_local_submodules_vs_symbols() -> None:
    sf = _source_file("app.api", "src/app/api.py")
    module_index = LocalModuleIndex(
        frozenset(
            {
                "app",
                "app.api",
                "app.sub",
                "app.excluded_sub",
                "app.ns_pkg",
            }
        )
    )
    code = (
        "from app import sub, excluded_sub, ns_pkg, Helper as H\nfrom os import path\n"
    )
    edges, diagnostics = _resolve_source(sf, code, module_index)

    assert diagnostics == ()
    assert edges == (
        ImportEdge("app.api", "app.sub", "app.sub", "src/app/api.py", 1, 17, False),
        ImportEdge(
            "app.api",
            "app.excluded_sub",
            "app.excluded_sub",
            "src/app/api.py",
            1,
            22,
            False,
        ),
        ImportEdge(
            "app.api", "app.ns_pkg", "app.ns_pkg", "src/app/api.py", 1, 36, False
        ),
        ImportEdge("app.api", "app", "app.Helper", "src/app/api.py", 1, 44, False),
        ImportEdge("app.api", "os", "os.path", "src/app/api.py", 2, 16, False),
    )


def test_resolve_relative_imports_package_vs_module_anchoring() -> None:
    index = LocalModuleIndex(
        frozenset(
            {
                "pkg",
                "pkg.sub",
                "pkg.sub.mod",
                "pkg.sub.sib",
                "pkg.sub.child",
                "pkg.other",
            }
        )
    )

    pkg_sf = _source_file("pkg.sub", "src/pkg/sub/__init__.py", is_package=True)
    pkg_code = (
        "from . import sib, symbol\n"
        "from .child import fn\n"
        "from .. import other, TOP_CONST\n"
        "from ..other import Thing\n"
    )
    pkg_edges, pkg_diags = _resolve_source(pkg_sf, pkg_code, index)
    assert pkg_diags == ()
    assert [(e.target_module, e.qualified_name) for e in pkg_edges] == [
        ("pkg.sub.sib", "pkg.sub.sib"),
        ("pkg.sub", "pkg.sub.symbol"),
        ("pkg.sub.child", "pkg.sub.child.fn"),
        ("pkg.other", "pkg.other"),
        ("pkg", "pkg.TOP_CONST"),
        ("pkg.other", "pkg.other.Thing"),
    ]

    mod_sf = _source_file("pkg.sub.mod", "src/pkg/sub/mod.py", is_package=False)
    mod_edges, mod_diags = _resolve_source(mod_sf, pkg_code, index)
    assert mod_diags == ()
    assert [(e.target_module, e.qualified_name) for e in mod_edges] == [
        ("pkg.sub.sib", "pkg.sub.sib"),
        ("pkg.sub", "pkg.sub.symbol"),
        ("pkg.sub.child", "pkg.sub.child.fn"),
        ("pkg.other", "pkg.other"),
        ("pkg", "pkg.TOP_CONST"),
        ("pkg.other", "pkg.other.Thing"),
    ]


@pytest.mark.parametrize(
    ("sf", "bad_code"),
    [
        (
            _source_file("pkg", "src/pkg/__init__.py", is_package=True),
            "from .. import a, b\n",
        ),
        (
            _source_file("pkg.a", "src/pkg/a.py", is_package=False),
            "from .. import a, b\n",
        ),
        (
            _source_file("pkg.sub", "src/pkg/sub/__init__.py", is_package=True),
            "from ... import a, b\n",
        ),
        (
            _source_file("pkg.sub.mod", "src/pkg/sub/mod.py", is_package=False),
            "from ...other import a, b\n",
        ),
    ],
)
def test_resolve_climbing_relative_import_emits_one_diagnostic_per_stmt(
    sf: SourceFile,
    bad_code: str,
) -> None:
    code = f"{bad_code}import os\n"
    edges, diagnostics = _resolve_source(sf, code, LocalModuleIndex(frozenset({"pkg"})))

    assert diagnostics == (
        Diagnostic(
            source="dogwatch",
            id=IMPORT_UNRESOLVABLE,
            severity="error",
            message=(
                f"{sf.path}:1: relative import climbs above "
                f"top-level package '{sf.top_package}'"
            ),
        ),
    )
    assert edges == (ImportEdge(sf.module_name, "os", "os", sf.path, 2, 8, False),)


def test_resolve_two_unresolvable_statements_on_same_line_emit_two_diagnostics() -> (
    None
):
    sf = _source_file("pkg.a", "src/pkg/a.py", is_package=False)
    code = "from .. import x, y; from ... import z\nimport sys\n"
    edges, diagnostics = _resolve_source(sf, code, LocalModuleIndex(frozenset({"pkg"})))

    expected_msg = (
        "src/pkg/a.py:1: relative import climbs above top-level package 'pkg'"
    )
    assert diagnostics == (
        Diagnostic("dogwatch", IMPORT_UNRESOLVABLE, "error", expected_msg),
        Diagnostic("dogwatch", IMPORT_UNRESOLVABLE, "error", expected_msg),
    )
    assert edges == (ImportEdge("pkg.a", "sys", "sys", "src/pkg/a.py", 2, 8, False),)


def test_resolve_preserves_type_checking_flag() -> None:
    sf = _source_file("pkg.a", "src/pkg/a.py", is_package=False)
    items = (
        RawImportItem(False, None, 0, "pkg.b", 3, 12, 3, 5, True),
        RawImportItem(True, "pkg", 0, "c", 4, 20, 4, 5, True),
        RawImportItem(True, "pkg", 0, "d", 5, 16, 5, 1, False),
    )
    edges, diagnostics = resolve_file_imports(
        sf, items, LocalModuleIndex(frozenset({"pkg", "pkg.b", "pkg.c"}))
    )

    assert diagnostics == ()
    assert edges == (
        ImportEdge("pkg.a", "pkg.b", "pkg.b", "src/pkg/a.py", 3, 12, True),
        ImportEdge("pkg.a", "pkg.c", "pkg.c", "src/pkg/a.py", 4, 20, True),
        ImportEdge("pkg.a", "pkg", "pkg.d", "src/pkg/a.py", 5, 16, False),
    )


def test_collect_discovers_all_packages_before_resolving_any_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "src" / "alpha").mkdir(parents=True)
    (tmp_path / "src" / "alpha" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "alpha" / "use_beta.py").write_text(
        "from beta import sub, symbol\n", encoding="utf-8"
    )

    (tmp_path / "libs" / "beta").mkdir(parents=True)
    (tmp_path / "libs" / "beta" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "libs" / "beta" / "sub.py").write_text("", encoding="utf-8")

    cfg = _make_config(
        tmp_path,
        packages=(
            PackageDecl(name="alpha", root="src"),
            PackageDecl(name="beta", root="libs"),
        ),
    )

    events: list[str] = []

    def traced_discover(
        c: DogwatchConfig,
    ) -> tuple[
        LocalModuleIndex,
        tuple[DiscoveredModule, ...],
        tuple[SourceFile, ...],
        tuple[Diagnostic, ...],
    ]:
        events.append("discover:start")
        out = discover_packages(c)
        events.append("discover:end")
        return out

    real_resolve = resolver_mod.resolve_file_imports

    def traced_resolve(
        sf: SourceFile,
        items: tuple[RawImportItem, ...],
        idx: LocalModuleIndex,
    ) -> tuple[tuple[ImportEdge, ...], tuple[Diagnostic, ...]]:
        events.append(f"resolve:{sf.module_name}")
        return real_resolve(sf, items, idx)

    monkeypatch.setattr(resolver_mod, "discover_packages", traced_discover)
    monkeypatch.setattr(resolver_mod, "resolve_file_imports", traced_resolve)

    result = collect_python_imports(cfg)

    assert events[:2] == ["discover:start", "discover:end"]
    assert all(ev.startswith("resolve:") for ev in events[2:])
    assert result.diagnostics == ()
    assert [
        (e.source_module, e.target_module, e.qualified_name) for e in result.edges
    ] == [
        ("alpha.use_beta", "beta.sub", "beta.sub"),
        ("alpha.use_beta", "beta", "beta.symbol"),
    ]


def test_collect_end_to_end_excluded_submodules_namespace_packages_and_diagnostics(
    tmp_path: Path,
) -> None:
    pkg = tmp_path / "src" / "app"
    (pkg / "ns").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "excluded_mod.py").write_text("this is invalid syntax (\n", encoding="utf-8")
    (pkg / "ns" / "leaf.py").write_text(
        "from typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n"
        "    from app import excluded_mod\n",
        encoding="utf-8",
    )
    (pkg / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    (pkg / "climber.py").write_text(
        "from .. import escape\ndef local_fn():\n    from app import ns\n",
        encoding="utf-8",
    )

    cfg = _make_config(
        tmp_path,
        packages=(
            PackageDecl(name="app", root="src"),
            PackageDecl(name="missing_pkg", root="src"),
        ),
        exclusions=(ExclusionDecl(pattern="src/app/excluded_mod.py"),),
    )

    result = collect_python_imports(cfg)

    assert isinstance(result, CollectionResult)
    assert "app.excluded_mod" in result.module_index
    assert "app.ns" in result.module_index
    assert result.modules == sort_modules(result.modules)
    assert result.edges == sort_import_edges(result.edges)
    assert result.diagnostics == tuple(sort_diagnostics(result.diagnostics))

    diag_ids = {d.id for d in result.diagnostics}
    assert diag_ids == {SOURCE_UNREADABLE, SOURCE_SYNTAX_INVALID, IMPORT_UNRESOLVABLE}
    assert all("excluded_mod.py" not in d.message for d in result.diagnostics)

    edge_summary = [
        (e.source_module, e.target_module, e.qualified_name, e.type_checking)
        for e in result.edges
    ]
    assert ("app.climber", "app.ns", "app.ns", False) in edge_summary
    assert ("app.ns.leaf", "typing", "typing.TYPE_CHECKING", False) in edge_summary
    assert ("app.ns.leaf", "app.excluded_mod", "app.excluded_mod", True) in edge_summary


def test_collect_unreadable_source_file_emits_diagnostic_and_continues(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pkg = tmp_path / "src" / "app"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "bad.py").write_text("import os\n", encoding="utf-8")
    (pkg / "good.py").write_text("import sys\n", encoding="utf-8")

    cfg = _make_config(tmp_path, packages=(PackageDecl(name="app", root="src"),))

    def flaky_read(sf: SourceFile) -> bytes | Diagnostic:
        if sf.module_name == "app.bad":
            return Diagnostic(
                source="dogwatch",
                id=SOURCE_UNREADABLE,
                severity="error",
                message=f"{sf.path}: cannot read source file: Permission denied",
            )
        return read_source_bytes(sf)

    monkeypatch.setattr(resolver_mod, "read_source_bytes", flaky_read)

    result = collect_python_imports(cfg)

    assert result.diagnostics == (
        Diagnostic(
            source="dogwatch",
            id=SOURCE_UNREADABLE,
            severity="error",
            message="src/app/bad.py: cannot read source file: Permission denied",
        ),
    )
    assert result.edges == (
        ImportEdge("app.good", "sys", "sys", "src/app/good.py", 1, 8, False),
    )


def test_collector_subpackage_imports_and_dag() -> None:
    py_files = sorted(COLLECTOR_DIR.glob("*.py"))
    assert {p.stem for p in py_files} == {
        "__init__",
        "discovery",
        "model",
        "parser",
        "resolver",
    }

    expected_internal_dag: dict[str, set[str]] = {
        "model": set(),
        "parser": set(),
        "discovery": {"model"},
        "resolver": {"discovery", "model", "parser"},
        "__init__": {"model", "resolver"},
    }
    observed_internal_dag: dict[str, set[str]] = {}

    for path in py_files:
        tree = ast.parse(path.read_bytes(), filename=str(path))
        top_levels: set[str] = set()
        internal_deps: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top_levels.add(alias.name.partition(".")[0])
                    if alias.name.startswith("dogwatch.collector."):
                        internal_deps.add(alias.name.split(".")[2])
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    pytest.fail(f"Relative import not expected in {path.name}")
                if node.module is None:
                    continue
                top_levels.add(node.module.partition(".")[0])
                if node.module == "dogwatch.collector":
                    for alias in node.names:
                        internal_deps.add(alias.name)
                elif node.module.startswith("dogwatch.collector."):
                    internal_deps.add(node.module.split(".")[2])

        assert top_levels <= sys.stdlib_module_names | {"dogwatch"}, (
            f"{path.name} imports disallowed top-level modules: "
            f"{top_levels - (sys.stdlib_module_names | {'dogwatch'})}"
        )
        observed_internal_dag[path.stem] = internal_deps
        assert internal_deps <= expected_internal_dag[path.stem], (
            f"{path.name} violates internal DAG: {internal_deps}"
        )

    topo = list(graphlib.TopologicalSorter(observed_internal_dag).static_order())
    assert set(topo) == set(observed_internal_dag)
