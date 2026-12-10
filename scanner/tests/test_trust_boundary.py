import builtins
import io
import os
import shutil
import socket
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from dogwatch.cli import main
from tests.golden.harness import discover_configs, expected_outcome, golden_path

CONFIGS = {config.parent.name: config for config in discover_configs()}
FIXTURES = ["minimal", "full-surface"]
OPENERS = [(builtins, "open"), (io, "open"), (io, "open_code"), (os, "open")]


class OpenCall(NamedTuple):
    raw_path: str
    real_path: str
    read_only: bool


class DirCall(NamedTuple):
    raw_path: str
    real_path: str


def _packages(config: Path) -> dict[str, str]:
    document = tomllib.loads(config.read_text("utf-8"))
    return {
        entry["name"]: os.path.realpath(config.parent / entry["root"] / entry["name"])
        for entry in document["python"]["packages"]
    }


def _under(path: str, directory: str) -> bool:
    return path == directory or path.startswith(directory + os.sep)


def _under_any(path: str, directories: dict[str, str]) -> bool:
    return any(_under(path, directory) for directory in directories.values())


def _imported_package_modules(
    packages: dict[str, str], extra_roots: tuple[str, ...] = ()
) -> list[str]:
    roots = {**packages, **{f"__root_{i}": r for i, r in enumerate(extra_roots)}}
    return sorted(
        name
        for name, module in list(sys.modules.items())
        if name.partition(".")[0] in packages
        or (
            isinstance(getattr(module, "__file__", None), str)
            and _under_any(os.path.realpath(module.__file__ or ""), roots)
        )
    )


