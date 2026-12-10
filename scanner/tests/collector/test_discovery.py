import errno
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from dogwatch.collector.discovery import (
    MAX_SOURCE_BYTES,
    SourceFile,
    discover_packages,
    read_source_bytes,
)
from dogwatch.collector.model import DiscoveredModule
from dogwatch.config import DogwatchConfig, PackageDecl
from dogwatch.diagnostics import SOURCE_UNREADABLE, Diagnostic
from dogwatch.exclude import ExclusionDecl


def _cfg(
    tmp_path: Path,
    packages: tuple[PackageDecl, ...],
    exclusions: tuple[ExclusionDecl, ...] = (),
) -> DogwatchConfig:
    return DogwatchConfig(
        path_arg=str(tmp_path / "dogwatch.toml"),
        raw=b"",
        packages=packages,
        exclusions=exclusions,
        rules=(),
        contracts=(),
    )


def _write(path: Path, content: bytes = b"") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _assert_no_host_leak(message: str, tmp_path: Path, fs_path: str = "") -> None:
    for forbidden in (
        str(tmp_path),
        os.path.realpath(tmp_path),
        os.getcwd(),
        os.path.realpath(os.getcwd()),
        os.path.expanduser("~"),
    ):
        if forbidden:
            assert forbidden not in message
    if fs_path:
        assert fs_path not in message


def test_discover_packages_indexes_regular_namespace_leaf_and_migration_stems(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "src" / "pkg" / "__init__.py", b"")
    _write(tmp_path / "src" / "pkg" / "leaf.py", b"x = 1\n")
    _write(tmp_path / "src" / "pkg" / "ns" / "deep" / "mod.py", b"y = 2\n")
    _write(
        tmp_path / "src" / "pkg" / "migrations" / "0001_initial.py",
        b"z = 3\n",
    )
    _write(tmp_path / "nsroot" / "sub.py", b"a = 4\n")

    cfg = _cfg(
        tmp_path,
        packages=(
            PackageDecl(name="pkg", root="src"),
            PackageDecl(name="nsroot", root="."),
        ),
    )

    index, modules, source_files, diagnostics = discover_packages(cfg)

    assert diagnostics == ()
    assert modules == (
        DiscoveredModule("nsroot", None, True, False),
        DiscoveredModule("nsroot.sub", "nsroot/sub.py", False, False),
        DiscoveredModule("pkg", "src/pkg/__init__.py", True, False),
        DiscoveredModule("pkg.leaf", "src/pkg/leaf.py", False, False),
        DiscoveredModule("pkg.migrations", None, True, False),
        DiscoveredModule(
            "pkg.migrations.0001_initial",
            "src/pkg/migrations/0001_initial.py",
            False,
            False,
        ),
        DiscoveredModule("pkg.ns", None, True, False),
        DiscoveredModule("pkg.ns.deep", None, True, False),
        DiscoveredModule("pkg.ns.deep.mod", "src/pkg/ns/deep/mod.py", False, False),
    )
    assert list(index) == [m.module_name for m in modules]
    assert source_files == (
        SourceFile(
            module_name="nsroot.sub",
            path="nsroot/sub.py",
            fs_path=os.path.join(str(tmp_path), ".", "nsroot", "sub.py"),
            is_package=False,
            top_package="nsroot",
        ),
        SourceFile(
            module_name="pkg",
            path="src/pkg/__init__.py",
            fs_path=str(tmp_path / "src" / "pkg" / "__init__.py"),
            is_package=True,
            top_package="pkg",
        ),
        SourceFile(
            module_name="pkg.leaf",
            path="src/pkg/leaf.py",
            fs_path=str(tmp_path / "src" / "pkg" / "leaf.py"),
            is_package=False,
            top_package="pkg",
        ),
        SourceFile(
            module_name="pkg.migrations.0001_initial",
            path="src/pkg/migrations/0001_initial.py",
            fs_path=str(tmp_path / "src" / "pkg" / "migrations" / "0001_initial.py"),
            is_package=False,
            top_package="pkg",
        ),
        SourceFile(
            module_name="pkg.ns.deep.mod",
            path="src/pkg/ns/deep/mod.py",
            fs_path=str(tmp_path / "src" / "pkg" / "ns" / "deep" / "mod.py"),
            is_package=False,
            top_package="pkg",
        ),
    )


