import os
import posixpath
import stat
from dataclasses import dataclass
from typing import Final

from dogwatch._validate import is_identifier
from dogwatch.collector.model import (
    DiscoveredModule,
    LocalModuleIndex,
    sort_modules,
)
from dogwatch.config import DogwatchConfig
from dogwatch.diagnostics import SOURCE_UNREADABLE, Diagnostic
from dogwatch.exclude import ExclusionDecl, matches

MAX_SOURCE_BYTES: Final[int] = 10 * 1024 * 1024
_READ_CHUNK_SIZE: Final[int] = 64 * 1024
_SKIPPED_DIRS: Final[frozenset[str]] = frozenset({"__pycache__", "site-packages"})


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
]:
    config_dir = os.path.dirname(cfg.path_arg)
    modules_by_name: dict[str, DiscoveredModule] = {}
    source_files: list[SourceFile] = []
    diagnostics: list[Diagnostic] = []

    for decl in cfg.packages:
        package_fs_dir = os.path.join(config_dir, decl.root, decl.name)
        package_rel_dir = posixpath.normpath(f"{decl.root}/{decl.name}")
        try:
            st = os.lstat(package_fs_dir)
        except OSError as exc:
            diagnostics.append(
                _unreadable(
                    f"{package_rel_dir}: cannot read directory: "
                    f"{exc.strerror or 'I/O error'}"
                )
            )
            continue
        if stat.S_ISLNK(st.st_mode):
            continue
        if not stat.S_ISDIR(st.st_mode):
            diagnostics.append(
                _unreadable(f"{package_rel_dir}: package path is not a directory")
            )
            continue

        _walk_directory(
            fs_dir=package_fs_dir,
            rel_dir=package_rel_dir,
            module_name=decl.name,
            top_package=decl.name,
            exclusions=cfg.exclusions,
            modules_by_name=modules_by_name,
            source_files=source_files,
            diagnostics=diagnostics,
        )

    modules = sort_modules(modules_by_name.values())
    module_index = LocalModuleIndex(frozenset(modules_by_name))
    sorted_sources = tuple(sorted(source_files, key=lambda sf: sf.path))
    return module_index, modules, sorted_sources, tuple(diagnostics)


