import ast
import io
import sys
import tokenize
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from dogwatch.diagnostics import SOURCE_SYNTAX_INVALID, Diagnostic

_UTF16_UTF32_BOMS: Final[tuple[bytes, ...]] = (
    b"\xff\xfe\x00\x00",
    b"\x00\x00\xfe\xff",
    b"\xff\xfe",
    b"\xfe\xff",
)
_TYPING_MODULES: Final[frozenset[str]] = frozenset({"typing", "typing_extensions"})


@dataclass(frozen=True)
class RawImportItem:
    is_from: bool
    module: str | None
    level: int
    imported_name: str
    line: int
    column: int
    stmt_line: int
    stmt_col: int
    type_checking: bool


@dataclass
class _Scope:
    typing_module_aliases: set[str]
    type_checking_aliases: set[str]

    def copy(self) -> "_Scope":
        return _Scope(
            typing_module_aliases=set(self.typing_module_aliases),
            type_checking_aliases=set(self.type_checking_aliases),
        )

    def unbind(self, name: str) -> None:
        self.typing_module_aliases.discard(name)
        self.type_checking_aliases.discard(name)

    def bind_typing_module(self, name: str) -> None:
        self.typing_module_aliases.add(name)
        self.type_checking_aliases.discard(name)

    def bind_type_checking(self, name: str) -> None:
        self.type_checking_aliases.add(name)
        self.typing_module_aliases.discard(name)


def parse_static_imports(
    rel_path: str,
    raw_bytes: bytes,
) -> tuple[RawImportItem, ...] | Diagnostic:
    if raw_bytes.startswith(_UTF16_UTF32_BOMS):
        return _syntax_invalid(f"{rel_path}: unsupported UTF-16/UTF-32 byte order mark")
    if b"\x00" in raw_bytes:
        return _syntax_invalid(f"{rel_path}: source code cannot contain null bytes")

    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw_bytes).readline)
        raw_bytes.decode(encoding)
        tree = ast.parse(raw_bytes, filename=rel_path)
        items: list[RawImportItem] = []
        _walk_statements(
            tree.body,
            _Scope(typing_module_aliases=set(), type_checking_aliases=set()),
            in_type_checking=False,
            items=items,
        )
        return tuple(items)
    except SyntaxError as exc:
        if isinstance(exc.lineno, int) and exc.lineno >= 1:
            return _syntax_invalid(f"{rel_path}:{exc.lineno}: {exc.msg}")
        return _syntax_invalid(f"{rel_path}: {exc.msg}")
    except UnicodeDecodeError as exc:
        return _syntax_invalid(f"{rel_path}: invalid {exc.encoding} byte sequence")
    except UnicodeError:
        return _syntax_invalid(f"{rel_path}: invalid source encoding")
    except LookupError:
        return _syntax_invalid(f"{rel_path}: unknown source encoding")
    except RecursionError:
        return _syntax_invalid(f"{rel_path}: maximum AST nesting depth exceeded")
    except MemoryError:
        return _syntax_invalid(f"{rel_path}: out of memory while parsing source")
    except ValueError:
        return _syntax_invalid(f"{rel_path}: invalid Python source")