def test_discover_packages_skips_symlinks_hidden_caches_venvs_and_non_py(
    tmp_path: Path,
) -> None:
    pkg_dir = tmp_path / "src" / "pkg"
    _write(pkg_dir / "__init__.py")
    _write(pkg_dir / "valid.py")

    # Symlinked file and directory
    outside = _write(tmp_path / "outside.py", b"x = 1\n")
    outside_dir = tmp_path / "outside_dir"
    _write(outside_dir / "secret.py", b"x = 1\n")
    os.symlink(outside, pkg_dir / "linked_mod.py")
    os.symlink(outside_dir, pkg_dir / "linked_sub")

    # Symlinked package root
    real_other = tmp_path / "real_other"
    _write(real_other / "__init__.py")
    os.symlink(real_other, tmp_path / "src" / "sympkg")

    # Hidden file and directory
    _write(pkg_dir / ".hidden.py")
    _write(pkg_dir / ".hidden_dir" / "inside.py")

    # Built-in skipped directory names
    _write(pkg_dir / "__pycache__" / "cached.py")
    _write(pkg_dir / "site-packages" / "third.py")

    # Virtualenv directory containing pyvenv.cfg
    _write(pkg_dir / "venv" / "pyvenv.cfg", b"home = /usr/bin\n")
    _write(pkg_dir / "venv" / "lib.py")

    # Non-identifier subdirectories (hyphen, egg/dist-info, keyword, digit)
    _write(pkg_dir / "bad-name" / "a.py")
    _write(pkg_dir / "foo.egg-info" / "a.py")
    _write(pkg_dir / "foo.dist-info" / "a.py")
    _write(pkg_dir / "class" / "a.py")
    _write(pkg_dir / "123sub" / "a.py")

    # Non-.py files and multi-dot stems
    _write(pkg_dir / "stub.pyi")
    _write(pkg_dir / "byte.pyc")
    _write(pkg_dir / "opt.pyo")
    _write(pkg_dir / "notes.txt")
    _write(pkg_dir / "multi.dot.py")

    cfg = _cfg(
        tmp_path,
        packages=(
            PackageDecl(name="pkg", root="src"),
            PackageDecl(name="sympkg", root="src"),
        ),
    )

    index, modules, source_files, diagnostics = discover_packages(cfg)

    assert diagnostics == ()
    assert list(index) == ["pkg", "pkg.valid"]
    assert [m.module_name for m in modules] == ["pkg", "pkg.valid"]
    assert [sf.path for sf in source_files] == [
        "src/pkg/__init__.py",
        "src/pkg/valid.py",
    ]


