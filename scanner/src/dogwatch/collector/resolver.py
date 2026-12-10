from collections.abc import Sequence

from dogwatch.collector.discovery import (
    SourceFile,
    discover_packages,
    read_source_bytes,
)
from dogwatch.collector.model import (
    CollectionResult,
    ImportEdge,
    LocalModuleIndex,
    sort_import_edges,
    sort_modules,
)
from dogwatch.collector.parser import RawImportItem, parse_static_imports
from dogwatch.config import DogwatchConfig
from dogwatch.diagnostics import IMPORT_UNRESOLVABLE, Diagnostic
from dogwatch.report import sort_diagnostics


def collect_python_imports(cfg: DogwatchConfig) -> CollectionResult:
    module_index, modules, source_files, discovery_diagnostics = discover_packages(cfg)
    edges: list[ImportEdge] = []
    diagnostics: list[Diagnostic] = list(discovery_diagnostics)

    for source_file in source_files:
        raw = read_source_bytes(source_file)
        if isinstance(raw, Diagnostic):
            diagnostics.append(raw)
            continue

        parsed = parse_static_imports(source_file.path, raw)
        if isinstance(parsed, Diagnostic):
            diagnostics.append(parsed)
            continue

        file_edges, file_diagnostics = resolve_file_imports(
            source_file,
            parsed,
            module_index,
        )
        edges.extend(file_edges)
        diagnostics.extend(file_diagnostics)

    return CollectionResult(
        module_index=module_index,
        modules=sort_modules(modules),
        edges=sort_import_edges(edges),
        diagnostics=tuple(sort_diagnostics(diagnostics)),
    )


def resolve_file_imports(
    source_file: SourceFile,
    items: Sequence[RawImportItem],
    module_index: LocalModuleIndex,
) -> tuple[tuple[ImportEdge, ...], tuple[Diagnostic, ...]]:
    edges: list[ImportEdge] = []
    diagnostics: list[Diagnostic] = []
    seen_unresolvable: set[tuple[int, int]] = set()
    parts = source_file.module_name.split(".")
    anchor = parts if source_file.is_package else parts[:-1]

    for item in items:
        if not item.is_from:
            edges.append(
                ImportEdge(
                    source_module=source_file.module_name,
                    target_module=item.imported_name,
                    qualified_name=item.imported_name,
                    path=source_file.path,
                    line=item.line,
                    column=item.column,
                    type_checking=item.type_checking,
                )
            )
            continue

        if item.level == 0:
            if item.module is None or item.module == "__future__":
                continue
            base = item.module
        else:
            keep = len(anchor) - (item.level - 1)
            if keep < 1:
                stmt_key = (item.stmt_line, item.stmt_col)
                if stmt_key not in seen_unresolvable:
                    seen_unresolvable.add(stmt_key)
                    diagnostics.append(
                        _import_unresolvable(
                            f"{source_file.path}:{item.stmt_line}: relative import "
                            f"climbs above top-level package "
                            f"'{source_file.top_package}'"
                        )
                    )
                continue
            prefix = ".".join(anchor[:keep])
            base = f"{prefix}.{item.module}" if item.module else prefix

        if item.imported_name == "*":
            target_module = base
            qualified_name = base
        else:
            candidate = f"{base}.{item.imported_name}"
            if candidate in module_index:
                target_module = candidate
                qualified_name = candidate
            else:
                target_module = base
                qualified_name = candidate

        edges.append(
            ImportEdge(
                source_module=source_file.module_name,
                target_module=target_module,
                qualified_name=qualified_name,
                path=source_file.path,
                line=item.line,
                column=item.column,
                type_checking=item.type_checking,
            )
        )

    return tuple(edges), tuple(diagnostics)


def _import_unresolvable(message: str) -> Diagnostic:
    return Diagnostic(
        source="dogwatch",
        id=IMPORT_UNRESOLVABLE,
        severity="error",
        message=message,
    )
