"""Blind specification tests for Code-Wire extractor scoping, soft types, and temp clone (increment cw2)."""
import ast
import json
import os
import re
import signal
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import codewire_extract as cw  # noqa: E402
import codewire_marks as cm  # noqa: E402

EXTRACT_SCRIPT = ROOT / "tools" / "codewire_extract.py"
EXPECTED_JSON_KEYS = {
    "marks",
    "graph_nodes",
    "calls",
    "top_level_sites",
    "findings",
    "parse_failures",
}
SUMMARY_LINE_RE = re.compile(
    r"^marks=\d+ graph_nodes=\d+ calls=\d+ findings=\d+ parse_failures=\d+$"
)


def _parse_mem(files: dict[str, str]) -> dict[str, tuple[list[str], ast.AST]]:
    """Build an in-memory `parsed` mapping `{rel: (lines, ast_tree)}` without touching disk."""
    return {rel: (src.splitlines(), ast.parse(src)) for rel, src in files.items()}


def _find_call(fn: ast.AST, unparsed_expr: str) -> ast.Call:
    """Locate the exact ast.Call inside fn matching unparsed_expr (never hand-count indices)."""
    for call in cw.own_calls(fn):
        if ast.unparse(call) == unparsed_expr:
            return call
    available = [ast.unparse(c) for c in cw.own_calls(fn)]
    raise AssertionError(f"call {unparsed_expr!r} not found; saw {available!r}")


def _graph_md(nodes_body: str) -> str:
    return f"# Graph\n\n## Nodes\n\n{nodes_body.strip()}\n"


def _diff_for(files: dict[str, str], graph_body: str, **diff_kwargs):
    parsed = _parse_mem(files)
    marks = cw.extract_marks(parsed)
    nodes = cw.parse_graph(_graph_md(graph_body))
    return cw.diff(marks, nodes, {}, {}, **diff_kwargs)


def _drift(findings: list[dict]) -> list[dict]:
    return [f for f in findings if not f["kind"].startswith("info_")]


def _run_cli(
    args: list[str],
    *,
    env: dict[str, str] | None = None,
    isolated: bool = True,
    timeout: int = 20,
) -> subprocess.CompletedProcess:
    cmd = [sys.executable]
    if isolated:
        cmd.append("-I")
    cmd.extend(["-B", str(EXTRACT_SCRIPT), *args])
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=timeout,
    )


def _write_tree(base: Path, files: dict[str, str | bytes]) -> None:
    for rel, content in files.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")


def _snapshot_bytes(root: Path, exclude: Path | None = None) -> dict[str, bytes]:
    out = {}
    exc = exclude.resolve() if exclude else None
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not p.is_file():
            continue
        if exc is not None:
            try:
                p.resolve().relative_to(exc)
                continue
            except ValueError:
                pass
        out[p.relative_to(root).as_posix()] = p.read_bytes()
    return out


# =============================================================================
# R-CW340-013: Unannotated parameters default to info, zero drift, exit 0
# =============================================================================


def test_unannotated_param_default_is_info_zero_drift():
    """R-CW340-013 (T-26): Unannotated Python parameters must emit info_input_untyped_in_code
    with zero drift when strict_types is inactive so unannotated repos do not fail extraction."""
    files = {
        "m.py": (
            "# node: f  [R-1]\n"
            "def f(x) -> int:\n"
            "    return x\n"
        ),
    }
    graph = (
        "f\n"
        "req: R-1\n"
        "in: int x\n"
        "out: int r\n"
        "module: m.py\n"
        "examples: (T1) 1 -> 1\n"
    )
    findings, _ = _diff_for(files, graph)
    kinds = [f["kind"] for f in findings]
    assert "info_input_untyped_in_code" in kinds
    assert "input_untyped_in_code" not in kinds
    assert _drift(findings) == []


def test_unannotated_param_cli_exits_zero_default(tmp_path):
    """R-CW340-013 (T-37): Both direct marked-repo CLI and --clone-temp CLI must exit 0
    when the only type gap is an unannotated Python parameter in default non-strict mode."""
    repo_marked = tmp_path / "repo_marked"
    _write_tree(
        repo_marked,
        {
            "m.py": (
                "# node: f  [R-1]\n"
                "def f(x) -> int:\n"
                "    return x\n"
            ),
        },
    )
    repo_clean = tmp_path / "repo_clean"
    _write_tree(
        repo_clean,
        {
            "m.py": (
                "def f(x) -> int:\n"
                "    return x\n"
            ),
        },
    )
    graph_file = tmp_path / "graph.md"
    graph_file.write_text(
        _graph_md(
            "f\nreq: R-1\nin: int x\nout: int r\nmodule: m.py\nexamples: (T1) 1 -> 1\n"
        ),
        encoding="utf-8",
    )

    out_direct = tmp_path / "out_direct"
    proc_direct = _run_cli(
        ["--repo", str(repo_marked), "--graph", str(graph_file), "--out", str(out_direct)]
    )
    assert proc_direct.returncode == 0, proc_direct.stderr
    data_direct = json.loads((out_direct / "extract.json").read_text(encoding="utf-8"))
    assert [f["kind"] for f in data_direct["findings"]] == ["info_input_untyped_in_code"]

    out_clone = tmp_path / "out_clone"
    proc_clone = _run_cli(
        [
            "--repo",
            str(repo_clean),
            "--clone-temp",
            "--graph",
            str(graph_file),
            "--out",
            str(out_clone),
        ]
    )
    assert proc_clone.returncode == 0, proc_clone.stderr
    data_clone = json.loads((out_clone / "extract.json").read_text(encoding="utf-8"))
    assert [f["kind"] for f in data_clone["findings"]] == ["info_input_untyped_in_code"]


# =============================================================================
# R-CW340-014: Six output cases (valid non-ctor, ctor exempt, untyped, malformed)
# =============================================================================


def test_unannotated_return_valid_graph_output_is_info():
    """R-CW340-014 (T-26): Unannotated non-constructor defs with valid graph outputs
    emit info_output_untyped_in_code and zero drift under default non-strict mode."""
    for out_spec in (
        "int r",
        "None",
        "tuple[int, str]",
        "tuple[()]",
        "tuple(int a, str b)",
        "tuple[int, str]? pair",
    ):
        files = {
            "m.py": (
                "# node: f  [R-1]\n"
                "def f(x: int):\n"
                "    return x\n"
            ),
        }
        graph = (
            "f\n"
            "req: R-1\n"
            "in: int x\n"
            f"out: {out_spec}\n"
            "module: m.py\n"
            "examples: (T1) 1 -> 1\n"
        )
        findings, _ = _diff_for(files, graph)
        kinds = [f["kind"] for f in findings]
        assert "info_output_untyped_in_code" in kinds, f"expected info for valid out: {out_spec!r}, got {findings}"
        assert _drift(findings) == [], f"unexpected drift for valid out: {out_spec!r}: {findings}"


def test_init_constructor_valid_output_exempt_even_strict():
    """R-CW340-014 (T-30): __init__ constructors have no meaningful Python return type
    annotation beyond None, so valid class outputs stay exempt from unannotated-return
    findings even when strict_types=True, while a wrong class name still blocks."""
    files = {
        "box.py": (
            "class Box:\n"
            "    # node: Box.__init__  [R-1]\n"
            "    def __init__(self):\n"
            "        pass\n"
        ),
    }
    valid_graph = (
        "Box.__init__\n"
        "req: R-1\n"
        "in: Box self\n"
        "out: Box box\n"
        "module: box.py\n"
        "examples: (T1) Box() -> Box\n"
    )
    for strict_kwargs in ({}, {"strict_types": True}):
        findings, _ = _diff_for(files, valid_graph, **strict_kwargs)
        kinds = [f["kind"] for f in findings]
        assert "info_output_untyped_in_code" not in kinds
        assert "output_untyped_in_code" not in kinds
        assert findings == [], f"expected zero findings for {strict_kwargs}, got {findings}"

    wrong_graph = (
        "Box.__init__\n"
        "req: R-1\n"
        "in: Box self\n"
        "out: Other box\n"
        "module: box.py\n"
        "examples: (T1) Box() -> Other\n"
    )
    bad_findings, _ = _diff_for(files, wrong_graph)
    assert any(f["kind"] == "output_type_mismatch" for f in bad_findings)


def test_non_constructor_missing_or_untyped_graph_output_blocks():
    """R-CW340-014 (T-29): A non-constructor node with a missing or untyped `out:` must
    always emit blocking output_untyped_in_graph, never downgraded to info on unannotated code."""
    for code_src in (
        "# node: f  [R-1]\ndef f(x: int):\n    return x\n",
        "# node: f  [R-1]\ndef f(x: int) -> int:\n    return x\n",
    ):
        for out_line in ("", "out: res\n"):
            graph = (
                "f\n"
                "req: R-1\n"
                "in: int x\n"
                f"{out_line}"
                "module: m.py\n"
                "examples: (T1) 1 -> 1\n"
            )
            findings, _ = _diff_for({"m.py": code_src}, graph)
            kinds = [f["kind"] for f in findings]
            assert "output_untyped_in_graph" in kinds, (
                f"expected output_untyped_in_graph for code={code_src!r}, out={out_line!r}; got {findings}"
            )
            assert "info_output_untyped_in_code" not in kinds


def test_init_missing_or_untyped_graph_output_blocks():
    """R-CW340-014 (T-29): A constructor node (__init__) with missing or untyped `out:`
    must emit blocking output_untyped_in_graph rather than silently passing via the __init__ branch."""
    files = {
        "box.py": (
            "class Box:\n"
            "    # node: Box.__init__  [R-1]\n"
            "    def __init__(self):\n"
            "        pass\n"
        ),
    }
    for out_line in ("", "out: box\n"):
        for strict_kwargs in ({}, {"strict_types": True}):
            graph = (
                "Box.__init__\n"
                "req: R-1\n"
                "in: Box self\n"
                f"{out_line}"
                "module: box.py\n"
                "examples: (T1) Box() -> Box\n"
            )
            findings, _ = _diff_for(files, graph, **strict_kwargs)
            kinds = [f["kind"] for f in findings]
            assert "output_untyped_in_graph" in kinds, (
                f"expected output_untyped_in_graph for __init__ out={out_line!r}, {strict_kwargs}; got {findings}"
            )
            assert "info_output_untyped_in_code" not in kinds


