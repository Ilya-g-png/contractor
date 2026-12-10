import ast
import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import dogwatch.collector as collector_pkg
from dogwatch.collector import (
    CollectionResult,
    DiscoveredModule,
    ImportEdge,
    LocalModuleIndex,
)
from dogwatch.collector.model import (
    CollectionResult as ModelCollectionResult,
)
from dogwatch.collector.model import (
    DiscoveredModule as ModelDiscoveredModule,
)
from dogwatch.collector.model import (
    ImportEdge as ModelImportEdge,
)
from dogwatch.collector.model import (
    LocalModuleIndex as ModelLocalModuleIndex,
)
from dogwatch.collector.model import (
    sort_import_edges,
    sort_modules,
)
from dogwatch.diagnostics import SOURCE_SYNTAX_INVALID, Diagnostic

MODEL_PATH = (
    Path(__file__).resolve().parents[2] / "src" / "dogwatch" / "collector" / "model.py"
)


def _edge(
    *,
    source_module: str = "app.ui",
    target_module: str = "app.domain",
    qualified_name: str = "app.domain",
    path: str = "src/app/ui.py",
    line: int = 1,
    column: int = 1,
    type_checking: bool = False,
) -> ImportEdge:
    return ImportEdge(
        source_module=source_module,
        target_module=target_module,
        qualified_name=qualified_name,
        path=path,
        line=line,
        column=column,
        type_checking=type_checking,
    )


def test_package_reexports_all_domain_models() -> None:
    assert DiscoveredModule is ModelDiscoveredModule
    assert LocalModuleIndex is ModelLocalModuleIndex
    assert ImportEdge is ModelImportEdge
    assert CollectionResult is ModelCollectionResult
    assert set(collector_pkg.__all__) >= {
        "CollectionResult",
        "DiscoveredModule",
        "ImportEdge",
        "LocalModuleIndex",
    }


def test_models_have_expected_fields_and_are_frozen() -> None:
    assert [f.name for f in dataclasses.fields(DiscoveredModule)] == [
        "module_name",
        "path",
        "is_package",
        "is_excluded",
    ]
    assert [f.name for f in dataclasses.fields(LocalModuleIndex)] == ["modules"]
    assert [f.name for f in dataclasses.fields(ImportEdge)] == [
        "source_module",
        "target_module",
        "qualified_name",
        "path",
        "line",
        "column",
        "type_checking",
    ]
    assert [f.name for f in dataclasses.fields(CollectionResult)] == [
        "module_index",
        "modules",
        "edges",
        "diagnostics",
    ]

    mod = DiscoveredModule("app.ui", "src/app/ui.py", False, False)
    idx = LocalModuleIndex(frozenset({"app", "app.ui"}))
    edge = _edge()
    diag = Diagnostic(
        "dogwatch", SOURCE_SYNTAX_INVALID, "error", "src/app/ui.py:1: bad"
    )
    result = CollectionResult(
        module_index=idx,
        modules=(mod,),
        edges=(edge,),
        diagnostics=(diag,),
    )

    with pytest.raises(dataclasses.FrozenInstanceError):
        mod.module_name = "other"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        idx.modules = frozenset()  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        edge.line = 99  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.edges = ()  # type: ignore[misc]


def test_local_module_index_membership_len_bool_and_sorted_iteration() -> None:
    empty = LocalModuleIndex(frozenset())
    assert len(empty) == 0
    assert not bool(empty)
    assert list(empty) == []
    assert "app" not in empty

    names = [
        "zeta.sub",
        "alpha",
        "alpha.beta",
        "alpha.a",
        "beta",
        "alpha.beta.gamma",
    ]
    index = LocalModuleIndex(frozenset(names))

    assert len(index) == len(names)
    assert bool(index)
    for name in names:
        assert name in index
    assert "missing" not in index
    assert "alpha.bet" not in index
    assert list(index) == sorted(names)


