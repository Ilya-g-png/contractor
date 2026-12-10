import ast
import sys

import pytest

from dogwatch.collector.parser import RawImportItem, parse_static_imports
from dogwatch.diagnostics import SOURCE_SYNTAX_INVALID, Diagnostic


def _parse_ok(source: str, rel_path: str = "pkg/mod.py") -> tuple[RawImportItem, ...]:
    result = parse_static_imports(rel_path, source.encode("utf-8"))
    assert not isinstance(result, Diagnostic), f"Unexpected diagnostic: {result}"
    return result


def _parse_err(raw_bytes: bytes, rel_path: str = "pkg/mod.py") -> Diagnostic:
    result = parse_static_imports(rel_path, raw_bytes)
    assert isinstance(result, Diagnostic), f"Expected Diagnostic, got {result!r}"
    assert result.source == "dogwatch"
    assert result.id == SOURCE_SYNTAX_INVALID
    assert result.severity == "error"
    return result


@pytest.mark.parametrize(
    "bom",
    [
        b"\xff\xfe",
        b"\xfe\xff",
        b"\xff\xfe\x00\x00",
        b"\x00\x00\xfe\xff",
    ],
)
def test_rejects_utf16_and_utf32_boms(bom: bytes) -> None:
    diag = _parse_err(bom + b"import os\n", rel_path="src/app/mod.py")
    assert diag == Diagnostic(
        source="dogwatch",
        id=SOURCE_SYNTAX_INVALID,
        severity="error",
        message="src/app/mod.py: unsupported UTF-16/UTF-32 byte order mark",
    )


def test_rejects_embedded_null_bytes() -> None:
    diag = _parse_err(b"import os\x00\n", rel_path="src/app/mod.py")
    assert diag == Diagnostic(
        source="dogwatch",
        id=SOURCE_SYNTAX_INVALID,
        severity="error",
        message="src/app/mod.py: source code cannot contain null bytes",
    )


def test_accepts_utf8_bom_and_pep263_encodings() -> None:
    utf8_bom_items = parse_static_imports("pkg/a.py", b"\xef\xbb\xbfimport os\n")
    assert utf8_bom_items == (
        RawImportItem(
            is_from=False,
            module=None,
            level=0,
            imported_name="os",
            line=1,
            column=8,
            stmt_line=1,
            stmt_col=1,
            type_checking=False,
        ),
    )

    latin1_src = b"# -*- coding: latin-1 -*-\nLABEL = 'caf\xe9'\nimport sys\n"
    latin1_items = parse_static_imports("pkg/b.py", latin1_src)
    assert latin1_items == (
        RawImportItem(
            is_from=False,
            module=None,
            level=0,
            imported_name="sys",
            line=3,
            column=8,
            stmt_line=3,
            stmt_col=1,
            type_checking=False,
        ),
    )

    assert parse_static_imports("pkg/empty.py", b"") == ()


def test_rejects_invalid_encoding_cookies_and_bytes() -> None:
    bad_utf8_header = _parse_err(b"x = '\x80'\n", rel_path="pkg/bad_utf8_hdr.py")
    assert bad_utf8_header.message.startswith("pkg/bad_utf8_hdr.py:")

    bad_utf8_body = _parse_err(
        b"# line 1\n# line 2\nx = '\x80'\n",
        rel_path="pkg/bad_utf8.py",
    )
    assert bad_utf8_body.message == "pkg/bad_utf8.py: invalid utf-8 byte sequence"

    unknown_cookie = _parse_err(
        b"# -*- coding: nonexistent-codec-xyz -*-\nimport os\n",
        rel_path="pkg/unknown_codec.py",
    )
    assert unknown_cookie.message.startswith("pkg/unknown_codec.py:")

    bom_conflict = _parse_err(
        b"\xef\xbb\xbf# -*- coding: latin-1 -*-\nimport os\n",
        rel_path="pkg/bom_conflict.py",
    )
    assert bom_conflict.message.startswith("pkg/bom_conflict.py:")


def test_syntax_error_includes_rel_path_and_lineno_without_host_path() -> None:
    diag = _parse_err(b"import os\ndef broken(:\n", rel_path="pkg/broken.py")
    assert diag.message.startswith("pkg/broken.py:2: ")
    assert "/Users/" not in diag.message
    assert "/tmp/" not in diag.message