def test_discover_packages_uses_full_str_scandir_paths_and_never_listdir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write(tmp_path / "src" / "pkg" / "__init__.py")
    _write(tmp_path / "src" / "pkg" / "b" / "m.py")
    _write(tmp_path / "src" / "pkg" / "a" / "m.py")

    scandir_args: list[object] = []
    real_scandir = os.scandir

    def recording_scandir(path: Any = ".") -> Any:
        scandir_args.append(path)
        return real_scandir(path)

    def forbidden_listdir(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("os.listdir must not be called")

    monkeypatch.setattr(os, "scandir", recording_scandir)
    monkeypatch.setattr(os, "listdir", forbidden_listdir)

    cfg = _cfg(tmp_path, packages=(PackageDecl(name="pkg", root="src"),))
    discover_packages(cfg)

    assert scandir_args == [
        str(tmp_path / "src" / "pkg"),
        str(tmp_path / "src" / "pkg" / "a"),
        str(tmp_path / "src" / "pkg" / "b"),
    ]
    assert all(isinstance(arg, str) and os.path.isabs(arg) for arg in scandir_args)


def test_excluded_paths_stay_indexed_with_is_excluded_true_and_omitted_from_sources(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "src" / "pkg" / "__init__.py")
    _write(tmp_path / "src" / "pkg" / "keep.py")
    _write(tmp_path / "src" / "pkg" / "legacy" / "__init__.py")
    _write(tmp_path / "src" / "pkg" / "legacy" / "broken.py", b"def (:\n")
    _write(tmp_path / "src" / "pkg" / "ns_legacy" / "ignored.py")

    cfg = _cfg(
        tmp_path,
        packages=(PackageDecl(name="pkg", root="src"),),
        exclusions=(
            ExclusionDecl("src/pkg/legacy/**"),
            ExclusionDecl("src/pkg/ns_legacy/*.py"),
        ),
    )

    index, modules, source_files, diagnostics = discover_packages(cfg)

    assert diagnostics == ()
    assert "pkg.legacy" in index
    assert "pkg.legacy.broken" in index
    assert "pkg.ns_legacy" in index
    assert "pkg.ns_legacy.ignored" in index

    by_name = {m.module_name: m for m in modules}
    assert by_name["pkg.legacy"] == DiscoveredModule(
        "pkg.legacy", "src/pkg/legacy/__init__.py", True, True
    )
    assert by_name["pkg.legacy.broken"] == DiscoveredModule(
        "pkg.legacy.broken", "src/pkg/legacy/broken.py", False, True
    )
    assert by_name["pkg.ns_legacy"] == DiscoveredModule(
        "pkg.ns_legacy", None, True, False
    )
    assert by_name["pkg.ns_legacy.ignored"] == DiscoveredModule(
        "pkg.ns_legacy.ignored", "src/pkg/ns_legacy/ignored.py", False, True
    )

    assert [sf.path for sf in source_files] == [
        "src/pkg/__init__.py",
        "src/pkg/keep.py",
    ]


def test_collision_precedence_regular_package_over_module_emits_both_sources(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "src" / "pkg" / "__init__.py")
    _write(tmp_path / "src" / "pkg" / "foo.py", b"import os\n")
    _write(tmp_path / "src" / "pkg" / "foo" / "__init__.py", b"import sys\n")
    _write(tmp_path / "src" / "pkg" / "foo" / "sub.py", b"import math\n")

    cfg = _cfg(tmp_path, packages=(PackageDecl(name="pkg", root="src"),))

    index, modules, source_files, diagnostics = discover_packages(cfg)

    assert diagnostics == ()
    assert "pkg.foo" in index
    assert "pkg.foo.sub" in index

    by_name = {m.module_name: m for m in modules}
    assert by_name["pkg.foo"] == DiscoveredModule(
        module_name="pkg.foo",
        path="src/pkg/foo/__init__.py",
        is_package=True,
        is_excluded=False,
    )
    foo_sources = [sf for sf in source_files if sf.module_name == "pkg.foo"]
    assert foo_sources == [
        SourceFile(
            module_name="pkg.foo",
            path="src/pkg/foo.py",
            fs_path=str(tmp_path / "src" / "pkg" / "foo.py"),
            is_package=False,
            top_package="pkg",
        ),
        SourceFile(
            module_name="pkg.foo",
            path="src/pkg/foo/__init__.py",
            fs_path=str(tmp_path / "src" / "pkg" / "foo" / "__init__.py"),
            is_package=True,
            top_package="pkg",
        ),
    ]


def test_collision_precedence_module_over_namespace_dir_still_traverses_children(
    tmp_path: Path,
) -> None:
    _write(tmp_path / "src" / "pkg" / "__init__.py")
    _write(tmp_path / "src" / "pkg" / "foo.py", b"import os\n")
    _write(tmp_path / "src" / "pkg" / "foo" / "child.py", b"import sys\n")

    cfg = _cfg(tmp_path, packages=(PackageDecl(name="pkg", root="src"),))

    index, modules, source_files, diagnostics = discover_packages(cfg)

    assert diagnostics == ()
    assert list(index) == ["pkg", "pkg.foo", "pkg.foo.child"]

    by_name = {m.module_name: m for m in modules}
    assert by_name["pkg.foo"] == DiscoveredModule(
        module_name="pkg.foo",
        path="src/pkg/foo.py",
        is_package=False,
        is_excluded=False,
    )
    assert by_name["pkg.foo.child"] == DiscoveredModule(
        module_name="pkg.foo.child",
        path="src/pkg/foo/child.py",
        is_package=False,
        is_excluded=False,
    )
    assert [sf.path for sf in source_files] == [
        "src/pkg/__init__.py",
        "src/pkg/foo.py",
        "src/pkg/foo/child.py",
    ]


def test_discover_packages_emits_diagnostics_for_unreadable_roots_and_subdirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write(tmp_path / "src" / "notadir", b"plain file")
    _write(tmp_path / "src" / "pkg" / "__init__.py")
    _write(tmp_path / "src" / "pkg" / "good.py")
    bad_sub = tmp_path / "src" / "pkg" / "locked"
    _write(bad_sub / "inside.py")

    real_scandir = os.scandir

    def failing_scandir(path: Any = ".") -> Any:
        if os.fspath(path) == str(bad_sub):
            raise PermissionError(errno.EACCES, "Permission denied", str(bad_sub))
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", failing_scandir)

    cfg = _cfg(
        tmp_path,
        packages=(
            PackageDecl(name="missing", root="src"),
            PackageDecl(name="notadir", root="src"),
            PackageDecl(name="pkg", root="src"),
        ),
    )

    index, _modules, source_files, diagnostics = discover_packages(cfg)

    assert list(index) == ["pkg", "pkg.good"]
    assert [sf.path for sf in source_files] == [
        "src/pkg/__init__.py",
        "src/pkg/good.py",
    ]
    assert len(diagnostics) == 3
    assert all(
        d.source == "dogwatch" and d.id == SOURCE_UNREADABLE and d.severity == "error"
        for d in diagnostics
    )
    assert diagnostics[0].message.startswith("src/missing: cannot read directory: ")
    assert diagnostics[1].message == "src/notadir: package path is not a directory"
    assert (
        diagnostics[2].message
        == "src/pkg/locked: cannot read directory: Permission denied"
    )
    for diag in diagnostics:
        _assert_no_host_leak(diag.message, tmp_path, str(bad_sub))


def test_read_source_bytes_reads_regular_file_with_expected_flags_and_closes_fd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"x = 1\n" * 20_000  # > 64 KiB to exercise chunked reads
    file_path = _write(tmp_path / "src" / "pkg" / "mod.py", payload)
    sf = SourceFile(
        module_name="pkg.mod",
        path="src/pkg/mod.py",
        fs_path=str(file_path),
        is_package=False,
        top_package="pkg",
    )

    open_calls: list[tuple[str, int]] = []
    closed_fds: list[int] = []
    real_open = os.open
    real_close = os.close

    def recording_open(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        open_calls.append((os.fspath(path), flags))
        return real_open(path, flags, *args, **kwargs)

    def recording_close(fd: int) -> None:
        closed_fds.append(fd)
        real_close(fd)

    monkeypatch.setattr(os, "open", recording_open)
    monkeypatch.setattr(os, "close", recording_close)

    result = read_source_bytes(sf)

    assert result == payload
    expected_flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
    assert open_calls == [(str(file_path), expected_flags)]
    assert len(closed_fds) == 1


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="mkfifo unavailable")
def test_read_source_bytes_rejects_fifo_without_blocking_and_closes_fd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fifo_path = tmp_path / "src" / "pkg" / "pipe.py"
    fifo_path.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(fifo_path)

    cfg = _cfg(tmp_path, packages=(PackageDecl(name="pkg", root="src"),))
    _index, _modules, source_files, diagnostics = discover_packages(cfg)
    assert diagnostics == ()
    assert len(source_files) == 1
    assert source_files[0].path == "src/pkg/pipe.py"

    closed_fds: list[int] = []
    real_close = os.close

    def recording_close(fd: int) -> None:
        closed_fds.append(fd)
        real_close(fd)

    monkeypatch.setattr(os, "close", recording_close)

    result = read_source_bytes(source_files[0])

    assert result == Diagnostic(
        source="dogwatch",
        id=SOURCE_UNREADABLE,
        severity="error",
        message="src/pkg/pipe.py: source path is not a regular file",
    )
    assert len(closed_fds) == 1
    _assert_no_host_leak(result.message, tmp_path, str(fifo_path))


def test_read_source_bytes_enforces_max_source_bytes_via_fstat_and_streaming(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oversize_path = tmp_path / "src" / "pkg" / "huge.py"
    oversize_path.parent.mkdir(parents=True, exist_ok=True)
    with open(oversize_path, "wb") as f:
        f.truncate(MAX_SOURCE_BYTES + 1)

    sf = SourceFile(
        module_name="pkg.huge",
        path="src/pkg/huge.py",
        fs_path=str(oversize_path),
        is_package=False,
        top_package="pkg",
    )

    closed_fds: list[int] = []
    real_close = os.close

    def recording_close(fd: int) -> None:
        closed_fds.append(fd)
        real_close(fd)

    monkeypatch.setattr(os, "close", recording_close)

    result = read_source_bytes(sf)
    assert result == Diagnostic(
        source="dogwatch",
        id=SOURCE_UNREADABLE,
        severity="error",
        message="src/pkg/huge.py: source file exceeds the 10 MiB raw-byte limit",
    )
    assert len(closed_fds) == 1
    _assert_no_host_leak(result.message, tmp_path, str(oversize_path))

    # Streaming cap also enforces limit even if fstat reports 0 bytes
    fake_stat = os.stat_result((stat.S_IFREG | 0o644, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    monkeypatch.setattr(os, "fstat", lambda _fd: fake_stat)

    stream_result = read_source_bytes(sf)
    assert stream_result == Diagnostic(
        source="dogwatch",
        id=SOURCE_UNREADABLE,
        severity="error",
        message="src/pkg/huge.py: source file exceeds the 10 MiB raw-byte limit",
    )
    assert len(closed_fds) == 2


def test_read_source_bytes_allows_exact_max_source_bytes_boundary(
    tmp_path: Path,
) -> None:
    exact_path = tmp_path / "src" / "pkg" / "exact.py"
    exact_path.parent.mkdir(parents=True, exist_ok=True)
    with open(exact_path, "wb") as f:
        f.truncate(MAX_SOURCE_BYTES)

    sf = SourceFile(
        module_name="pkg.exact",
        path="src/pkg/exact.py",
        fs_path=str(exact_path),
        is_package=False,
        top_package="pkg",
    )

    result = read_source_bytes(sf)
    assert isinstance(result, bytes)
    assert len(result) == MAX_SOURCE_BYTES


def test_read_source_bytes_handles_symlink_missing_and_read_errors_without_host_leak(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = _write(tmp_path / "target.py", b"x = 1\n")
    link = tmp_path / "src" / "pkg" / "link.py"
    link.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(target, link)

    link_sf = SourceFile(
        module_name="pkg.link",
        path="src/pkg/link.py",
        fs_path=str(link),
        is_package=False,
        top_package="pkg",
    )
    link_result = read_source_bytes(link_sf)
    assert isinstance(link_result, Diagnostic)
    assert link_result.source == "dogwatch"
    assert link_result.id == SOURCE_UNREADABLE
    assert link_result.severity == "error"
    assert link_result.message.startswith("src/pkg/link.py: cannot read source file: ")
    _assert_no_host_leak(link_result.message, tmp_path, str(link))

    missing_path = tmp_path / "src" / "pkg" / "missing.py"
    missing_sf = SourceFile(
        module_name="pkg.missing",
        path="src/pkg/missing.py",
        fs_path=str(missing_path),
        is_package=False,
        top_package="pkg",
    )
    missing_result = read_source_bytes(missing_sf)
    assert isinstance(missing_result, Diagnostic)
    assert missing_result.id == SOURCE_UNREADABLE
    assert missing_result.message.startswith(
        "src/pkg/missing.py: cannot read source file: "
    )
    _assert_no_host_leak(missing_result.message, tmp_path, str(missing_path))

    # Error during os.read still closes fd and does not leak host path
    ok_path = _write(tmp_path / "src" / "pkg" / "ioerr.py", b"x = 1\n")
    ok_sf = SourceFile(
        module_name="pkg.ioerr",
        path="src/pkg/ioerr.py",
        fs_path=str(ok_path),
        is_package=False,
        top_package="pkg",
    )
    closed_fds: list[int] = []
    real_close = os.close

    def recording_close(fd: int) -> None:
        closed_fds.append(fd)
        real_close(fd)

    def failing_read(_fd: int, _n: int) -> bytes:
        raise OSError(errno.EIO, "Input/output error", str(ok_path))

    monkeypatch.setattr(os, "close", recording_close)
    monkeypatch.setattr(os, "read", failing_read)

    io_result = read_source_bytes(ok_sf)
    assert io_result == Diagnostic(
        source="dogwatch",
        id=SOURCE_UNREADABLE,
        severity="error",
        message="src/pkg/ioerr.py: cannot read source file: Input/output error",
    )
    assert len(closed_fds) == 1
    _assert_no_host_leak(io_result.message, tmp_path, str(ok_path))