def test_unannotated_return_unbalanced_graph_output_blocks():
    """R-CW340-014 (T-28): Unbalanced brackets in `out:` on an unannotated function must emit
    blocking output_type_mismatch even with strict_types=False (never downgraded to info)."""
    files = {
        "m.py": (
            "# node: f  [R-1]\n"
            "def f():\n"
            "    return (1, 'a')\n"
        ),
    }
    for bad_out in ("tuple[int, str", "dict[str, int"):
        graph = (
            "f\n"
            "req: R-1\n"
            "in: (none)\n"
            f"out: {bad_out}\n"
            "module: m.py\n"
            "examples: (T1) () -> (1, 'a')\n"
        )
        findings, _ = _diff_for(files, graph)
        kinds = [f["kind"] for f in findings]
        assert "output_type_mismatch" in kinds, f"expected output_type_mismatch for {bad_out!r}; got {findings}"
        assert "info_output_untyped_in_code" not in kinds


@pytest.mark.parametrize(
    "bad_out",
    [
        "tuple[]",
        "Tuple[]",
        "tuple[int a, str b] pair",
        "tuple(int a, str b) (note)",
        "tuple[int, str]??",
        "tuple[int, str] None",
        "tuple[, int] r",
        "tuple[int,, str] r",
        "tuple[int, ] r",
        "tuple[int a b, str c]",
        "int a b",
        "result: int",
        "int || str r",
        "int | | str r",
        "int, str r",
        "dict[str, ] r",
        "list[, int] r",
        "(Callable) A-> f",
        "list[int] junk extra",
        "int |",
        "Optional[] res",
    ],
)
def test_unannotated_return_balanced_malformed_outputs_block(bad_out):
    """R-CW340-014 (T-28): Balanced malformed outputs (including comma-empty tuples,
    empty non-tuple generics, empty union arms, bad names, and trailing garbage) must emit
    blocking output_type_mismatch on unannotated defs even with strict_types=False."""
    files = {
        "m.py": (
            "# node: f  [R-1]\n"
            "def f():\n"
            "    return (1, 'a')\n"
        ),
    }
    graph = (
        "f\n"
        "req: R-1\n"
        "in: (none)\n"
        f"out: {bad_out}\n"
        "module: m.py\n"
        "examples: (T1) () -> (1, 'a')\n"
    )
    findings, _ = _diff_for(files, graph)
    kinds = [f["kind"] for f in findings]
    assert "output_type_mismatch" in kinds, f"expected blocking output_type_mismatch for {bad_out!r}; got {findings}"
    assert "info_output_untyped_in_code" not in kinds


def test_union_starting_with_tuple_accepted_as_valid():
    """R-CW340-014 (F-12): Valid Python 3.10+ union `tuple[int, str] | int` is accepted
    rather than falsely rejected as malformed."""
    files = {
        "m.py": (
            "# node: f  [R-1]\n"
            "def f() -> tuple[int, str] | int:\n"
            "    return 1\n"
        ),
    }
    for out_spec in ("tuple[int, str] | int", "tuple[int, str] | int res"):
        graph = (
            "f\n"
            "req: R-1\n"
            "in: (none)\n"
            f"out: {out_spec}\n"
            "module: m.py\n"
            "examples: (T1) () -> 1\n"
        )
        findings, _ = _diff_for(files, graph)
        assert findings == [], f"valid union {out_spec!r} produced unexpected findings: {findings}"


# =============================================================================
# R-CW340-015: --strict-types / strict_types=True promotes unannotated code to drift
# =============================================================================


def test_strict_types_diff_blocks_unannotated_param_and_return():
    """R-CW340-015 (T-27): diff(..., strict_types=True) must emit blocking
    input_untyped_in_code and output_untyped_in_code instead of info findings."""
    files = {
        "m.py": (
            "# node: f  [R-1]\n"
            "def f(x):\n"
            "    return x\n"
        ),
    }
    graph = (
        "f\n"
        "req: R-1\n"
        "in: int x\n"
        "out: int r\n"
        "module: m.py\n"
        "examples: (T1) 1 -> 1\n"
    )
    findings, _ = _diff_for(files, graph, strict_types=True)
    kinds = {f["kind"] for f in findings}
    assert "input_untyped_in_code" in kinds
    assert "output_untyped_in_code" in kinds
    assert "info_input_untyped_in_code" not in kinds
    assert "info_output_untyped_in_code" not in kinds
    assert len(_drift(findings)) == 2


def test_strict_types_cli_exits_one_for_param_and_return(tmp_path):
    """R-CW340-015 (T-38): CLI --strict-types must exit 1 and emit blocking drift for
    both unannotated parameters and unannotated non-constructor returns."""
    cases = [
        ("param_only", "def f(x) -> int:\n    return x\n", "input_untyped_in_code"),
        ("return_only", "def f(x: int):\n    return x\n", "output_untyped_in_code"),
    ]
    graph_file = tmp_path / "graph.md"
    graph_file.write_text(
        _graph_md("f\nreq: R-1\nin: int x\nout: int r\nmodule: m.py\nexamples: (T1) 1 -> 1\n"),
        encoding="utf-8",
    )
    for label, src, expected_kind in cases:
        repo = tmp_path / f"repo_{label}"
        _write_tree(repo, {"m.py": src})
        out_dir = tmp_path / f"out_{label}"
        proc = _run_cli(
            [
                "--repo",
                str(repo),
                "--clone-temp",
                "--strict-types",
                "--graph",
                str(graph_file),
                "--out",
                str(out_dir),
            ]
        )
        assert proc.returncode == 1, f"{label}: expected exit 1, got {proc.returncode}: {proc.stderr}"
        data = json.loads((out_dir / "extract.json").read_text(encoding="utf-8"))
        kinds = [f["kind"] for f in data["findings"]]
        assert expected_kind in kinds, f"{label}: expected {expected_kind}, got {data['findings']}"


# =============================================================================
# R-CW340-016: Import-scoped call and value-reference resolution (9/9 call forms)
# =============================================================================