@pytest.mark.parametrize(
    ("exc", "expected_message"),
    [
        (SyntaxError("bad syntax"), "pkg/mod.py: bad syntax"),
        (UnicodeError("bad unicode"), "pkg/mod.py: invalid source encoding"),
        (LookupError("unknown codec"), "pkg/mod.py: unknown source encoding"),
        (RecursionError("too deep"), "pkg/mod.py: maximum AST nesting depth exceeded"),
        (MemoryError("oom"), "pkg/mod.py: out of memory while parsing source"),
        (ValueError("bad source"), "pkg/mod.py: invalid Python source"),
    ],
)
def test_catches_all_ast_parse_exception_types(
    monkeypatch: pytest.MonkeyPatch,
    exc: BaseException,
    expected_message: str,
) -> None:
    def _boom(*_args: object, **_kwargs: object) -> ast.Module:
        raise exc

    monkeypatch.setattr(ast, "parse", _boom)
    diag = _parse_err(b"import os\n", rel_path="pkg/mod.py")
    assert diag == Diagnostic(
        source="dogwatch",
        id=SOURCE_SYNTAX_INVALID,
        severity="error",
        message=expected_message,
    )


def test_extracts_exact_locations_and_canonical_names_ignoring_asname() -> None:
    source = (
        "import alpha as a_alias, beta.gamma as bg\n"
        "from pkg.sub import (\n"
        "    one as first,\n"
        "    two,\n"
        ")\n"
        "from . import rel_one as r1\n"
        "from ..sibling import *\n"
    )
    items = _parse_ok(source)
    assert items == (
        RawImportItem(
            is_from=False,
            module=None,
            level=0,
            imported_name="alpha",
            line=1,
            column=8,
            stmt_line=1,
            stmt_col=1,
            type_checking=False,
        ),
        RawImportItem(
            is_from=False,
            module=None,
            level=0,
            imported_name="beta.gamma",
            line=1,
            column=26,
            stmt_line=1,
            stmt_col=1,
            type_checking=False,
        ),
        RawImportItem(
            is_from=True,
            module="pkg.sub",
            level=0,
            imported_name="one",
            line=3,
            column=5,
            stmt_line=2,
            stmt_col=1,
            type_checking=False,
        ),
        RawImportItem(
            is_from=True,
            module="pkg.sub",
            level=0,
            imported_name="two",
            line=4,
            column=5,
            stmt_line=2,
            stmt_col=1,
            type_checking=False,
        ),
        RawImportItem(
            is_from=True,
            module=None,
            level=1,
            imported_name="rel_one",
            line=6,
            column=15,
            stmt_line=6,
            stmt_col=1,
            type_checking=False,
        ),
        RawImportItem(
            is_from=True,
            module="sibling",
            level=2,
            imported_name="*",
            line=7,
            column=23,
            stmt_line=7,
            stmt_col=1,
            type_checking=False,
        ),
    )


def test_walks_all_compound_statements_in_lexical_order() -> None:
    source = """\
import m01_module

def sync_fn():
    import m02_func

async def async_fn():
    import m03_async_func
    async for _ in items:
        import m04_async_for
    else:
        import m05_async_for_else
    async with ctx():
        import m06_async_with

class Cls:
    import m07_class

if cond:
    import m08_if
elif other:
    import m09_elif
else:
    import m10_else

for _ in items:
    import m11_for
else:
    import m12_for_else

while flag:
    import m13_while
else:
    import m14_while_else

with ctx():
    import m15_with

try:
    import m16_try
except ValueError:
    import m17_except
else:
    import m18_try_else
finally:
    import m19_finally

try:
    import m20_trystar
except* ValueError:
    import m21_exceptstar
else:
    import m22_trystar_else
finally:
    import m23_trystar_finally

match value:
    case 1:
        import m24_match_1
    case _:
        import m25_match_2
"""
    items = _parse_ok(source)
    assert [item.imported_name for item in items] == [
        "m01_module",
        "m02_func",
        "m03_async_func",
        "m04_async_for",
        "m05_async_for_else",
        "m06_async_with",
        "m07_class",
        "m08_if",
        "m09_elif",
        "m10_else",
        "m11_for",
        "m12_for_else",
        "m13_while",
        "m14_while_else",
        "m15_with",
        "m16_try",
        "m17_except",
        "m18_try_else",
        "m19_finally",
        "m20_trystar",
        "m21_exceptstar",
        "m22_trystar_else",
        "m23_trystar_finally",
        "m24_match_1",
        "m25_match_2",
    ]
    assert all(not item.type_checking for item in items)