def _walk_statements(
    statements: Sequence[ast.stmt],
    scope: _Scope,
    *,
    in_type_checking: bool,
    items: list[RawImportItem],
) -> None:
    for stmt in statements:
        if isinstance(stmt, ast.Import):
            _handle_import(stmt, scope, in_type_checking=in_type_checking, items=items)
        elif isinstance(stmt, ast.ImportFrom):
            _handle_import_from(
                stmt, scope, in_type_checking=in_type_checking, items=items
            )
        elif isinstance(stmt, ast.If):
            is_guard = _is_positive_type_checking_guard(stmt.test, scope)
            _walk_statements(
                stmt.body,
                scope,
                in_type_checking=in_type_checking or is_guard,
                items=items,
            )
            _walk_statements(
                stmt.orelse,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
        elif isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scope.unbind(stmt.name)
            child_scope = scope.copy()
            _unbind_arguments(stmt.args, child_scope)
            _walk_statements(
                stmt.body,
                child_scope,
                in_type_checking=in_type_checking,
                items=items,
            )
        elif isinstance(stmt, ast.ClassDef):
            scope.unbind(stmt.name)
            child_scope = scope.copy()
            _walk_statements(
                stmt.body,
                child_scope,
                in_type_checking=in_type_checking,
                items=items,
            )
        elif isinstance(stmt, (ast.For, ast.AsyncFor)):
            _unbind_target(stmt.target, scope)
            _walk_statements(
                stmt.body,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
            _walk_statements(
                stmt.orelse,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
        elif isinstance(stmt, ast.While):
            _walk_statements(
                stmt.body,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
            _walk_statements(
                stmt.orelse,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
        elif isinstance(stmt, (ast.With, ast.AsyncWith)):
            for with_item in stmt.items:
                if with_item.optional_vars is not None:
                    _unbind_target(with_item.optional_vars, scope)
            _walk_statements(
                stmt.body,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
        elif isinstance(stmt, (ast.Try, ast.TryStar)):
            _walk_statements(
                stmt.body,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
            for handler in stmt.handlers:
                if handler.name is not None:
                    scope.unbind(handler.name)
                _walk_statements(
                    handler.body,
                    scope,
                    in_type_checking=in_type_checking,
                    items=items,
                )
            _walk_statements(
                stmt.orelse,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
            _walk_statements(
                stmt.finalbody,
                scope,
                in_type_checking=in_type_checking,
                items=items,
            )
        elif isinstance(stmt, ast.Match):
            for case in stmt.cases:
                _unbind_pattern(case.pattern, scope)
                _walk_statements(
                    case.body,
                    scope,
                    in_type_checking=in_type_checking,
                    items=items,
                )
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                _unbind_target(target, scope)
        elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
            _unbind_target(stmt.target, scope)
        elif isinstance(stmt, ast.Delete):
            for target in stmt.targets:
                _unbind_target(target, scope)
        elif sys.version_info >= (3, 12) and isinstance(stmt, ast.TypeAlias):
            scope.unbind(stmt.name.id)


def _handle_import(
    stmt: ast.Import,
    scope: _Scope,
    *,
    in_type_checking: bool,
    items: list[RawImportItem],
) -> None:
    stmt_line = stmt.lineno
    stmt_col = stmt.col_offset + 1
    for alias in stmt.names:
        items.append(
            RawImportItem(
                is_from=False,
                module=None,
                level=0,
                imported_name=alias.name,
                line=alias.lineno,
                column=alias.col_offset + 1,
                stmt_line=stmt_line,
                stmt_col=stmt_col,
                type_checking=in_type_checking,
            )
        )
        local_name = (
            alias.asname if alias.asname is not None else alias.name.partition(".")[0]
        )
        if alias.name in _TYPING_MODULES:
            scope.bind_typing_module(local_name)
        else:
            scope.unbind(local_name)


def _handle_import_from(
    stmt: ast.ImportFrom,
    scope: _Scope,
    *,
    in_type_checking: bool,
    items: list[RawImportItem],
) -> None:
    stmt_line = stmt.lineno
    stmt_col = stmt.col_offset + 1
    is_typing_from = stmt.level == 0 and stmt.module in _TYPING_MODULES
    for alias in stmt.names:
        items.append(
            RawImportItem(
                is_from=True,
                module=stmt.module,
                level=stmt.level,
                imported_name=alias.name,
                line=alias.lineno,
                column=alias.col_offset + 1,
                stmt_line=stmt_line,
                stmt_col=stmt_col,
                type_checking=in_type_checking,
            )
        )
        if alias.name == "*":
            if is_typing_from:
                scope.bind_type_checking("TYPE_CHECKING")
            continue
        local_name = alias.asname if alias.asname is not None else alias.name
        if is_typing_from and alias.name == "TYPE_CHECKING":
            scope.bind_type_checking(local_name)
        else:
            scope.unbind(local_name)


def _is_positive_type_checking_guard(test: ast.expr, scope: _Scope) -> bool:
    if isinstance(test, ast.Name):
        return test.id in scope.type_checking_aliases
    return (
        isinstance(test, ast.Attribute)
        and isinstance(test.value, ast.Name)
        and test.value.id in scope.typing_module_aliases
        and test.attr == "TYPE_CHECKING"
    )


def _unbind_arguments(args: ast.arguments, scope: _Scope) -> None:
    for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs):
        scope.unbind(arg.arg)
    if args.vararg is not None:
        scope.unbind(args.vararg.arg)
    if args.kwarg is not None:
        scope.unbind(args.kwarg.arg)


def _unbind_target(target: ast.expr, scope: _Scope) -> None:
    if isinstance(target, ast.Name):
        scope.unbind(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            _unbind_target(element, scope)
    elif isinstance(target, ast.Starred):
        _unbind_target(target.value, scope)


def _unbind_pattern(pattern: ast.pattern, scope: _Scope) -> None:
    if isinstance(pattern, ast.MatchAs):
        if pattern.name is not None:
            scope.unbind(pattern.name)
        if pattern.pattern is not None:
            _unbind_pattern(pattern.pattern, scope)
    elif isinstance(pattern, ast.MatchStar):
        if pattern.name is not None:
            scope.unbind(pattern.name)
    elif isinstance(pattern, ast.MatchMapping):
        if pattern.rest is not None:
            scope.unbind(pattern.rest)
        for sub in pattern.patterns:
            _unbind_pattern(sub, scope)
    elif isinstance(pattern, ast.MatchSequence):
        for sub in pattern.patterns:
            _unbind_pattern(sub, scope)
    elif isinstance(pattern, ast.MatchClass):
        for sub in pattern.patterns:
            _unbind_pattern(sub, scope)
        for sub in pattern.kwd_patterns:
            _unbind_pattern(sub, scope)
    elif isinstance(pattern, ast.MatchOr):
        for sub in pattern.patterns:
            _unbind_pattern(sub, scope)


def _syntax_invalid(message: str) -> Diagnostic:
    return Diagnostic(
        source="dogwatch",
        id=SOURCE_SYNTAX_INVALID,
        severity="error",
        message=message,
    )
