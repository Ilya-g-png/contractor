import difflib
import getpass
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from dogwatch.collector import CollectionResult, collect_python_imports
from dogwatch.config import load_policy
from tests.golden.harness import VARIANTS, variant_env

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
GOLDEN_NAME = "expected-collection.json"
PINNED_FIXTURES = (
    "absolute-and-aliases",
    "diagnostics-unresolvable-and-syntax",
    "disambiguation-and-exclusions",
    "relative-and-namespaces",
    "scopes-type-checking-and-dynamic",
)
EDGE_KEYS = (
    "source_module",
    "target_module",
    "qualified_name",
    "path",
    "line",
    "column",
    "type_checking",
)

_SUBPROCESS_SCRIPT = """
import json
import sys
from pathlib import Path
from dogwatch.collector import collect_python_imports
from dogwatch.config import load_policy

cfg = load_policy(sys.argv[1])
result = collect_python_imports(cfg)
payload = {
    "module_index": list(result.module_index),
    "modules": [
        {
            "module_name": m.module_name,
            "path": m.path,
            "is_package": m.is_package,
            "is_excluded": m.is_excluded,
        }
        for m in result.modules
    ],
    "edges": [
        {
            "source_module": e.source_module,
            "target_module": e.target_module,
            "qualified_name": e.qualified_name,
            "path": e.path,
            "line": e.line,
            "column": e.column,
            "type_checking": e.type_checking,
        }
        for e in result.edges
    ],
    "diagnostics": [
        {
            "source": d.source,
            "id": d.id,
            "severity": d.severity,
            "message": d.message,
        }
        for d in result.diagnostics
    ],
}
Path(sys.argv[2]).write_text(
    json.dumps(payload, indent=2, ensure_ascii=False) + "\\n",
    encoding="utf-8",
)
""".strip()


class _SubprocessRun(NamedTuple):
    returncode: int
    stderr: bytes
    output: bytes
    cwd: str
    home: str


def _discover_configs() -> list[Path]:
    return sorted(FIXTURES_DIR.glob("*/dogwatch.toml"))


CONFIGS = _discover_configs()


def _fixture_id(config: Path) -> str:
    return config.parent.name


def _serialize_result(result: CollectionResult) -> bytes:
    payload = {
        "module_index": list(result.module_index),
        "modules": [
            {
                "module_name": m.module_name,
                "path": m.path,
                "is_package": m.is_package,
                "is_excluded": m.is_excluded,
            }
            for m in result.modules
        ],
        "edges": [
            {
                "source_module": e.source_module,
                "target_module": e.target_module,
                "qualified_name": e.qualified_name,
                "path": e.path,
                "line": e.line,
                "column": e.column,
                "type_checking": e.type_checking,
            }
            for e in result.edges
        ],
        "diagnostics": [
            {
                "source": d.source,
                "id": d.id,
                "severity": d.severity,
                "message": d.message,
            }
            for d in result.diagnostics
        ],
    }
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _snapshot(directory: Path) -> dict[str, tuple[bytes, int]]:
    return {
        path.relative_to(directory).as_posix(): (
            path.read_bytes(),
            path.stat().st_mtime_ns,
        )
        for path in sorted(directory.rglob("*"))
        if path.is_file()
    }


def _unified_diff(expected: bytes, actual: bytes) -> str:
    return "".join(
        difflib.unified_diff(
            expected.decode("utf-8", "replace").splitlines(keepends=True),
            actual.decode("utf-8", "replace").splitlines(keepends=True),
            GOLDEN_NAME,
            "actual",
        )
    )


def _assert_no_host_path_leaks(
    output: bytes,
    fixture_dir: Path,
    extra_locations: tuple[str, ...] = (),
) -> None:
    candidates = {
        os.getcwd(),
        os.path.realpath(os.getcwd()),
        os.path.expanduser("~"),
        str(fixture_dir.resolve()),
        os.path.realpath(fixture_dir),
        socket.gethostname(),
        getpass.getuser(),
    }
    for loc in extra_locations:
        candidates.add(loc)
        candidates.add(os.path.realpath(loc))
    for leak in candidates:
        assert leak.encode("utf-8") not in output


def _run_collector_subprocess(config: Path, variant_index: int) -> _SubprocessRun:
    with tempfile.TemporaryDirectory(prefix="dogwatch-collector-golden-") as tmp:
        cwd = os.path.join(tmp, "cwd")
        home = os.path.join(tmp, "home")
        os.mkdir(cwd)
        os.mkdir(home)
        out = os.path.join(tmp, "out.json")
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                _SUBPROCESS_SCRIPT,
                str(config.resolve()),
                out,
            ],
            cwd=cwd,
            env=variant_env(variant_index, home),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
        output = Path(out).read_bytes() if os.path.exists(out) else b""
        return _SubprocessRun(proc.returncode, proc.stderr, output, cwd, home)