@pytest.mark.parametrize(
    ("header", "guard"),
    [
        ("import typing", "typing.TYPE_CHECKING"),
        ("import typing as t", "t.TYPE_CHECKING"),
        ("import typing_extensions", "typing_extensions.TYPE_CHECKING"),
        ("import typing_extensions as te", "te.TYPE_CHECKING"),
        ("from typing import TYPE_CHECKING", "TYPE_CHECKING"),
        ("from typing import TYPE_CHECKING as TC", "TC"),
        ("from typing_extensions import TYPE_CHECKING", "TYPE_CHECKING"),
        ("from typing_extensions import TYPE_CHECKING as TE_TC", "TE_TC"),
        ("from typing import *", "TYPE_CHECKING"),
        ("from typing_extensions import *", "TYPE_CHECKING"),
    ],
)
def test_positive_type_checking_guards(header: str, guard: str) -> None:
    source = (
        f"{header}\n"
        f"if {guard}:\n"
        "    import guarded_direct\n"
        "    if other:\n"
        "        import guarded_nested\n"
        "elif other:\n"
        "    import elif_branch\n"
        "else:\n"
        "    import else_branch\n"
    )
    items = _parse_ok(source)
    by_name = {item.imported_name: item.type_checking for item in items}
    assert by_name["guarded_direct"] is True
    assert by_name["guarded_nested"] is True
    assert by_name["elif_branch"] is False
    assert by_name["else_branch"] is False


@pytest.mark.parametrize(
    "source",
    [
        "from typing import TYPE_CHECKING\nif not TYPE_CHECKING:\n    import target\n",
        "import typing\nif not typing.TYPE_CHECKING:\n    import target\n",
        (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING and flag:\n"
            "    import target\n"
        ),
        (
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING or flag:\n"
            "    import target\n"
        ),
        "import typing\nif typing.TYPE_CHECKING and True:\n    import target\n",
        "if False:\n    import target\n",
        "if TYPE_CHECKING:\n    import target\n",
        "if typing.TYPE_CHECKING:\n    import target\n",
        "from .typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import target\n",
        "from custom import TYPE_CHECKING\nif TYPE_CHECKING:\n    import target\n",
        "import custom as typing\nif typing.TYPE_CHECKING:\n    import target\n",
        "TYPE_CHECKING = True\nif TYPE_CHECKING:\n    import target\n",
    ],
)
def test_non_positive_guards_have_type_checking_false(source: str) -> None:
    items = _parse_ok(source)
    target_items = [item for item in items if item.imported_name == "target"]
    assert len(target_items) == 1
    assert target_items[0].type_checking is False


def test_shadowing_and_lexical_scope_isolation() -> None:
    source = """\
from typing import TYPE_CHECKING
import typing as t
import typing_extensions as te

def shadows_param(TYPE_CHECKING, /, t, *te, kw_only=1, **kwargs):
    if TYPE_CHECKING:
        import shadowed_by_posonly
    if t.TYPE_CHECKING:
        import shadowed_by_arg
    if te.TYPE_CHECKING:
        import shadowed_by_vararg

def shadows_kw(*, TYPE_CHECKING=1, **t):
    if TYPE_CHECKING:
        import shadowed_by_kwonly
    if t.TYPE_CHECKING:
        import shadowed_by_kwarg

def shadows_body():
    TYPE_CHECKING = False
    if TYPE_CHECKING:
        import shadowed_in_fn
    from typing import TYPE_CHECKING as LOCAL_TC
    if LOCAL_TC:
        import local_tc_inside_fn

class ShadowsClass:
    del TYPE_CHECKING
    if TYPE_CHECKING:
        import shadowed_in_class

if TYPE_CHECKING:
    import outer_still_guarded

if t.TYPE_CHECKING:
    import outer_mod_still_guarded

if te.TYPE_CHECKING:
    import outer_te_still_guarded

if LOCAL_TC:
    import local_tc_did_not_leak
"""
    items = _parse_ok(source)
    by_name = {item.imported_name: item.type_checking for item in items}
    assert by_name["shadowed_by_posonly"] is False
    assert by_name["shadowed_by_arg"] is False
    assert by_name["shadowed_by_vararg"] is False
    assert by_name["shadowed_by_kwonly"] is False
    assert by_name["shadowed_by_kwarg"] is False
    assert by_name["shadowed_in_fn"] is False
    assert by_name["local_tc_inside_fn"] is True
    assert by_name["shadowed_in_class"] is False
    assert by_name["outer_still_guarded"] is True
    assert by_name["outer_mod_still_guarded"] is True
    assert by_name["outer_te_still_guarded"] is True
    assert by_name["local_tc_did_not_leak"] is False