@pytest.mark.parametrize(
    "value",
    [None, 0, 123, b"app", ["app"], {"app": True}, {"app"}, object()],
)
def test_local_module_index_contains_non_str_returns_false_without_raising(
    value: object,
) -> None:
    index = LocalModuleIndex(frozenset({"app", "app.core"}))
    assert (value in index) is False


def test_local_module_index_iteration_independent_of_pythonhashseed() -> None:
    names = [
        "pkg.z",
        "pkg.a",
        "pkg.m",
        "pkg",
        "pkg.a.b",
        "pkg.a.a",
        "other",
    ]
    expected = sorted(names)
    script = (
        "import json; "
        "from dogwatch.collector import LocalModuleIndex; "
        f"idx = LocalModuleIndex(frozenset({names!r})); "
        "print(json.dumps(list(idx)))"
    )
    outputs: list[list[str]] = []
    for seed in ("0", "1", "42", "99999"):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        proc = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        outputs.append(json.loads(proc.stdout))

    assert all(out == expected for out in outputs)


def test_sort_modules_orders_deterministically_by_module_name() -> None:
    m_z = DiscoveredModule("pkg.z", "src/pkg/z.py", False, False)
    m_ns = DiscoveredModule("pkg.ns", None, True, False)
    m_root = DiscoveredModule("pkg", "src/pkg/__init__.py", True, False)
    m_excl = DiscoveredModule("pkg.excluded", "src/pkg/excluded.py", False, True)

    ordered = sort_modules([m_z, m_ns, m_root, m_excl])
    assert isinstance(ordered, tuple)
    assert ordered == (m_root, m_excl, m_ns, m_z)
    assert sort_modules(reversed(ordered)) == ordered


def test_sort_import_edges_orders_by_full_canonical_key_and_preserves_duplicates() -> (
    None
):
    e_path_a = _edge(path="src/a.py", line=10, column=1)
    e_line_1 = _edge(path="src/b.py", line=1, column=20)
    e_col_1 = _edge(path="src/b.py", line=2, column=1)
    e_src_a = _edge(
        path="src/b.py", line=2, column=5, source_module="a", target_module="z"
    )
    e_tgt_a = _edge(
        path="src/b.py", line=2, column=5, source_module="b", target_module="a"
    )
    e_qual_a = _edge(
        path="src/b.py",
        line=2,
        column=5,
        source_module="b",
        target_module="b",
        qualified_name="b.a",
    )
    e_tc_false = _edge(
        path="src/b.py",
        line=2,
        column=5,
        source_module="b",
        target_module="b",
        qualified_name="b.b",
        type_checking=False,
    )
    e_tc_true = _edge(
        path="src/b.py",
        line=2,
        column=5,
        source_module="b",
        target_module="b",
        qualified_name="b.b",
        type_checking=True,
    )
    dup = _edge(
        path="src/b.py",
        line=2,
        column=5,
        source_module="b",
        target_module="b",
        qualified_name="b.b",
        type_checking=True,
    )

    expected = (
        e_path_a,
        e_line_1,
        e_col_1,
        e_src_a,
        e_tgt_a,
        e_qual_a,
        e_tc_false,
        e_tc_true,
        dup,
    )
    shuffled = [
        dup,
        e_tc_false,
        e_src_a,
        e_path_a,
        e_tc_true,
        e_qual_a,
        e_col_1,
        e_tgt_a,
        e_line_1,
    ]
    ordered = sort_import_edges(shuffled)
    assert isinstance(ordered, tuple)
    assert ordered == expected


def test_model_imports_only_stdlib_and_diagnostics() -> None:
    tree = ast.parse(MODEL_PATH.read_bytes(), filename=str(MODEL_PATH))
    dogwatch_imports: set[str] = set()
    top_levels: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.partition(".")[0]
                top_levels.add(top)
                if top == "dogwatch":
                    dogwatch_imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            top = node.module.partition(".")[0]
            top_levels.add(top)
            if top == "dogwatch":
                dogwatch_imports.add(node.module)

    assert top_levels <= sys.stdlib_module_names | {"dogwatch"}
    assert dogwatch_imports == {"dogwatch.diagnostics"}