def test_fixture_matrix_discovers_all_pinned_cases() -> None:
    assert (FIXTURES_DIR / "README.md").is_file()
    assert tuple(_fixture_id(cfg) for cfg in CONFIGS) == PINNED_FIXTURES
    assert sorted(p.name for p in FIXTURES_DIR.iterdir() if p.is_dir()) == list(
        PINNED_FIXTURES
    )


@pytest.mark.parametrize("config", CONFIGS, ids=_fixture_id)
def test_fixture_matrix_in_process_matches_golden(config: Path) -> None:
    fixture_dir = config.parent
    golden = config.with_name(GOLDEN_NAME)
    before = _snapshot(fixture_dir)
    expected = golden.read_bytes()

    cfg = load_policy(str(config.resolve()))
    actual = _serialize_result(collect_python_imports(cfg))

    if actual != expected:
        pytest.fail(_unified_diff(expected, actual), pytrace=False)

    document: dict[str, Any] = json.loads(actual)
    for edge in document["edges"]:
        assert tuple(edge.keys()) == EDGE_KEYS
        assert isinstance(edge["source_module"], str)
        assert isinstance(edge["target_module"], str)
        assert isinstance(edge["qualified_name"], str)
        assert isinstance(edge["path"], str)
        assert isinstance(edge["line"], int)
        assert isinstance(edge["column"], int)
        assert isinstance(edge["type_checking"], bool)

    _assert_no_host_path_leaks(actual, fixture_dir)
    assert _snapshot(fixture_dir) == before


def test_fixture_matrix_covers_key_v1_guarantees() -> None:
    disambig: dict[str, Any] = json.loads(
        (FIXTURES_DIR / "disambiguation-and-exclusions" / GOLDEN_NAME).read_bytes()
    )
    assert disambig["diagnostics"] == []
    assert "shop.legacy.broken" in disambig["module_index"]
    assert any(
        e["target_module"] == "shop.legacy.broken"
        and e["qualified_name"] == "shop.legacy.broken"
        for e in disambig["edges"]
    )
    assert any(
        e["target_module"] == "shop.legacy"
        and e["qualified_name"] == "shop.legacy.NOT_A_MODULE"
        for e in disambig["edges"]
    )

    scopes_tc: dict[str, Any] = json.loads(
        (FIXTURES_DIR / "scopes-type-checking-and-dynamic" / GOLDEN_NAME).read_bytes()
    )
    dynamic_edges = [
        e for e in scopes_tc["edges"] if e["source_module"] == "app.dynamic_cases"
    ]
    assert [e["target_module"] for e in dynamic_edges] == ["importlib"]
    assert any(e["type_checking"] is True for e in scopes_tc["edges"])
    assert any(e["type_checking"] is False for e in scopes_tc["edges"])

    diag: dict[str, Any] = json.loads(
        (
            FIXTURES_DIR / "diagnostics-unresolvable-and-syntax" / GOLDEN_NAME
        ).read_bytes()
    )
    diag_ids = {d["id"] for d in diag["diagnostics"]}
    assert diag_ids == {"import-unresolvable", "source-syntax-invalid"}
    assert len(diag["edges"]) == 3


@pytest.mark.golden
@pytest.mark.parametrize("k", range(len(VARIANTS)), ids=lambda k: f"variant{k}")
@pytest.mark.parametrize("config", CONFIGS, ids=_fixture_id)
def test_fixture_matrix_subprocess_variants_match_golden(
    config: Path,
    k: int,
) -> None:
    fixture_dir = config.parent
    golden = config.with_name(GOLDEN_NAME)
    before = _snapshot(fixture_dir)
    expected = golden.read_bytes()

    result = _run_collector_subprocess(config, k)

    if result.returncode != 0:
        pytest.fail(
            f"collector subprocess exited {result.returncode}; stderr:\n"
            + result.stderr.decode("utf-8", "replace"),
            pytrace=False,
        )
    assert result.stderr == b""
    if result.output != expected:
        pytest.fail(_unified_diff(expected, result.output), pytrace=False)

    _assert_no_host_path_leaks(
        result.output,
        fixture_dir,
        extra_locations=(result.cwd, result.home),
    )
    assert _snapshot(fixture_dir) == before


@pytest.mark.golden
@pytest.mark.parametrize("config", CONFIGS, ids=_fixture_id)
def test_fixture_matrix_repeated_subprocess_runs_are_identical(config: Path) -> None:
    first = _run_collector_subprocess(config, 0)
    second = _run_collector_subprocess(config, 0)

    assert first.returncode == second.returncode == 0
    assert first.stderr == second.stderr == b""
    assert first.output == second.output