def _is_read_only_open(
    module: Any, attr: str, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> bool:
    if module is io and attr == "open_code":
        return True
    if module is os and attr == "open":
        flags = args[1] if len(args) > 1 else kwargs.get("flags", 0)
        if not isinstance(flags, int):
            return False
        write_mask = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        return (flags & os.O_ACCMODE) == os.O_RDONLY and (flags & write_mask) == 0
    mode = args[1] if len(args) > 1 else kwargs.get("mode", "r")
    return isinstance(mode, str) and not any(ch in mode for ch in "wax+")


def _record_opens(monkeypatch: pytest.MonkeyPatch) -> list[OpenCall]:
    calls: list[OpenCall] = []

    def recording(module: Any, attr: str, fn: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            target = args[0] if args else kwargs.get("path", kwargs.get("file", "."))
            if isinstance(target, (str, bytes, os.PathLike)):
                decoded = os.fsdecode(target)
                calls.append(
                    OpenCall(
                        raw_path=os.path.abspath(decoded),
                        real_path=os.path.realpath(decoded),
                        read_only=_is_read_only_open(module, attr, args, kwargs),
                    )
                )
            return fn(*args, **kwargs)

        return wrapper

    for module, attr in OPENERS:
        monkeypatch.setattr(
            module, attr, recording(module, attr, getattr(module, attr))
        )
    return calls


def _record_dir_calls(monkeypatch: pytest.MonkeyPatch, attr: str) -> list[DirCall]:
    calls: list[DirCall] = []
    real_fn: Callable[..., Any] = getattr(os, attr)

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        target = args[0] if args else kwargs.get("path", ".")
        if isinstance(target, (str, bytes, os.PathLike)):
            decoded = os.fsdecode(target)
            calls.append(
                DirCall(
                    raw_path=os.path.abspath(decoded),
                    real_path=os.path.realpath(decoded),
                )
            )
        return real_fn(*args, **kwargs)

    monkeypatch.setattr(os, attr, wrapper)
    return calls


def _disable_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    attempts: list[object] = []

    def refuse(self: socket.socket, address: object) -> None:
        attempts.append(address)
        raise OSError("network access is disabled in this test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    return attempts


def _check(config: Path, output: str) -> int:
    return main(["check", "--config", str(config), "--output", output])


def _report(output: str, stdout: bytes) -> bytes:
    return stdout if output == "-" else Path(output).read_bytes()


@pytest.fixture(autouse=True)
def _isolated_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize("output", ["-", "report.json"])
def test_minimal_package_scoped_readonly_isolation(
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    output: str,
) -> None:
    config = CONFIGS["minimal"]
    project_root = os.path.realpath(config.parent)
    config_real = os.path.realpath(config)
    packages = _packages(config)
    expected_code, expected_err = expected_outcome(config)
    expected_bytes = golden_path(config).read_bytes()
    opened = _record_opens(monkeypatch)
    scanned = _record_dir_calls(monkeypatch, "scandir")
    listed = _record_dir_calls(monkeypatch, "listdir")
    network_attempts = _disable_network(monkeypatch)

    code = _check(config, output)
    opened_calls = list(opened)
    scanned_calls = list(scanned)
    listed_calls = list(listed)

    captured = capsysbinary.readouterr()
    assert code == expected_code
    assert captured.err == expected_err
    assert _report(output, captured.out) == expected_bytes

    assert scanned_calls != []
    assert all(
        _under_any(call.raw_path, packages) and _under_any(call.real_path, packages)
        for call in scanned_calls
    )
    assert listed_calls == []

    project_opens = [
        call for call in opened_calls if _under(call.real_path, project_root)
    ]
    assert any(
        call.real_path == config_real and call.read_only for call in project_opens
    )
    source_opens = [call for call in project_opens if call.real_path != config_real]
    assert source_opens != []
    assert all(
        call.read_only
        and _under_any(call.raw_path, packages)
        and _under_any(call.real_path, packages)
        and call.real_path.endswith(".py")
        for call in source_opens
    )
    pkg_root = Path(packages["acme_shop"])
    assert {call.real_path for call in source_opens} == {
        os.path.realpath(pkg_root / name)
        for name in ("__init__.py", "orders.py", "payments.py")
    }
    assert _imported_package_modules(packages, (project_root,)) == []
    assert network_attempts == []


@pytest.mark.parametrize("output", ["-", "report.json"])
def test_full_surface_package_scoped_readonly_isolation(
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    output: str,
) -> None:
    config = CONFIGS["full-surface"]
    project_root = os.path.realpath(config.parent)
    config_real = os.path.realpath(config)
    packages = _packages(config)
    excluded_legacy = os.path.realpath(Path(packages["bookshop"]) / "legacy")
    expected_code, expected_err = expected_outcome(config)
    expected_bytes = golden_path(config).read_bytes()
    opened = _record_opens(monkeypatch)
    scanned = _record_dir_calls(monkeypatch, "scandir")
    listed = _record_dir_calls(monkeypatch, "listdir")
    network_attempts = _disable_network(monkeypatch)

    code = _check(config, output)
    opened_calls = list(opened)
    scanned_calls = list(scanned)
    listed_calls = list(listed)

    captured = capsysbinary.readouterr()
    assert code == expected_code
    assert captured.err == expected_err
    assert _report(output, captured.out) == expected_bytes

    assert scanned_calls != []
    assert all(
        _under_any(call.raw_path, packages) and _under_any(call.real_path, packages)
        for call in scanned_calls
    )
    assert listed_calls == []

    project_opens = [
        call for call in opened_calls if _under(call.real_path, project_root)
    ]
    assert any(
        call.real_path == config_real and call.read_only for call in project_opens
    )
    source_opens = [call for call in project_opens if call.real_path != config_real]
    assert source_opens != []
    assert all(
        call.read_only
        and _under_any(call.raw_path, packages)
        and _under_any(call.real_path, packages)
        and call.real_path.endswith(".py")
        and not _under(call.real_path, excluded_legacy)
        for call in source_opens
    )
    pkg_root = Path(packages["bookshop"])
    assert {call.real_path for call in source_opens} == {
        os.path.realpath(pkg_root / rel)
        for rel in (
            "__init__.py",
            "domain/__init__.py",
            "domain/catalog.py",
            "ui/__init__.py",
            "ui/views.py",
        )
    }
    assert _imported_package_modules(packages, (project_root,)) == []
    assert network_attempts == []


@pytest.mark.parametrize("output", ["-", "out/report.json"])
def test_symlinks_and_out_of_package_files_are_isolated(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    output: str,
) -> None:
    project = tmp_path / "project"
    outside = tmp_path / "outside"
    outside_dir = tmp_path / "outside_dir"
    (tmp_path / "out").mkdir()
    outside.mkdir()
    outside_dir.mkdir()
    (outside / "secret.py").write_text("import os\n", encoding="utf-8")
    (outside_dir / "sub.py").write_text("import sys\n", encoding="utf-8")

    pkg = project / "src" / "acme_shop"
    (pkg / "legacy").mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "app.py").write_text("import acme_shop.legacy.old\n", encoding="utf-8")
    (pkg / "legacy" / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "legacy" / "old.py").write_text("def invalid(:\n", encoding="utf-8")
    (pkg / "README.txt").write_text("not python\n", encoding="utf-8")
    (pkg / "app.pyi").write_text("x: int\n", encoding="utf-8")
    (pkg / "linked_mod.py").symlink_to(outside / "secret.py")
    (pkg / "linked_dir").symlink_to(outside_dir)

    other_pkg = project / "src" / "other_pkg"
    other_pkg.mkdir(parents=True)
    (other_pkg / "__init__.py").write_text("", encoding="utf-8")
    (other_pkg / "secret.py").write_text("def invalid(:\n", encoding="utf-8")
    (project / "scripts").mkdir()
    (project / "scripts" / "tool.py").write_text("def invalid(:\n", encoding="utf-8")
    (project / "top.py").write_text("def invalid(:\n", encoding="utf-8")

    config = project / "dogwatch.toml"
    config.write_text(
        "[python]\n"
        'exclude = ["src/acme_shop/legacy/**"]\n\n'
        "[[python.packages]]\n"
        'name = "acme_shop"\n'
        'root = "src"\n',
        encoding="utf-8",
    )

    project_root = os.path.realpath(project)
    outside_root = os.path.realpath(outside)
    outside_dir_root = os.path.realpath(outside_dir)
    config_real = os.path.realpath(config)
    packages = _packages(config)
    watched_roots = {
        "project": project_root,
        "outside": outside_root,
        "outside_dir": outside_dir_root,
    }
    linked_mod_raw = os.path.abspath(pkg / "linked_mod.py")
    linked_dir_raw = os.path.abspath(pkg / "linked_dir")

    opened = _record_opens(monkeypatch)
    scanned = _record_dir_calls(monkeypatch, "scandir")
    listed = _record_dir_calls(monkeypatch, "listdir")
    network_attempts = _disable_network(monkeypatch)

    code = _check(config, output)

    captured = capsysbinary.readouterr()
    assert code == 0
    assert captured.err == b""

    assert scanned != []
    assert all(
        _under_any(call.raw_path, packages)
        and _under_any(call.real_path, packages)
        and not _under(call.raw_path, linked_dir_raw)
        and not _under(call.real_path, outside_dir_root)
        for call in scanned
    )
    assert listed == []

    watched_opens = [
        call
        for call in opened
        if _under_any(call.raw_path, watched_roots)
        or _under_any(call.real_path, watched_roots)
    ]
    assert any(
        call.real_path == config_real and call.read_only for call in watched_opens
    )
    source_opens = [call for call in watched_opens if call.real_path != config_real]
    assert all(
        call.read_only
        and _under_any(call.raw_path, packages)
        and _under_any(call.real_path, packages)
        and call.real_path.endswith(".py")
        and call.raw_path != linked_mod_raw
        and not _under(call.real_path, outside_root)
        and not _under(call.real_path, outside_dir_root)
        for call in source_opens
    )
    assert {call.real_path for call in source_opens} == {
        os.path.realpath(pkg / "__init__.py"),
        os.path.realpath(pkg / "app.py"),
    }
    assert (
        _imported_package_modules(
            {**packages, "other_pkg": os.path.realpath(other_pkg)},
            (project_root, outside_root, outside_dir_root),
        )
        == []
    )
    assert network_attempts == []


@pytest.mark.parametrize("fixture", FIXTURES)
def test_source_that_raises_on_import_does_not_change_outcome(
    tmp_path: Path,
    capsysbinary: pytest.CaptureFixture[bytes],
    fixture: str,
) -> None:
    copy = tmp_path / fixture
    shutil.copytree(CONFIGS[fixture].parent, copy)
    config = copy / "dogwatch.toml"
    packages = _packages(config)
    for directory in packages.values():
        Path(directory, "__init__.py").write_bytes(
            b'raise RuntimeError("fixture code must never be imported")\n'
        )

    code = _check(config, "-")

    captured = capsysbinary.readouterr()
    assert code == expected_outcome(config)[0]
    assert captured.err == expected_outcome(config)[1]
    assert captured.out == golden_path(CONFIGS[fixture]).read_bytes()
    assert _imported_package_modules(packages) == []


@pytest.mark.parametrize("fixture", FIXTURES)
def test_run_succeeds_with_network_disabled(
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    fixture: str,
) -> None:
    config = CONFIGS[fixture]
    packages = _packages(config)
    attempts = _disable_network(monkeypatch)

    code = _check(config, "-")

    captured = capsysbinary.readouterr()
    assert code == expected_outcome(config)[0]
    assert captured.err == expected_outcome(config)[1]
    assert captured.out == golden_path(config).read_bytes()
    assert attempts == []
    assert _imported_package_modules(packages) == []