@pytest.mark.parametrize(
    "rebinding",
    [
        "TYPE_CHECKING = True",
        "a, TYPE_CHECKING = 1, 2",
        "[*TYPE_CHECKING] = [1]",
        "TYPE_CHECKING: bool = True",
        "TYPE_CHECKING += 1",
        "del TYPE_CHECKING",
        "for TYPE_CHECKING in [1]:\n    pass",
        "with ctx() as TYPE_CHECKING:\n    pass",
        "try:\n    pass\nexcept Exception as TYPE_CHECKING:\n    pass",
        "def TYPE_CHECKING():\n    pass",
        "async def TYPE_CHECKING():\n    pass",
        "class TYPE_CHECKING:\n    pass",
        "match val:\n    case TYPE_CHECKING:\n        pass",
        "match val:\n    case [*TYPE_CHECKING]:\n        pass",
        "match val:\n    case {'k': v, **TYPE_CHECKING}:\n        pass",
        "import os as TYPE_CHECKING",
        "from os import path as TYPE_CHECKING",
    ],
)
def test_rebinding_forms_unbind_type_checking_alias(rebinding: str) -> None:
    source = (
        "from typing import TYPE_CHECKING\n"
        f"{rebinding}\n"
        "if TYPE_CHECKING:\n"
        "    import after_rebind\n"
    )
    items = _parse_ok(source)
    after = [item for item in items if item.imported_name == "after_rebind"]
    assert len(after) == 1
    assert after[0].type_checking is False


@pytest.mark.skipif(sys.version_info < (3, 12), reason="PEP 695 requires Python 3.12+")
def test_type_alias_statement_unbinds_type_checking_alias() -> None:
    source = (
        "from typing import TYPE_CHECKING\n"
        "type TYPE_CHECKING = int\n"
        "if TYPE_CHECKING:\n"
        "    import after_type_alias\n"
    )
    items = _parse_ok(source)
    after = [item for item in items if item.imported_name == "after_type_alias"]
    assert len(after) == 1
    assert after[0].type_checking is False


def test_attribute_assignment_does_not_unbind_typing_module() -> None:
    source = (
        "import typing\n"
        "typing.custom_attr = 1\n"
        "if typing.TYPE_CHECKING:\n"
        "    import still_guarded\n"
    )
    items = _parse_ok(source)
    by_name = {item.imported_name: item.type_checking for item in items}
    assert by_name["still_guarded"] is True


def test_ignores_dynamic_imports_all_and_string_literals() -> None:
    source = """\
__all__ = ["foo", "bar"]
TEXT = "import secret; from hidden import item"
__import__("os")
importlib.import_module("sys")
exec("import json")
eval("__import__('re')")
"""
    result = parse_static_imports("pkg/dynamic.py", source.encode("utf-8"))
    assert result == ()


def test_never_executes_top_level_code() -> None:
    source = (
        "raise RuntimeError('must never execute during static parsing')\n"
        "import safe_module\n"
    )
    items = _parse_ok(source, rel_path="pkg/side_effect.py")
    assert items == (
        RawImportItem(
            is_from=False,
            module=None,
            level=0,
            imported_name="safe_module",
            line=2,
            column=8,
            stmt_line=2,
            stmt_col=1,
            type_checking=False,
        ),
    )