def test_resolve_bare_same_file_nested_and_unimported():
    """R-CW340-016 (T-18): Bare calls resolve nested defs and same-file functions,
    and return [] when the callee is defined only in an unimported module."""
    parsed = _parse_mem(
        {
            "a.py": (
                "def local_fn():\n"
                "    pass\n"
                "def caller():\n"
                "    def inner():\n"
                "        pass\n"
                "    inner()\n"
                "    local_fn()\n"
                "    helper()\n"
            ),
            "other.py": "def helper():\n    pass\n",
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["a.py::caller"]

    assert cw.resolve(
        _find_call(info["fn"], "inner()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["a.py::caller.<locals>.inner"]
    assert cw.resolve(
        _find_call(info["fn"], "local_fn()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["a.py::local_fn"]
    assert cw.resolve(
        _find_call(info["fn"], "helper()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == []


def test_resolve_same_file_class_constructor():
    """R-CW340-016: Calling a class defined in the same module resolves to that class's
    __init__ without matching identically named classes in other modules."""
    parsed = _parse_mem(
        {
            "a.py": (
                "class Box:\n"
                "    def __init__(self):\n"
                "        pass\n"
                "def make():\n"
                "    return Box()\n"
            ),
            "b.py": (
                "class Box:\n"
                "    def __init__(self):\n"
                "        pass\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["a.py::make"]
    assert cw.resolve(
        _find_call(info["fn"], "Box()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["a.py::Box.__init__"]


def test_resolve_imported_class_constructor():
    """R-CW340-016 (T-11): Calling an imported class constructor (direct or aliased)
    resolves to the imported module's Class.__init__."""
    parsed = _parse_mem(
        {
            "pkg/__init__.py": "",
            "pkg/impl.py": (
                "class Store:\n"
                "    def __init__(self):\n"
                "        pass\n"
            ),
            "other.py": (
                "class Store:\n"
                "    def __init__(self):\n"
                "        pass\n"
            ),
            "app.py": (
                "from pkg.impl import Store\n"
                "from pkg.impl import Store as AliasStore\n"
                "def run():\n"
                "    Store()\n"
                "    AliasStore()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["app.py::run"]
    assert cw.resolve(
        _find_call(info["fn"], "Store()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::Store.__init__"]
    assert cw.resolve(
        _find_call(info["fn"], "AliasStore()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::Store.__init__"]


def test_resolve_module_qualified_constructor_and_classmethods():
    """R-CW340-016 (T-11, T-12): Module-qualified constructors (`impl.Store()`) and
    classmethods (`Store.build()` and `impl.Store.build()`) resolve to the imported class."""
    parsed = _parse_mem(
        {
            "pkg/__init__.py": "",
            "pkg/impl.py": (
                "class Store:\n"
                "    def __init__(self):\n"
                "        pass\n"
                "    @classmethod\n"
                "    def build(cls):\n"
                "        return cls()\n"
            ),
            "other.py": (
                "class Store:\n"
                "    def __init__(self):\n"
                "        pass\n"
                "    @classmethod\n"
                "    def build(cls):\n"
                "        return cls()\n"
            ),
            "app.py": (
                "from pkg import impl\n"
                "from pkg.impl import Store\n"
                "def run():\n"
                "    impl.Store()\n"
                "    Store.build()\n"
                "    impl.Store.build()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["app.py::run"]

    assert cw.resolve(
        _find_call(info["fn"], "impl.Store()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::Store.__init__"]
    assert cw.resolve(
        _find_call(info["fn"], "Store.build()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::Store.build"]
    assert cw.resolve(
        _find_call(info["fn"], "impl.Store.build()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::Store.build"]


def test_index_imports_and_resolve_modules_submodules_siblings_relative():
    """R-CW340-016 (T-02, T-03, T-04, T-08): index_imports and resolve handle module aliases,
    sibling preference over same-stem modules in other folders, relative imports, submodule
    imports (absolute and relative), and star imports purely from in-memory `parsed` keys."""
    parsed = _parse_mem(
        {
            "tools/a.py": "def parse_text(s):\n    return s\n",
            "other/a.py": "def parse_text(s):\n    return s\n",
            "tools/b.py": (
                "import a as cw\n"
                "def run(s):\n"
                "    return cw.parse_text(s)\n"
            ),
            "pkg/__init__.py": "",
            "pkg/a.py": "def fn():\n    pass\n",
            "pkg/impl.py": "def run():\n    pass\n",
            "pkg/sub/__init__.py": "",
            "pkg/sub/b.py": (
                "from ..a import fn\n"
                "def go():\n"
                "    fn()\n"
            ),
            "pkg/rel.py": (
                "from . import impl\n"
                "def go():\n"
                "    impl.run()\n"
            ),
            "util.py": "def star_helper():\n    pass\n",
            "app.py": (
                "from pkg import impl\n"
                "from util import *\n"
                "def go():\n"
                "    impl.run()\n"
                "    star_helper()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)

    # T-02: sibling preference
    assert imports["tools/b.py"]["modules"]["cw"] == ["tools/a.py"]
    # T-03: parent relative symbol import
    assert imports["pkg/sub/b.py"]["symbols"]["fn"] == [("pkg/a.py", "fn")]
    # T-04: submodule binding for both absolute and relative `from ... import impl`
    assert imports["app.py"]["modules"]["impl"] == ["pkg/impl.py"]
    assert imports["pkg/rel.py"]["modules"]["impl"] == ["pkg/impl.py"]

    # T-08 & call resolution across each import style
    tb = defs["tools/b.py::run"]
    assert cw.resolve(
        _find_call(tb["fn"], "cw.parse_text(s)"), tb, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["tools/a.py::parse_text"]

    sb = defs["pkg/sub/b.py::go"]
    assert cw.resolve(
        _find_call(sb["fn"], "fn()"), sb, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/a.py::fn"]

    rel = defs["pkg/rel.py::go"]
    assert cw.resolve(
        _find_call(rel["fn"], "impl.run()"), rel, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::run"]

    app = defs["app.py::go"]
    assert cw.resolve(
        _find_call(app["fn"], "impl.run()"), app, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::run"]
    assert cw.resolve(
        _find_call(app["fn"], "star_helper()"), app, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["util.py::star_helper"]


def test_resolve_dotted_package_attribute_call():
    """R-CW340-016 (T-09): Dotted attribute call `pkg.mod.run()` resolves to `pkg/mod.py::run`
    when the module imports `pkg.mod` without colliding with an unimported `other/mod.py`."""
    parsed = _parse_mem(
        {
            "pkg/__init__.py": "",
            "pkg/mod.py": "def run():\n    pass\n",
            "other/mod.py": "def run():\n    pass\n",
            "app.py": (
                "import pkg.mod\n"
                "def caller():\n"
                "    pkg.mod.run()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["app.py::caller"]
    assert cw.resolve(
        _find_call(info["fn"], "pkg.mod.run()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/mod.py::run"]


def test_resolve_package_reexport_and_cycle_guard():
    """R-CW340-016 (T-10): `from pkg import fn` follows `pkg/__init__.py` re-exports
    (both functions and classes), and cyclic `__init__.py` re-exports terminate cleanly
    with [] instead of raising RecursionError."""
    parsed = _parse_mem(
        {
            "pkg/__init__.py": "from .impl import fn, Box\n",
            "pkg/impl.py": (
                "def fn():\n"
                "    pass\n"
                "class Box:\n"
                "    def __init__(self):\n"
                "        pass\n"
            ),
            "cyc_a/__init__.py": "from cyc_b import ghost\n",
            "cyc_b/__init__.py": "from cyc_a import ghost\n",
            "app.py": (
                "from pkg import fn, Box\n"
                "from cyc_a import ghost\n"
                "def caller():\n"
                "    fn()\n"
                "    Box()\n"
                "    ghost()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["app.py::caller"]

    assert cw.resolve(
        _find_call(info["fn"], "fn()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::fn"]
    assert cw.resolve(
        _find_call(info["fn"], "Box()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["pkg/impl.py::Box.__init__"]
    assert cw.resolve(
        _find_call(info["fn"], "ghost()"), info, top_funcs, classes, {}, defs=defs, imports=imports
    ) == []
    assert cw.resolve_ref(
        "ghost", info, top_funcs, defs=defs, imports=imports, classes=classes
    ) == []


def test_resolve_ref_function_and_class_value_refs():
    """R-CW340-016 (T-20, T-21, T-22, T-23): resolve_ref resolves same-file functions,
    imported functions, and imported classes passed as values (e.g. pool.map(Box, paths) ->
    box.py::Box.__init__), while returning [] for unimported modules and lifting class refs."""
    parsed = _parse_mem(
        {
            "util.py": (
                "# node: helper  [R-1]\n"
                "def helper():\n"
                "    pass\n"
            ),
            "box.py": (
                "class Box:\n"
                "    # node: Box.__init__  [R-2]\n"
                "    def __init__(self, p):\n"
                "        self.p = p\n"
            ),
            "unimported.py": "def secret():\n    pass\n",
            "m.py": (
                "from util import helper\n"
                "from box import Box\n"
                "def run_flow():\n"
                "    pass\n"
                "# node: driver  [R-3]\n"
                "def driver(pool, paths):\n"
                "    f = run_flow\n"
                "    g = helper\n"
                "    pool.map(Box, paths)\n"
                "    return f, g\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["m.py::driver"]

    # T-20: same-file function ref
    assert cw.resolve_ref(
        "run_flow", info, top_funcs, defs=defs, imports=imports, classes=classes
    ) == ["m.py::run_flow"]
    # T-21: imported function ref
    assert cw.resolve_ref(
        "helper", info, top_funcs, defs=defs, imports=imports, classes=classes
    ) == ["util.py::helper"]
    # T-22: imported class ref -> Box.__init__
    assert cw.resolve_ref(
        "Box", info, top_funcs, defs=defs, imports=imports, classes=classes
    ) == ["box.py::Box.__init__"]
    # T-23: unimported function ref -> []
    assert cw.resolve_ref(
        "secret", info, top_funcs, defs=defs, imports=imports, classes=classes
    ) == []

    # Verify lift_calls lifts the class value ref pool.map(Box, paths)
    marks = cw.extract_marks(parsed)
    lifted, _, _ = cw.lift_calls(parsed, marks)
    assert ("driver", "Box.__init__") in lifted
    assert any("(ref)" in site for site in lifted[("driver", "Box.__init__")])
    assert ("driver", "helper") in lifted


def test_resolve_shadowing_skip_tests_and_lift_calls_unambiguous():
    """R-CW340-016 (T-07, T-17, T-24, F-13, F-14, F-18, F-20, F-22): Parameter, *args,
    **kwargs, local-assignment, and except-as shadowing hide imported aliases and outer
    nested defs; comprehension targets do not shadow outer calls (while walrus targets do);
    global declarations do not shadow module globals; same-file defs beat function-local
    external imports; dual repo/external fallbacks keep the repo module; package-internal
    and cross-dir stdlib imports stay external; nested closures are excluded from
    marked_methods; module-qualified value refs lift cleanly."""
    parsed = _parse_mem(
        {
            "a.py": "def parse_text(s):\n    return s\n",
            "tests/json.py": "def loads(s):\n    return s\n",
            "scripts/json.py": "# node: loads  [R-9]\ndef loads(s):\n    return s\n",
            "pkg/__init__.py": "",
            "pkg/logging.py": "# node: getLogger  [R-10]\ndef getLogger(name):\n    return name\n",
            "pkg/x.py": (
                "import logging\n"
                "# node: use_log  [R-11]\n"
                "def use_log():\n"
                "    logging.getLogger('x')\n"
            ),
            "app/main.py": (
                "import json\n"
                "# node: use_app_json  [R-12]\n"
                "def use_app_json(s):\n"
                "    json.loads(s)\n"
            ),
            "shadow.py": (
                "import a as cw\n"
                "import json\n"
                "def by_param(cw):\n"
                "    cw.parse_text('x')\n"
                "def by_vararg(*cw):\n"
                "    cw.parse_text('x')\n"
                "def by_kwarg(**cw):\n"
                "    cw.parse_text('x')\n"
                "def by_assign():\n"
                "    cw = object()\n"
                "    cw.parse_text('x')\n"
                "def by_except():\n"
                "    try:\n"
                "        pass\n"
                "    except Exception as cw:\n"
                "        cw.parse_text('x')\n"
                "def comp_no_shadow(items):\n"
                "    _ = [cw for cw in items]\n"
                "    cw.parse_text('x')\n"
                "def walrus_shadows(items):\n"
                "    _ = [cw := item for item in items]\n"
                "    cw.parse_text('x')\n"
                "def outer_nested():\n"
                "    def inner():\n"
                "        pass\n"
                "    def sib(inner):\n"
                "        inner()\n"
                "    return sib\n"
                "def use_json(s):\n"
                "    json.loads(s)\n"
            ),
            "dual.py": (
                "try:\n"
                "    import a as helper\n"
                "except ImportError:\n"
                "    import external_fallback as helper\n"
                "def loads(x):\n"
                "    return x\n"
                "def local_ext():\n"
                "    from json import loads\n"
                "    return loads\n"
                "def call_both(x):\n"
                "    helper.parse_text(x)\n"
                "    loads(x)\n"
            ),
            "closures.py": (
                "def outer():\n"
                "    # node: outer.<locals>.run  [R-13]\n"
                "    def run():\n"
                "        pass\n"
                "    return run\n"
            ),
            "b.py": (
                "# node: run  [R-1]\n"
                "def run():\n"
                "    pass\n"
            ),
            "c.py": (
                "# node: run  [R-2]\n"
                "def run():\n"
                "    pass\n"
            ),
            "entry.py": (
                "import b\n"
                "# node: caller  [R-3]\n"
                "def caller(pool, xs):\n"
                "    b.run()\n"
                "    pool.map(b.run, xs)\n"
                "# node: unknown_caller  [R-14]\n"
                "def unknown_caller(job):\n"
                "    job.run()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed, skip_tests=True)
    imports = cw.index_imports(parsed, skip_tests=True)

    # T-07: tests/json.py ignored -> json stays external
    assert "json" in imports["shadow.py"]["external_modules"]
    assert "json" not in imports["shadow.py"]["modules"]
    use_json = defs["shadow.py::use_json"]
    assert cw.resolve(
        _find_call(use_json["fn"], "json.loads(s)"),
        use_json,
        top_funcs,
        classes,
        {},
        defs=defs,
        imports=imports,
    ) == []

    # F-13: pkg/x.py `import logging` and app/main.py `import json` stay external
    assert "logging" in imports["pkg/x.py"]["external_modules"]
    assert "logging" not in imports["pkg/x.py"]["modules"]
    assert "json" in imports["app/main.py"]["external_modules"]
    assert "json" not in imports["app/main.py"]["modules"]

    # T-17 + F-14: param, *args, **kwargs, assign, except-as, and walrus shadow; comprehension does not
    for fn_name in ("by_param", "by_vararg", "by_kwarg", "by_assign", "by_except", "walrus_shadows"):
        info = defs[f"shadow.py::{fn_name}"]
        targets = cw.resolve(
            _find_call(info["fn"], "cw.parse_text('x')"),
            info,
            top_funcs,
            classes,
            {},
            defs=defs,
            imports=imports,
        )
        assert "a.py::parse_text" not in targets
        assert targets == [], f"{fn_name} should shadow `cw`, got {targets}"

    comp_info = defs["shadow.py::comp_no_shadow"]
    assert cw.resolve(
        _find_call(comp_info["fn"], "cw.parse_text('x')"),
        comp_info,
        top_funcs,
        classes,
        {},
        defs=defs,
        imports=imports,
    ) == ["a.py::parse_text"]

    sib_info = defs["shadow.py::outer_nested.<locals>.sib"]
    assert cw.resolve(
        _find_call(sib_info["fn"], "inner()"),
        sib_info,
        top_funcs,
        classes,
        {},
        defs=defs,
        imports=imports,
    ) == []

    # F-20 & F-14: dual repo/external alias keeps repo module; same-file def beats local ext import
    dual_info = defs["dual.py::call_both"]
    assert cw.resolve(
        _find_call(dual_info["fn"], "helper.parse_text(x)"),
        dual_info,
        top_funcs,
        classes,
        {},
        defs=defs,
        imports=imports,
    ) == ["a.py::parse_text"]
    assert cw.resolve(
        _find_call(dual_info["fn"], "loads(x)"),
        dual_info,
        top_funcs,
        classes,
        {},
        defs=defs,
        imports=imports,
    ) == ["dual.py::loads"]

    # T-24, F-13, F-18, F-22: lift_calls resolves b.run() & (ref) b.run with ambiguous == 0,
    # never lifts stdlib logging/json to repo files, and never resolves nested closure as marked method
    marks = cw.extract_marks(parsed)
    lifted, _, ambiguous = cw.lift_calls(parsed, marks)
    assert ambiguous == 0
    assert ("caller", "b.py:run") in lifted
    assert any("(ref)" in s for s in lifted[("caller", "b.py:run")])
    assert ("caller", "c.py:run") not in lifted
    assert ("use_log", "getLogger") not in lifted
    assert ("use_app_json", "loads") not in lifted
    assert ("unknown_caller", "outer.<locals>.run") not in lifted


# =============================================================================
# R-CW340-017: External receivers, known module missing attr, unknown instance fallback
# =============================================================================


def test_resolve_external_module_attribute_returns_empty():
    """R-CW340-017 (T-05, T-13, T-25): Calling an attribute on an externally imported
    module (`re.match`) returns [] and zero lifted edges even when a repo module defines
    a marked function or method with the same name."""
    parsed = _parse_mem(
        {
            "c.py": (
                "# node: match  [R-1]\n"
                "def match(p, s):\n"
                "    return True\n"
                "class Matcher:\n"
                "    # node: Matcher.match  [R-2]\n"
                "    def match(self, p, s):\n"
                "        return True\n"
            ),
            "a.py": (
                "import re\n"
                "# node: scan  [R-3]\n"
                "def scan(p, s):\n"
                "    return re.match(p, s)\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    assert "re" in imports["a.py"]["external_modules"]

    info = defs["a.py::scan"]
    marked_methods = {"match": ["c.py::Matcher.match"]}
    assert cw.resolve(
        _find_call(info["fn"], "re.match(p, s)"),
        info,
        top_funcs,
        classes,
        marked_methods,
        defs=defs,
        imports=imports,
    ) == []

    marks = cw.extract_marks(parsed)
    lifted, _, _ = cw.lift_calls(parsed, marks)
    assert ("scan", "match") not in lifted
    assert ("scan", "Matcher.match") not in lifted


def test_resolve_external_symbol_attribute_returns_empty():
    """R-CW340-017 (T-05, T-13): Calling an attribute on an externally imported symbol
    (`from pathlib import Path; Path.cwd()`) returns [] even if a repo file defines `cwd`."""
    parsed = _parse_mem(
        {
            "other.py": (
                "def cwd():\n"
                "    pass\n"
                "class Fs:\n"
                "    def cwd(self):\n"
                "        pass\n"
            ),
            "pkg/b.py": (
                "from pathlib import Path\n"
                "def where():\n"
                "    return Path.cwd()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    assert "Path" in imports["pkg/b.py"]["external_symbols"]

    info = defs["pkg/b.py::where"]
    marked_methods = {"cwd": ["other.py::Fs.cwd"]}
    assert cw.resolve(
        _find_call(info["fn"], "Path.cwd()"),
        info,
        top_funcs,
        classes,
        marked_methods,
        defs=defs,
        imports=imports,
    ) == []


def test_resolve_dotted_external_chain_returns_empty():
    """R-CW340-017 (T-05, T-13): Calling an attribute on a dotted external module chain
    (`import os.path; os.path.join(a, b)` and `import os; os.path.join(a, b)`) returns []."""
    parsed = _parse_mem(
        {
            "other.py": (
                "def join(a, b):\n"
                "    return a + b\n"
                "class Str:\n"
                "    def join(self, xs):\n"
                "        return ''\n"
            ),
            "pkg/b.py": (
                "import os.path\n"
                "def combine_dotted(a, b):\n"
                "    return os.path.join(a, b)\n"
            ),
            "pkg/c.py": (
                "import os\n"
                "def combine_root(a, b):\n"
                "    return os.path.join(a, b)\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    assert "os.path" in imports["pkg/b.py"]["external_modules"]

    marked_methods = {"join": ["other.py::Str.join"]}
    for did in ("pkg/b.py::combine_dotted", "pkg/c.py::combine_root"):
        info = defs[did]
        assert cw.resolve(
            _find_call(info["fn"], "os.path.join(a, b)"),
            info,
            top_funcs,
            classes,
            marked_methods,
            defs=defs,
            imports=imports,
        ) == [], f"dotted external call in {did} must return []"


def test_resolve_known_repo_module_missing_attr_no_fallback():
    """R-CW340-017 (T-14): When a receiver is a known imported repository module that
    lacks the called attribute (`cw.nonexistent()`), resolve returns [] and must NOT
    fall back to marked_methods or top_funcs in other modules."""
    parsed = _parse_mem(
        {
            "a.py": "def parse_text(s):\n    return s\n",
            "other.py": (
                "def nonexistent():\n"
                "    pass\n"
                "class Store:\n"
                "    def nonexistent(self):\n"
                "        pass\n"
            ),
            "b.py": (
                "import a as cw\n"
                "def run():\n"
                "    cw.nonexistent()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    info = defs["b.py::run"]
    marked_methods = {"nonexistent": ["other.py::Store.nonexistent"]}
    assert cw.resolve(
        _find_call(info["fn"], "cw.nonexistent()"),
        info,
        top_funcs,
        classes,
        marked_methods,
        defs=defs,
        imports=imports,
    ) == []


def test_resolve_unknown_instance_marked_methods_only():
    """R-CW340-017 (T-15, T-16): Unknown instance calls (`parser.parse_args()`, `store.load()`)
    must never fall back to top_funcs, and when falling back to marked_methods must prefer
    same-file or imported modules over unimported modules."""
    parsed = _parse_mem(
        {
            "cli.py": (
                "# node: parse_args  [R-1]\n"
                "def parse_args():\n"
                "    pass\n"
            ),
            "a.py": (
                "class Store:\n"
                "    # node: Store.load  [R-2]\n"
                "    def load(self):\n"
                "        pass\n"
            ),
            "b.py": (
                "class Store:\n"
                "    # node: Store.load  [R-3]\n"
                "    def load(self):\n"
                "        pass\n"
            ),
            "app.py": (
                "import a\n"
                "# node: use  [R-4]\n"
                "def use(parser, store):\n"
                "    parser.parse_args()\n"
                "    store.load()\n"
            ),
            "local.py": (
                "class Cache:\n"
                "    # node: Cache.load  [R-5]\n"
                "    def load(self):\n"
                "        pass\n"
                "def use_local(obj):\n"
                "    obj.load()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)
    marked_methods = {
        "load": ["a.py::Store.load", "b.py::Store.load", "local.py::Cache.load"],
    }

    app_info = defs["app.py::use"]
    # T-15: never fall back to top_funcs for unknown instance
    assert cw.resolve(
        _find_call(app_info["fn"], "parser.parse_args()"),
        app_info,
        top_funcs,
        classes,
        marked_methods,
        defs=defs,
        imports=imports,
    ) == []
    # T-16: prefer imported file's marked method over unimported files
    assert cw.resolve(
        _find_call(app_info["fn"], "store.load()"),
        app_info,
        top_funcs,
        classes,
        marked_methods,
        defs=defs,
        imports=imports,
    ) == ["a.py::Store.load"]
    # Same-file marked method preferred over unimported files
    local_info = defs["local.py::use_local"]
    assert cw.resolve(
        _find_call(local_info["fn"], "obj.load()"),
        local_info,
        top_funcs,
        classes,
        marked_methods,
        defs=defs,
        imports=imports,
    ) == ["local.py::Cache.load"]


# =============================================================================
# R-CW340-018: Escaping relative imports dropped without negative-slice wrapping
# =============================================================================


def test_escaping_relative_import_dropped_no_negative_slice_wrap():
    """R-CW340-018 (T-06): Relative imports climbing above the repo root (base_depth < 0)
    must be silently dropped without raising or wrapping Python negative slice indices onto
    unrelated repo modules like `pkg/outside.py` or root `y.py`."""
    parsed = _parse_mem(
        {
            "outside.py": "def x():\n    pass\n",
            "pkg/outside.py": "def x():\n    pass\n",
            "y.py": "def z():\n    pass\n",
            "pkg/sub/b.py": (
                "from ....outside import x\n"
                "def caller():\n"
                "    x()\n"
            ),
            "pkg/c.py": (
                "from ... import y\n"
                "def caller():\n"
                "    y.z()\n"
            ),
            "pkg/d.py": (
                "from .. import y\n"
                "def caller():\n"
                "    y.z()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)
    imports = cw.index_imports(parsed)

    imp_b = imports["pkg/sub/b.py"]
    assert "x" not in imp_b["symbols"]
    assert "outside" not in imp_b["modules"]
    assert "pkg/outside.py" not in imp_b["imported_files"]
    assert "outside.py" not in imp_b["imported_files"]
    info_b = defs["pkg/sub/b.py::caller"]
    assert cw.resolve(
        _find_call(info_b["fn"], "x()"), info_b, top_funcs, classes, {}, defs=defs, imports=imports
    ) == []

    for mod_key in ("pkg/c.py", "pkg/d.py"):
        imp_mod = imports[mod_key]
        assert "y" not in imp_mod["modules"]
        assert "y.py" not in imp_mod["imported_files"]
        info_mod = defs[f"{mod_key}::caller"]
        assert cw.resolve(
            _find_call(info_mod["fn"], "y.z()"), info_mod, top_funcs, classes, {}, defs=defs, imports=imports
        ) == []


# =============================================================================
# R-CW340-019: --clone-temp (6/6 invariants)
# =============================================================================


def test_clone_temp_isolated_subprocess_exits_zero(tmp_path):
    """R-CW340-019 (T-37): Running `python -I -B tools/codewire_extract.py --clone-temp`
    under isolated mode lazily loads codewire_marks without ImportError and exits 0."""
    repo = tmp_path / "clean_repo"
    _write_tree(
        repo,
        {
            "pkg/__init__.py": "",
            "pkg/a.py": "def add(x, y):\n    return x + y\n",
            "pkg/b.py": "from pkg import a\ndef run(x):\n    return a.add(x, 1)\n",
        },
    )
    graph = tmp_path / "graph.md"
    graph.write_text(
        _graph_md(
            "add\nreq: R-1\nin: int x; int y\nout: int s\nmodule: pkg/a.py\nexamples: (T1) 1, 2 -> 3\n\n"
            "run\nreq: R-2\nin: int x\nout: int r\nmodule: pkg/b.py\nexamples: (T2) 1 -> 2\n"
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    proc = _run_cli(
        ["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)],
        isolated=True,
    )
    assert proc.returncode == 0, f"stderr:\n{proc.stderr}\nstdout:\n{proc.stdout}"
    data = json.loads((out_dir / "extract.json").read_text(encoding="utf-8"))
    assert len(data["marks"]) == 2
    assert any(c["caller"] == "run" and c["callee"] == "add" for c in data["calls"])


def test_clone_temp_strips_preexisting_marks_idempotently(tmp_path):
    """R-CW340-019 (T-36): Pre-existing `# node:` lines in source files are stripped in the
    temp snapshot (when strip_marks=True) so `--clone-temp` does not stack duplicate marks."""
    repo = tmp_path / "repo"
    src_with_mark = (
        "# node: foo  [R-1]\n"
        "def foo(x):\n"
        "    return x\n"
    )
    _write_tree(repo, {"foo.py": src_with_mark})

    # Direct copy_py_snapshot verification (strip_marks=True default vs False)
    dst_stripped = tmp_path / "dst_stripped"
    dst_stripped.mkdir()
    copied = cw.copy_py_snapshot(repo, dst_stripped)
    assert "foo.py" in copied
    assert "# node:" not in (dst_stripped / "foo.py").read_text(encoding="utf-8")

    dst_kept = tmp_path / "dst_kept"
    dst_kept.mkdir()
    cw.copy_py_snapshot(repo, dst_kept, strip_marks=False)
    assert "# node: foo" in (dst_kept / "foo.py").read_text(encoding="utf-8")

    # End-to-end --clone-temp produces zero duplicate_mark findings and preserves source
    graph = tmp_path / "graph.md"
    graph.write_text(
        _graph_md("foo\nreq: R-1\nin: int x\nout: int r\nmodule: foo.py\nexamples: (T1) 1 -> 1\n"),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    proc = _run_cli(
        ["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)]
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads((out_dir / "extract.json").read_text(encoding="utf-8"))
    assert all(f["kind"] != "duplicate_mark" for f in data["findings"])
    assert (repo / "foo.py").read_text(encoding="utf-8") == src_with_mark


def test_clone_temp_and_emit_handle_syntax_and_encoding_errors(tmp_path):
    """R-CW340-019 (T-31, T-40, T-42): Syntax errors and invalid UTF-8 in graph-referenced
    modules must not crash emit() or --clone-temp; they record `why: 'parse error'` in
    missing / missing_reasons, populate parse_failures, and exit 1."""
    repo = tmp_path / "repo"
    _write_tree(
        repo,
        {
            "good.py": "def ok(x: int) -> int:\n    return x\n",
            "bad_syn.py": "def broken(:\n    pass\n",
            "bad_utf8.py": b"def enc():\n    # \xff\xfe invalid utf8\n    pass\n",
        },
    )
    graph_text = _graph_md(
        "ok\nreq: R-1\nin: int x\nout: int r\nmodule: good.py\nexamples: (T1) 1 -> 1\n\n"
        "broken\nreq: R-2\nin: (none)\nout: None\nmodule: bad_syn.py\nexamples: (T2) () -> None\n\n"
        "enc\nreq: R-3\nin: (none)\nout: None\nmodule: bad_utf8.py\nexamples: (T3) () -> None\n"
    )
    nodes = cw.parse_graph(graph_text)

    # Direct emit(check_clean=False) on a copy does not raise and records `parse error`
    emit_dir = tmp_path / "emit_copy"
    _write_tree(
        emit_dir,
        {
            "good.py": "def ok(x: int) -> int:\n    return x\n",
            "bad_syn.py": "def broken(:\n    pass\n",
            "bad_utf8.py": b"def enc():\n    # \xff\xfe invalid utf8\n    pass\n",
        },
    )
    placed, missing = cm.emit(emit_dir, nodes, check_clean=False)
    assert [p["name"] for p in placed] == ["ok"]
    missing_by_name = {m["name"]: m for m in missing}
    assert missing_by_name["broken"]["why"] == "parse error"
    assert missing_by_name["enc"]["why"] == "parse error"

    # End-to-end --clone-temp does not crash, surfaces parse error & parse_failures, exits 1
    graph_file = tmp_path / "graph.md"
    graph_file.write_text(graph_text, encoding="utf-8")
    out_dir = tmp_path / "out"
    proc = _run_cli(
        ["--repo", str(repo), "--clone-temp", "--graph", str(graph_file), "--out", str(out_dir)]
    )
    assert proc.returncode == 1, f"expected exit 1, got {proc.returncode}; stderr={proc.stderr}"
    assert "Traceback" not in proc.stderr
    data = json.loads((out_dir / "extract.json").read_text(encoding="utf-8"))
    failed_files = {pf["file"] for pf in data["parse_failures"]}
    assert {"bad_syn.py", "bad_utf8.py"}.issubset(failed_files)
    no_mark = {
        f["where"]: f["msg"]
        for f in data["findings"]
        if f["kind"] == "graph_node_without_mark"
    }
    assert "parse error" in no_mark.get("bad_syn.py", "")
    assert "parse error" in no_mark.get("bad_utf8.py", "")
    assert any(m["file"] == "good.py" and m["name"] == "ok" for m in data["marks"])


def test_clone_temp_json_schema_relative_paths_and_missing_reasons(tmp_path):
    """R-CW340-019 (T-31, T-37): extract.json keeps exact 6 keys with relative paths,
    zero temp-dir path leaks in JSON or Markdown report, and surfaces missing_reasons
    in graph_node_without_mark findings."""
    # Direct diff missing_reasons check (T-31)
    nodes = cw.parse_graph(
        _graph_md(
            "bad\nreq: R-1\nin: (none)\nout: None\nmodule: ../escape.py\nexamples: (T1) () -> None\n"
        )
    )
    findings, _ = cw.diff(
        [],
        nodes,
        {},
        {},
        missing_reasons={("../escape.py", "bad"): "path outside repo"},
    )
    no_mark = [f for f in findings if f["kind"] == "graph_node_without_mark"]
    assert len(no_mark) == 1
    assert "path outside repo" in no_mark[0]["msg"]

    # Subprocess --clone-temp with controlled TMPDIR sentinel
    iso_tmp = tmp_path / "cw_tmp_sentinel_schema"
    iso_tmp.mkdir()
    repo = tmp_path / "repo"
    _write_tree(repo, {"pkg/a.py": "def ok(x: int) -> int:\n    return x\n"})
    graph = tmp_path / "graph.md"
    graph.write_text(
        _graph_md(
            "ok\nreq: R-1\nin: int x\nout: int r\nmodule: pkg/a.py\nexamples: (T1) 1 -> 1\n\n"
            "bad\nreq: R-2\nin: (none)\nout: None\nmodule: ../escape.py\nexamples: (T2) () -> None\n"
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    env = {**os.environ, "TMPDIR": str(iso_tmp), "TEMP": str(iso_tmp), "TMP": str(iso_tmp)}
    proc = _run_cli(
        ["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)],
        env=env,
    )
    assert proc.returncode == 1
    raw_json = (out_dir / "extract.json").read_text(encoding="utf-8")
    raw_md = (out_dir / "diff-report.md").read_text(encoding="utf-8")
    data = json.loads(raw_json)
    assert set(data.keys()) == EXPECTED_JSON_KEYS
    for m in data["marks"]:
        assert not Path(m["file"]).is_absolute()
    assert str(iso_tmp) not in raw_json
    assert "cw_tmp_sentinel_schema" not in raw_json
    assert str(iso_tmp) not in raw_md
    assert "cw_tmp_sentinel_schema" not in raw_md
    assert any(
        f["kind"] == "graph_node_without_mark" and "path outside repo" in f["msg"]
        for f in data["findings"]
    )


def test_clone_temp_leaves_source_unmodified_and_emit_non_git(tmp_path):
    """R-CW340-019 (T-37, T-43): --clone-temp leaves all source files outside --out
    byte-for-byte identical, and emit(work, nodes, check_clean=False) marks a plain non-git
    directory without invoking git."""
    repo = tmp_path / "clean_non_git"
    _write_tree(
        repo,
        {
            "pkg/a.py": "def ok(x):\n    return x\n",
            "README.md": "notes\n",
        },
    )
    before = _snapshot_bytes(repo)
    graph = tmp_path / "graph.md"
    graph.write_text(
        _graph_md("ok\nreq: R-1\nin: int x\nout: int r\nmodule: pkg/a.py\nexamples: (T1) 1 -> 1\n"),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out"
    proc = _run_cli(
        ["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)]
    )
    assert proc.returncode == 0, proc.stderr
    assert _snapshot_bytes(repo) == before

    # Direct emit with check_clean=False on a non-git directory (T-43)
    work = tmp_path / "non_git_work"
    _write_tree(work, {"pkg/a.py": "def ok(x):\n    return x\n"})
    nodes = cw.parse_graph(graph.read_text(encoding="utf-8"))
    placed, missing = cm.emit(work, nodes, check_clean=False)
    assert len(placed) == 1 and missing == []
    assert "# node: ok" in (work / "pkg/a.py").read_text(encoding="utf-8")


def test_clone_temp_cleans_up_temp_dir_on_normal_and_error_exit(tmp_path, monkeypatch):
    """R-CW340-019 (T-37, T-40, F-15, F-16, F-24): The temporary clone directory must be
    deleted unconditionally on normal exit (0), drift/parse-error exit (1), and an exception
    raised inside the TemporaryDirectory block; triple-quoted strings holding `# node:` and
    form-feed/U+2028 characters remain intact; TMPDIR inside --repo is pruned without leak."""
    iso_tmp = tmp_path / "cw_tmp_sentinel_cleanup"
    iso_tmp.mkdir()
    env = {**os.environ, "TMPDIR": str(iso_tmp), "TEMP": str(iso_tmp), "TMP": str(iso_tmp)}

    # Case 1: normal exit 0 (also exercises triple-quoted string with `# node:` & form-feed)
    repo_ok = tmp_path / "repo_ok"
    _write_tree(
        repo_ok,
        {
            "a.py": (
                'DOC = """hello\n# node: fake_inside_string"""\n'
                'FF = "a\x0c# node: fake_after_ff"\n'
                "def f(x: int) -> int:\n"
                "    return x\n"
            ),
        },
    )
    g_ok = tmp_path / "g_ok.md"
    g_ok.write_text(
        _graph_md("f\nreq: R-1\nin: int x\nout: int r\nmodule: a.py\nexamples: (T1) 1 -> 1\n"),
        encoding="utf-8",
    )
    p0 = _run_cli(
        ["--repo", str(repo_ok), "--clone-temp", "--graph", str(g_ok), "--out", str(tmp_path / "o0")],
        env=env,
    )
    assert p0.returncode == 0, p0.stderr
    assert list(iso_tmp.iterdir()) == [], f"leaked temp dirs on exit 0: {list(iso_tmp.iterdir())}"

    # Case 2: error exit 1 (syntax error + drift)
    repo_err = tmp_path / "repo_err"
    _write_tree(repo_err, {"a.py": "def broken(:\n    pass\n"})
    p1 = _run_cli(
        ["--repo", str(repo_err), "--clone-temp", "--graph", str(g_ok), "--out", str(tmp_path / "o1")],
        env=env,
    )
    assert p1.returncode == 1
    assert list(iso_tmp.iterdir()) == [], f"leaked temp dirs on exit 1: {list(iso_tmp.iterdir())}"

    # Case 3: exception raised inside the TemporaryDirectory block still deletes the temp dir
    seen_work = []

    def _boom_emit(work, nodes, check_clean=True):
        seen_work.append(Path(work))
        assert Path(work).is_dir()
        assert Path(work).resolve().is_relative_to(iso_tmp.resolve())
        raise RuntimeError("injected emit failure")

    monkeypatch.setenv("TMPDIR", str(iso_tmp))
    monkeypatch.setattr(cw.tempfile, "tempdir", str(iso_tmp))
    monkeypatch.setattr(cm, "emit", _boom_emit)
    with pytest.raises(RuntimeError, match="injected emit failure"):
        cw.main(["--repo", str(repo_ok), "--clone-temp", "--graph", str(g_ok), "--out", str(tmp_path / "o3")])
    assert len(seen_work) == 1
    assert not seen_work[0].exists(), f"leaked temp dir after exception inside block: {seen_work[0]}"
    assert list(iso_tmp.iterdir()) == []

    # Case 4: TMPDIR placed strictly inside --repo is pruned by copy_py_snapshot without leaking
    inner_tmp = repo_ok / "inner_tmp"
    inner_tmp.mkdir()
    env_in = {**os.environ, "TMPDIR": str(inner_tmp), "TEMP": str(inner_tmp), "TMP": str(inner_tmp)}
    o_in = tmp_path / "o_in"
    p_in = _run_cli(
        ["--repo", str(repo_ok), "--clone-temp", "--graph", str(g_ok), "--out", str(o_in)],
        env=env_in,
    )
    assert p_in.returncode == 0, p_in.stderr
    raw_json = (o_in / "extract.json").read_text(encoding="utf-8")
    assert "codewire-clone-" not in raw_json
    assert list(inner_tmp.iterdir()) == []


# =============================================================================
# R-CW340-020: Invalid --repo rejected with exit 2, stderr diagnostic, no outputs
# =============================================================================


def test_invalid_repo_missing_path_exits_two_no_output(tmp_path):
    """R-CW340-020 (T-39): A missing --repo path must exit 2 with a stderr diagnostic
    and create no output files (instead of silently treating it as an empty repo)."""
    graph = tmp_path / "graph.md"
    graph.write_text(_graph_md("f\nreq: R-1\nin: (none)\nout: None\nmodule: a.py\nexamples: (T1) () -> None\n"), encoding="utf-8")
    missing_repo = tmp_path / "does_not_exist"

    for extra in ([], ["--clone-temp"]):
        out_dir = tmp_path / f"out_{len(extra)}"
        proc = _run_cli(
            ["--repo", str(missing_repo), *extra, "--graph", str(graph), "--out", str(out_dir)]
        )
        assert proc.returncode == 2, f"extra={extra}: expected exit 2, got {proc.returncode}"
        assert proc.stderr.strip() != ""
        assert not out_dir.exists()


def test_invalid_repo_file_path_exits_two_no_output(tmp_path):
    """R-CW340-020 (T-39): Passing a regular file as --repo must exit 2 with a stderr
    diagnostic and create no output files."""
    graph = tmp_path / "graph.md"
    graph.write_text(_graph_md("f\nreq: R-1\nin: (none)\nout: None\nmodule: a.py\nexamples: (T1) () -> None\n"), encoding="utf-8")
    regular_file = tmp_path / "not_a_dir.py"
    regular_file.write_text("x = 1\n", encoding="utf-8")

    for extra in ([], ["--clone-temp"]):
        out_dir = tmp_path / f"out_{len(extra)}"
        proc = _run_cli(
            ["--repo", str(regular_file), *extra, "--graph", str(graph), "--out", str(out_dir)]
        )
        assert proc.returncode == 2, f"extra={extra}: expected exit 2, got {proc.returncode}"
        assert proc.stderr.strip() != ""
        assert not out_dir.exists()


def test_invalid_repo_unreadable_dir_exits_two_no_output(tmp_path, monkeypatch, capsys):
    """R-CW340-020 (T-39, F-19): Passing an unreadable 0000 or non-searchable 0444 directory
    as --repo must exit 2 with a stderr diagnostic and create no output files."""
    graph = tmp_path / "graph.md"
    graph.write_text(_graph_md("f\nreq: R-1\nin: (none)\nout: None\nmodule: a.py\nexamples: (T1) () -> None\n"), encoding="utf-8")
    if hasattr(os, "geteuid"):
        if os.geteuid() == 0:
            pytest.skip("root bypasses 0o000/0o444 directory permissions")
        for mode in (0o000, 0o444):
            locked = tmp_path / f"locked_repo_{oct(mode)}"
            _write_tree(locked, {"a.py": "def f():\n    pass\n"})
            locked.chmod(mode)
            try:
                for extra in ([], ["--clone-temp"]):
                    out_dir = tmp_path / f"out_{oct(mode)}_{len(extra)}"
                    proc = _run_cli(
                        ["--repo", str(locked), *extra, "--graph", str(graph), "--out", str(out_dir)]
                    )
                    assert proc.returncode == 2, f"mode={oct(mode)} extra={extra}: expected exit 2, got {proc.returncode}"
                    assert proc.stderr.strip() != ""
                    assert not out_dir.exists()
            finally:
                locked.chmod(0o755)
        return

    locked = tmp_path / "locked_repo_win"
    _write_tree(locked, {"a.py": "def f():\n    pass\n"})
    locked_abs = os.path.normcase(os.path.abspath(str(locked)))
    orig_access = os.access
    orig_listdir = os.listdir

    monkeypatch.setattr(
        cw.os,
        "access",
        lambda p, m: False if os.path.normcase(os.path.abspath(os.fspath(p))) == locked_abs else orig_access(p, m),
    )
    for extra in ([], ["--clone-temp"]):
        out_dir = tmp_path / f"out_access_{len(extra)}"
        rc = cw.main(["--repo", str(locked), *extra, "--graph", str(graph), "--out", str(out_dir)])
        assert rc == 2
        assert capsys.readouterr().err.strip() != ""
        assert not out_dir.exists()

    monkeypatch.setattr(cw.os, "access", orig_access)

    def _deny_listdir(p):
        if os.path.normcase(os.path.abspath(os.fspath(p))) == locked_abs:
            raise PermissionError("access denied")
        return orig_listdir(p)

    monkeypatch.setattr(cw.os, "listdir", _deny_listdir)
    for extra in ([], ["--clone-temp"]):
        out_dir = tmp_path / f"out_listdir_{len(extra)}"
        rc = cw.main(["--repo", str(locked), *extra, "--graph", str(graph), "--out", str(out_dir)])
        assert rc == 2
        assert capsys.readouterr().err.strip() != ""
        assert not out_dir.exists()


def test_emit_dedupes_canonical_paths_and_preserves_hardlinks(tmp_path):
    """R-CW340-021 (F-21): Different relative spellings (`a.py` and `./a.py`) targeting the
    same file share one pass and one bound-def guard, and atomic os.replace leaves external
    hard links untouched."""
    repo = tmp_path / "repo"
    _write_tree(repo, {"a.py": "def f():\n    pass\n"})
    outside_link = tmp_path / "outside_hardlink.py"
    os.link(repo / "a.py", outside_link)
    placed, missing = cm.emit(repo, [_node("f", "a.py"), _node("f", "./a.py")], check_clean=False)
    assert len(placed) == 1
    assert len(missing) == 1 and "same def" in missing[0]["why"]
    assert outside_link.read_text(encoding="utf-8") == "def f():\n    pass\n"
    assert (repo / "a.py").read_text(encoding="utf-8").count("# node: f") == 1


def test_snapshot_records_unreadable_file_error_without_crash(tmp_path, monkeypatch):
    """R-CW340-024 (F-19): An unreadable 0000 Python file inside a readable repository is
    recorded in errors / parse_failures instead of crashing --clone-temp with PermissionError."""
    repo = tmp_path / "repo"
    _write_tree(repo, {"ok.py": "def ok():\n    pass\n", "secret.py": "x = 1\n"})
    graph = tmp_path / "g.md"
    graph.write_text(
        _graph_md("ok\nreq: R-1\nin: (none)\nout: None\nmodule: ok.py\nexamples: (T1) () -> None\n"),
        encoding="utf-8",
    )
    if hasattr(os, "geteuid"):
        if os.geteuid() == 0:
            pytest.skip("root bypasses 0o000 file permissions")
        (repo / "secret.py").chmod(0o000)
        try:
            dst = tmp_path / "dst"
            dst.mkdir()
            errs = []
            copied = cw.copy_py_snapshot(repo, dst, errors=errs)
            assert copied == ["ok.py"]
            assert len(errs) == 1 and errs[0]["file"] == "secret.py"
            out_dir = tmp_path / "out"
            proc = _run_cli(["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)])
            assert proc.returncode == 1
            data = json.loads((out_dir / "extract.json").read_text(encoding="utf-8"))
            assert any(pf["file"] == "secret.py" for pf in data["parse_failures"])
        finally:
            (repo / "secret.py").chmod(0o644)
        return

    secret_abs = os.path.normcase(os.path.abspath(str((repo.resolve() / "secret.py"))))
    orig_read = cw._read_regular_file_bytes

    def _deny_read(src, repo_root):
        if os.path.normcase(os.path.abspath(os.fspath(src))) == secret_abs:
            raise PermissionError("access denied")
        return orig_read(src, repo_root)

    monkeypatch.setattr(cw, "_read_regular_file_bytes", _deny_read)
    dst = tmp_path / "dst"
    dst.mkdir()
    errs = []
    copied = cw.copy_py_snapshot(repo, dst, errors=errs)
    assert copied == ["ok.py"]
    assert len(errs) == 1 and errs[0]["file"] == "secret.py"
    out_dir = tmp_path / "out"
    rc = cw.main(["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)])
    assert rc == 1
    data = json.loads((out_dir / "extract.json").read_text(encoding="utf-8"))
    assert any(pf["file"] == "secret.py" for pf in data["parse_failures"])


# =============================================================================
# R-CW340-021: emit() containment guard across all 6 traversal forms
# =============================================================================


def _node(name: str, module: str) -> dict:
    return {"name": name, "reqs": ["R-1"], "module": module}


def test_emit_rejects_parent_traversal(tmp_path):
    """R-CW340-021 (T-41): Parent-directory traversal (`../repo2/escape.py`) is refused
    before checking existence with `why == 'path outside repo'` and zero outside writes."""
    repo = tmp_path / "repo"
    repo.mkdir()
    outside = tmp_path / "repo2"
    orig = "def target():\n    pass\n"
    _write_tree(outside, {"escape.py": orig})

    placed, missing = cm.emit(
        repo,
        [_node("target", "../repo2/escape.py"), _node("ghost", "../repo2/missing.py")],
        check_clean=False,
    )
    assert placed == []
    assert [m["why"] for m in missing] == ["path outside repo", "path outside repo"]
    assert (outside / "escape.py").read_text(encoding="utf-8") == orig


def test_emit_rejects_absolute_path(tmp_path):
    """R-CW340-021 (T-41): Absolute POSIX paths (both existing outside files and
    nonexistent `/abs.py`) are refused with `why == 'path outside repo'`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    outside_file = tmp_path / "outside.py"
    orig = "def target():\n    pass\n"
    outside_file.write_text(orig, encoding="utf-8")

    placed, missing = cm.emit(
        repo,
        [_node("target", str(outside_file)), _node("abs_missing", "/abs.py")],
        check_clean=False,
    )
    assert placed == []
    assert [m["why"] for m in missing] == ["path outside repo", "path outside repo"]
    assert outside_file.read_text(encoding="utf-8") == orig


def test_emit_rejects_backslash_path(tmp_path):
    """R-CW340-021 (T-41): Paths containing backslashes (`..\\escape.py`) are refused
    with `why == 'path outside repo'` even if a decoy file of that literal name exists on POSIX."""
    repo = tmp_path / "repo"
    repo.mkdir()
    decoy = repo / "..\\escape.py"
    orig = "def target():\n    pass\n"
    decoy.write_text(orig, encoding="utf-8")

    placed, missing = cm.emit(
        repo,
        [_node("target", "..\\escape.py"), _node("sub", "pkg\\mod.py")],
        check_clean=False,
    )
    assert placed == []
    assert [m["why"] for m in missing] == ["path outside repo", "path outside repo"]
    assert decoy.read_text(encoding="utf-8") == orig


def test_emit_rejects_windows_drive_path(tmp_path):
    """R-CW340-021 (T-41): Paths with a Windows drive specifier (`D:evil.py`, `C:/evil.py`)
    are refused with `why == 'path outside repo'` even if a decoy file exists on POSIX."""
    repo = tmp_path / "repo"
    repo.mkdir()
    decoy = repo / "D:evil.py"
    orig = "def target():\n    pass\n"
    decoy.write_text(orig, encoding="utf-8")

    placed, missing = cm.emit(
        repo,
        [_node("target", "D:evil.py"), _node("c_drive", "C:/evil.py")],
        check_clean=False,
    )
    assert placed == []
    assert [m["why"] for m in missing] == ["path outside repo", "path outside repo"]
    assert decoy.read_text(encoding="utf-8") == orig


def test_emit_rejects_nul_byte_path(tmp_path):
    """R-CW340-021 (T-41): A module path containing a NUL byte (`a\\x00.py`) is refused
    before filesystem calls with `why == 'path outside repo'` and never raises ValueError."""
    repo = tmp_path / "repo"
    repo.mkdir()

    placed, missing = cm.emit(repo, [_node("bad", "a\x00.py")], check_clean=False)
    assert placed == []
    assert len(missing) == 1
    assert missing[0]["why"] == "path outside repo"


def test_emit_rejects_outside_symlink_existing_and_nonexistent(tmp_path):
    """R-CW340-021 (T-41): Symlinks inside repo pointing outside (including to a sibling
    prefix dir `repo2` to catch string-prefix bugs) are refused BEFORE `is_file()` with
    `why == 'path outside repo'` whether the target exists or does not exist."""
    repo = tmp_path / "repo"
    repo.mkdir()
    repo2 = tmp_path / "repo2"
    orig = "def target():\n    pass\n"
    _write_tree(repo2, {"x.py": orig})

    (repo / "link_exists.py").symlink_to(repo2 / "x.py")
    (repo / "link_missing.py").symlink_to(repo2 / "nonexistent.py")

    placed, missing = cm.emit(
        repo,
        [
            _node("target", "link_exists.py"),
            _node("ghost", "link_missing.py"),
        ],
        check_clean=False,
    )
    assert placed == []
    by_name = {m["name"]: m["why"] for m in missing}
    assert by_name["target"] == "path outside repo"
    assert by_name["ghost"] == "path outside repo"
    assert (repo2 / "x.py").read_text(encoding="utf-8") == orig


# =============================================================================
# R-CW340-022: Backwards compatibility (5/5 checks)
# =============================================================================


def test_emit_default_check_clean_raises_dirty_worktree(tmp_path):
    """R-CW340-022 (T-44): Calling emit(repo, nodes) with default check_clean=True on a
    dirty git worktree must raise DirtyWorktree and leave the dirty file untouched."""
    repo = tmp_path / "git_repo"
    _write_tree(repo, {"a.py": "def f():\n    pass\n"})
    subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Tester"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "add", "a.py"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

    dirty_text = "def f():\n    return 1  # uncommitted edit\n"
    (repo / "a.py").write_text(dirty_text, encoding="utf-8")

    with pytest.raises(cm.DirtyWorktree):
        cm.emit(repo, [_node("f", "a.py")])
    assert (repo / "a.py").read_text(encoding="utf-8") == dirty_text


def test_main_final_stdout_line_is_summary(tmp_path):
    """R-CW340-022 (T-37): The standard `marks=...` summary line must remain the final
    non-empty line written to stdout by main() both with and without --clone-temp."""
    repo = tmp_path / "repo"
    _write_tree(repo, {"a.py": "# node: f  [R-1]\ndef f(x: int) -> int:\n    return x\n"})
    graph = tmp_path / "graph.md"
    graph.write_text(
        _graph_md("f\nreq: R-1\nin: int x\nout: int r\nmodule: a.py\nexamples: (T1) 1 -> 1\n"),
        encoding="utf-8",
    )
    for idx, extra in enumerate(([], ["--clone-temp"])):
        out_dir = tmp_path / f"out_{idx}"
        proc = _run_cli(["--repo", str(repo), *extra, "--graph", str(graph), "--out", str(out_dir)])
        assert proc.returncode == 0, proc.stderr
        non_empty = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        assert non_empty, "expected stdout output from main()"
        assert SUMMARY_LINE_RE.match(non_empty[-1]), f"unexpected final line: {non_empty[-1]!r}"


def test_render_report_single_type_normalisation_line():
    """R-CW340-022 (T-32): render_report must preserve a single `Type normalisation:` line
    containing both `tuple(A a, B b)` and `tuple[A, B]`."""
    report = cw.render_report([], [], [], [], {}, 0, [])
    norm_lines = [ln for ln in report.splitlines() if ln.startswith("Type normalisation:")]
    assert len(norm_lines) == 1
    assert "tuple(A a, B b)" in norm_lines[0]
    assert "tuple[A, B]" in norm_lines[0]


def test_kind_titles_and_report_header_compatibility():
    """R-CW340-022 (T-32): KIND_TITLES must define titles for all five untyped kinds, and
    render_report must report accurate drift/info counts and document import-scoped
    resolution, --strict-types unannotated-code info behavior, and marked-tree line numbers."""
    required_kinds = (
        "input_untyped_in_code",
        "output_untyped_in_code",
        "output_untyped_in_graph",
        "info_input_untyped_in_code",
        "info_output_untyped_in_code",
    )
    for kind in required_kinds:
        assert kind in cw.KIND_TITLES, f"missing KIND_TITLES entry for {kind}"
        assert cw.KIND_TITLES[kind].strip() != ""

    findings = [
        {"kind": "info_input_untyped_in_code", "where": "a.py:1", "msg": "`x` has no annotation"}
    ]
    report = cw.render_report(findings, [], [], [], {}, 0, [])
    assert "0 drift, 1 info" in report
    assert cw.KIND_TITLES["info_input_untyped_in_code"] in report

    header = report.split("## Counts", 1)[0]
    assert "--strict-types" in header
    assert any(
        "import" in ln.lower() and any(tok in ln.lower() for tok in ("call", "resol", "scope"))
        for ln in header.splitlines()
    ), f"report header must describe import-scoped call resolution:\n{header}"
    assert any(
        "line" in ln.lower() and "marked" in ln.lower()
        for ln in header.splitlines()
    ), f"report header must note that line numbers reflect the marked tree:\n{header}"


def test_diff_legacy_four_arg_positional_compat():
    """R-CW340-022: Legacy 4-argument positional call `cw.diff(marks, nodes, lifted, top_level)`
    must remain fully compatible without requiring the new optional keyword parameters."""
    parsed = _parse_mem({"a.py": "# node: f  [R-1]\ndef f(x: int) -> int:\n    return x\n"})
    marks = cw.extract_marks(parsed)
    nodes = cw.parse_graph(
        _graph_md("f\nreq: R-1\nin: int x\nout: int r\nmodule: a.py\nexamples: (T1) 1 -> 1\n")
    )
    findings, calls = cw.diff(marks, nodes, {}, {})
    assert findings == []
    assert calls == []


# =============================================================================
# R-CW340-023: Duplicate class names across modules scoped per module
# =============================================================================


def test_duplicate_class_names_scoped_per_module():
    """R-CW340-023 (T-01, T-19): Two modules defining `class Store` with `load` keep
    separate per-file class tables in index_defs and resolve `self.load()` strictly to
    each class's own defining module."""
    parsed = _parse_mem(
        {
            "a.py": (
                "class Store:\n"
                "    # node: Store.load  [R-1]\n"
                "    def load(self):\n"
                "        pass\n"
                "    # node: Store.use  [R-2]\n"
                "    def use(self):\n"
                "        self.load()\n"
            ),
            "b.py": (
                "class Store:\n"
                "    # node: Store.load  [R-3]\n"
                "    def load(self):\n"
                "        pass\n"
                "    # node: Store.use  [R-4]\n"
                "    def use(self):\n"
                "        self.load()\n"
            ),
        }
    )
    defs, top_funcs, classes = cw.index_defs(parsed)

    # T-01: per-file class map preserves both modules without overwriting
    assert classes["a.py"]["Store"]["load"] == "a.py::Store.load"
    assert classes["b.py"]["Store"]["load"] == "b.py::Store.load"

    # T-19: self.load() resolves strictly within its own defining module
    imports = cw.index_imports(parsed)
    info_a = defs["a.py::Store.use"]
    info_b = defs["b.py::Store.use"]
    assert cw.resolve(
        _find_call(info_a["fn"], "self.load()"), info_a, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["a.py::Store.load"]
    assert cw.resolve(
        _find_call(info_b["fn"], "self.load()"), info_b, top_funcs, classes, {}, defs=defs, imports=imports
    ) == ["b.py::Store.load"]

    # End-to-end lift_calls confirms zero cross-wiring
    marks = cw.extract_marks(parsed)
    lifted, _, ambiguous = cw.lift_calls(parsed, marks)
    assert ambiguous == 0
    assert ("a.py:Store.use", "a.py:Store.load") in lifted
    assert ("b.py:Store.use", "b.py:Store.load") in lifted
    assert ("a.py:Store.use", "b.py:Store.load") not in lifted
    assert ("b.py:Store.use", "a.py:Store.load") not in lifted


# =============================================================================
# R-CW340-024: Snapshot safety (symlinks, loops, FIFO, read-only, skip_out)
# =============================================================================


def test_snapshot_skips_file_symlink(tmp_path):
    """R-CW340-024 (T-34): File symlinks (both pointing outside the repo and internal
    symlinks) are skipped by copy_py_snapshot without reading outside the repository."""
    outside = tmp_path / "outside"
    _write_tree(outside, {"secret.py": "SECRET = 'outside'\n"})
    repo = tmp_path / "repo"
    _write_tree(repo, {"ok.py": "def ok():\n    pass\n"})
    (repo / "evil.py").symlink_to(outside / "secret.py")
    (repo / "internal_link.py").symlink_to(repo / "ok.py")

    dst = tmp_path / "dst"
    dst.mkdir()
    copied = cw.copy_py_snapshot(repo, dst)
    assert copied == ["ok.py"]
    assert not (dst / "evil.py").exists()
    assert not (dst / "evil.py").is_symlink()
    assert not (dst / "internal_link.py").exists()


def test_snapshot_skips_dir_symlink(tmp_path):
    """R-CW340-024 (T-34): Directory symlinks pointing outside the repository are pruned
    by copy_py_snapshot so outside Python files are never read or copied."""
    outside = tmp_path / "outside"
    _write_tree(outside, {"secret.py": "def leak():\n    pass\n"})
    repo = tmp_path / "repo"
    _write_tree(repo, {"ok.py": "def ok():\n    pass\n"})
    (repo / "evil_dir").symlink_to(outside)

    dst = tmp_path / "dst"
    dst.mkdir()
    copied = cw.copy_py_snapshot(repo, dst)
    assert copied == ["ok.py"]
    assert not (dst / "evil_dir").exists()


def test_snapshot_skips_symlink_loop(tmp_path):
    """R-CW340-024 (T-34): A self-referencing directory symlink loop (`loop -> .`) is
    pruned cleanly without infinite traversal or RecursionError."""
    repo = tmp_path / "repo"
    _write_tree(repo, {"ok.py": "def ok():\n    pass\n"})
    (repo / "loop").symlink_to(".")

    dst = tmp_path / "dst"
    dst.mkdir()
    copied = cw.copy_py_snapshot(repo, dst)
    assert copied == ["ok.py"]
    assert not (dst / "loop").exists()


def test_snapshot_skips_fifo_special_file(tmp_path, monkeypatch):
    """R-CW340-024 (T-34): A non-regular FIFO special file named `pipe.py` must be skipped
    via lstat regular-file check without opening or blocking."""
    repo = tmp_path / "repo"
    _write_tree(repo, {"ok.py": "def ok():\n    pass\n"})
    graph = tmp_path / "graph.md"
    graph.write_text(
        _graph_md("ok\nreq: R-1\nin: (none)\nout: None\nmodule: ok.py\nexamples: (T1) () -> None\n"),
        encoding="utf-8",
    )
    dst = tmp_path / "dst"
    dst.mkdir()

    if hasattr(os, "mkfifo"):
        os.mkfifo(repo / "pipe.py")

        def _on_alarm(_signum, _frame):
            raise TimeoutError("copy_py_snapshot blocked on FIFO pipe.py")

        prev_handler = signal.signal(signal.SIGALRM, _on_alarm)
        signal.alarm(5)
        try:
            copied = cw.copy_py_snapshot(repo, dst)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, prev_handler)

        assert copied == ["ok.py"]
        assert not (dst / "pipe.py").exists()

        # Also confirm --clone-temp subprocess finishes quickly without hanging on FIFO
        out_dir = tmp_path / "out"
        proc = _run_cli(
            ["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)],
            timeout=10,
        )
        assert proc.returncode == 0, proc.stderr
        return

    (repo / "pipe.py").write_text("x = 1\n", encoding="utf-8")
    pipe_abs = os.path.normcase(os.path.abspath(str((repo.resolve() / "pipe.py"))))
    orig_lstat = os.lstat
    orig_read = cw._read_regular_file_bytes

    def _fake_lstat(path, *args, **kwargs):
        st = orig_lstat(path, *args, **kwargs)
        if os.path.normcase(os.path.abspath(os.fspath(path))) == pipe_abs:
            return os.stat_result((stat.S_IFIFO | 0o644,) + tuple(st)[1:])
        return st

    def _forbid_read(src, repo_root):
        if os.path.normcase(os.path.abspath(os.fspath(src))) == pipe_abs:
            raise AssertionError("copy_py_snapshot must not open FIFO pipe.py")
        return orig_read(src, repo_root)

    monkeypatch.setattr(cw.os, "lstat", _fake_lstat)
    monkeypatch.setattr(cw, "_read_regular_file_bytes", _forbid_read)
    copied = cw.copy_py_snapshot(repo, dst)
    assert copied == ["ok.py"]
    assert not (dst / "pipe.py").exists()
    out_dir = tmp_path / "out"
    rc = cw.main(["--repo", str(repo), "--clone-temp", "--graph", str(graph), "--out", str(out_dir)])
    assert rc == 0


def test_snapshot_readonly_writable_and_skip_out_containment(tmp_path):
    """R-CW340-024 (T-33, T-35): Read-only 0444 source files are copied writable (and
    SKIP_DIRS like .git are excluded) while leaving source mode untouched; skip_out prunes
    only when strictly inside repo, retaining the full snapshot when skip_out == repo or
    skip_out encloses repo."""
    repo = tmp_path / "parent_out" / "repo"
    _write_tree(
        repo,
        {
            "pkg/a.py": "def ok(x: int) -> int:\n    return x\n",
            ".git/hook.py": "x = 1\n",
            "inner_out/gen.py": "y = 2\n",
            "README.md": "doc\n",
        },
    )
    ro_file = repo / "pkg/a.py"
    ro_file.chmod(0o444)
    try:
        # T-33 + T-35a: skip_out strictly inside repo skips inner_out and .git; copy is writable
        dst_inner = tmp_path / "dst_inner"
        dst_inner.mkdir()
        copied_inner = cw.copy_py_snapshot(repo, dst_inner, skip_out=repo / "inner_out")
        assert copied_inner == ["pkg/a.py"]
        copied_file = dst_inner / "pkg/a.py"
        assert copied_file.stat().st_mode & stat.S_IWUSR
        assert os.access(copied_file, os.W_OK)
        assert stat.S_IMODE(ro_file.stat().st_mode) == 0o444
        # Confirm emit can actually write marks into the copied read-only file
        nodes = cw.parse_graph(
            _graph_md("ok\nreq: R-1\nin: int x\nout: int r\nmodule: pkg/a.py\nexamples: (T1) 1 -> 1\n")
        )
        placed, missing = cm.emit(dst_inner, nodes, check_clean=False)
        assert len(placed) == 1 and missing == []

        # T-35b: skip_out == repo retains all repo .py files
        dst_eq = tmp_path / "dst_eq"
        dst_eq.mkdir()
        copied_eq = cw.copy_py_snapshot(repo, dst_eq, skip_out=repo)
        assert "pkg/a.py" in copied_eq
        assert "inner_out/gen.py" in copied_eq

        # T-35c: skip_out enclosing repo (repo.parent) retains all repo .py files
        dst_parent = tmp_path / "dst_parent"
        dst_parent.mkdir()
        copied_parent = cw.copy_py_snapshot(repo, dst_parent, skip_out=repo.parent)
        assert "pkg/a.py" in copied_parent
        assert "inner_out/gen.py" in copied_parent

        # End-to-end --clone-temp with --out equal to repo.parent retains pkg/a.py
        graph = tmp_path / "graph.md"
        graph.write_text(
            _graph_md("ok\nreq: R-1\nin: int x\nout: int r\nmodule: pkg/a.py\nexamples: (T1) 1 -> 1\n"),
            encoding="utf-8",
        )
        proc = _run_cli(
            [
                "--repo",
                str(repo),
                "--clone-temp",
                "--graph",
                str(graph),
                "--out",
                str(repo.parent),
            ]
        )
        assert proc.returncode == 0, proc.stderr
        data = json.loads((repo.parent / "extract.json").read_text(encoding="utf-8"))
        assert any(m["file"] == "pkg/a.py" and m["name"] == "ok" for m in data["marks"])
    finally:
        ro_file.chmod(0o644)