def read_source_bytes(source_file: SourceFile) -> bytes | Diagnostic:
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
    fd: int | None = None
    try:
        fd = os.open(source_file.fs_path, flags)
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return _unreadable(f"{source_file.path}: source path is not a regular file")
        if st.st_size > MAX_SOURCE_BYTES:
            return _unreadable(
                f"{source_file.path}: source file exceeds the 10 MiB raw-byte limit"
            )
        chunks: list[bytes] = []
        total = 0
        while True:
            remaining = MAX_SOURCE_BYTES + 1 - total
            chunk = os.read(fd, min(_READ_CHUNK_SIZE, remaining))
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_SOURCE_BYTES:
                return _unreadable(
                    f"{source_file.path}: source file exceeds the 10 MiB raw-byte limit"
                )
            chunks.append(chunk)
        return b"".join(chunks)
    except OSError as exc:
        return _unreadable(
            f"{source_file.path}: cannot read source file: "
            f"{exc.strerror or 'I/O error'}"
        )
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _walk_directory(
    *,
    fs_dir: str,
    rel_dir: str,
    module_name: str,
    top_package: str,
    exclusions: tuple[ExclusionDecl, ...],
    modules_by_name: dict[str, DiscoveredModule],
    source_files: list[SourceFile],
    diagnostics: list[Diagnostic],
) -> None:
    try:
        with os.scandir(fs_dir) as it:
            entries = sorted(it, key=lambda entry: entry.name)
    except OSError as exc:
        diagnostics.append(
            _unreadable(
                f"{rel_dir}: cannot read directory: {exc.strerror or 'I/O error'}"
            )
        )
        return

    has_init = False
    subdirs: list[tuple[str, str, str]] = []

    for entry in entries:
        try:
            is_symlink = entry.is_symlink()
        except OSError as exc:
            entry_rel = posixpath.normpath(f"{rel_dir}/{entry.name}")
            diagnostics.append(
                _unreadable(
                    f"{entry_rel}: cannot read directory: {exc.strerror or 'I/O error'}"
                )
            )
            continue
        if is_symlink:
            continue
        if entry.name.startswith("."):
            continue

        try:
            is_dir = entry.is_dir(follow_symlinks=False)
        except OSError as exc:
            entry_rel = posixpath.normpath(f"{rel_dir}/{entry.name}")
            diagnostics.append(
                _unreadable(
                    f"{entry_rel}: cannot read directory: {exc.strerror or 'I/O error'}"
                )
            )
            continue

        entry_fs = os.path.join(fs_dir, entry.name)
        entry_rel = posixpath.normpath(f"{rel_dir}/{entry.name}")

        if is_dir:
            if entry.name in _SKIPPED_DIRS:
                continue
            if not is_identifier(entry.name):
                continue
            if _has_pyvenv_cfg(entry_fs):
                continue
            subdirs.append((entry_fs, entry_rel, f"{module_name}.{entry.name}"))
            continue

        if not entry.name.endswith(".py"):
            continue
        stem = entry.name[:-3]
        if not stem or "." in stem:
            continue

        excluded = _is_excluded(entry_rel, exclusions)
        if stem == "__init__":
            has_init = True
            _register_module(
                modules_by_name,
                DiscoveredModule(
                    module_name=module_name,
                    path=entry_rel,
                    is_package=True,
                    is_excluded=excluded,
                ),
            )
            if not excluded:
                source_files.append(
                    SourceFile(
                        module_name=module_name,
                        path=entry_rel,
                        fs_path=entry_fs,
                        is_package=True,
                        top_package=top_package,
                    )
                )
        else:
            child_module = f"{module_name}.{stem}"
            _register_module(
                modules_by_name,
                DiscoveredModule(
                    module_name=child_module,
                    path=entry_rel,
                    is_package=False,
                    is_excluded=excluded,
                ),
            )
            if not excluded:
                source_files.append(
                    SourceFile(
                        module_name=child_module,
                        path=entry_rel,
                        fs_path=entry_fs,
                        is_package=False,
                        top_package=top_package,
                    )
                )

    if not has_init:
        _register_module(
            modules_by_name,
            DiscoveredModule(
                module_name=module_name,
                path=None,
                is_package=True,
                is_excluded=False,
            ),
        )

    for child_fs, child_rel, child_module in subdirs:
        _walk_directory(
            fs_dir=child_fs,
            rel_dir=child_rel,
            module_name=child_module,
            top_package=top_package,
            exclusions=exclusions,
            modules_by_name=modules_by_name,
            source_files=source_files,
            diagnostics=diagnostics,
        )


def _module_precedence(module: DiscoveredModule) -> int:
    if module.is_package and module.path is not None:
        return 2
    if not module.is_package:
        return 1
    return 0


def _register_module(
    modules_by_name: dict[str, DiscoveredModule],
    candidate: DiscoveredModule,
) -> None:
    existing = modules_by_name.get(candidate.module_name)
    if existing is None or _module_precedence(candidate) > _module_precedence(existing):
        modules_by_name[candidate.module_name] = candidate


def _has_pyvenv_cfg(directory: str) -> bool:
    try:
        os.lstat(os.path.join(directory, "pyvenv.cfg"))
    except OSError:
        return False
    return True


def _is_excluded(rel_path: str, exclusions: tuple[ExclusionDecl, ...]) -> bool:
    return any(matches(excl.pattern, rel_path) for excl in exclusions)


def _unreadable(message: str) -> Diagnostic:
    return Diagnostic(
        source="dogwatch",
        id=SOURCE_UNREADABLE,
        severity="error",
        message=message,
    )
