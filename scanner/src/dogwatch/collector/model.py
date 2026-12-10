from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from dogwatch.diagnostics import Diagnostic


@dataclass(frozen=True)
class DiscoveredModule:
    module_name: str
    path: str | None
    is_package: bool
    is_excluded: bool


@dataclass(frozen=True)
class LocalModuleIndex:
    modules: frozenset[str]

    def __contains__(self, module_name: object) -> bool:
        return isinstance(module_name, str) and module_name in self.modules

    def __iter__(self) -> Iterator[str]:
        return iter(sorted(self.modules))

    def __len__(self) -> int:
        return len(self.modules)

    def __bool__(self) -> bool:
        return bool(self.modules)


@dataclass(frozen=True)
class ImportEdge:
    source_module: str
    target_module: str
    qualified_name: str
    path: str
    line: int
    column: int
    type_checking: bool


@dataclass(frozen=True)
class CollectionResult:
    module_index: LocalModuleIndex
    modules: tuple[DiscoveredModule, ...]
    edges: tuple[ImportEdge, ...]
    diagnostics: tuple[Diagnostic, ...]


def sort_modules(
    modules: Iterable[DiscoveredModule],
) -> tuple[DiscoveredModule, ...]:
    return tuple(sorted(modules, key=lambda module: module.module_name))


def sort_import_edges(
    edges: Iterable[ImportEdge],
) -> tuple[ImportEdge, ...]:
    return tuple(
        sorted(
            edges,
            key=lambda edge: (
                edge.path,
                edge.line,
                edge.column,
                edge.source_module,
                edge.target_module,
                edge.qualified_name,
                edge.type_checking,
            ),
        )
    )
