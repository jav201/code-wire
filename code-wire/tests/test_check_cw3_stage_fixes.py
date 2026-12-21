"""test_check_cw3_stage_fixes.py: blind tests for code-wire v3.4.0 increment cw3 (R-CW340-025..R-CW340-033).

Covers:
- R-CW340-025: no-bytecode mode in extract_stage.run_tool (-I -B) and report_check.main (before in-process import).
- R-CW340-026: load_extract module validation and expected_callers module-disambiguated callee matching.
- R-CW340-027: graph_after_names and stage C graph-fixed cross-module isolation and numeric site collision guard.
- R-CW340-028: closed-word ruling diagnostics listing exact allowed rulings per table.
- R-CW340-029: report_md allowing inline-pipe prose, blockquotes, horizontal rules, setext underlines, and closed fences.
- R-CW340-030: report_md rejecting hidden leading-pipe/GFM pipe-less tables and CommonMark 4.5 malformed/unclosed fences.
- R-CW340-031: example_check excluding docstring-only edits across sync/async/nested defs/classes without AST mutation.
- R-CW340-032: example_check retaining second-string, bytes, f-string, ellipsis, literal, annotation, default, decorator, and body edits.
- R-CW340-033: UTF-8 stdout reconfiguration, exit codes 0/1/2, COUNTS, summary formats, and backwards compatibility.
"""
import ast
import contextlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.abspath(os.path.join(HERE, "..", "scripts"))
CHECKOUT = os.path.abspath(os.path.join(HERE, "..", ".."))
TOOLS = os.path.join(CHECKOUT, "tools")
RUN = ".code-wire/alarms"

for _path in (SCRIPTS, HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import eval_states as S  # noqa: E402
import eval_texts as T  # noqa: E402
import example_check  # noqa: E402
import extract_stage  # noqa: E402
import report_check  # noqa: E402
import report_md  # noqa: E402
import test_check_encoding  # noqa: E402


GOOD_REPORT = """\
# Report

Prose is allowed here.

## Callers

| caller | callee | ruling |
|---|---|---|
| `gauges/report.py:5` | `classify` | fits |

## Extractor findings

none.

## Findings

| id | requirement | test |
|---|---|---|
| F-1 | R-1 | `tests.test_alarms.ClassifyTest.test_above_is_alarm` |
"""

NONE_REPORT = "## Callers\n\nnone.\n\n## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n"

BASE_DRIFT = {
    "kind": "input_type_mismatch",
    "where": "gauges/alarms.py:1",
    "msg": "`reading`: graph `int` vs code `float`",
}

BASE_EXTRACT = {
    "marks": [],
    "graph_nodes": [
        {"name": "classify", "module": "gauges/alarms.py"},
        {"name": "write_alarms", "module": "gauges/store.py"},
    ],
    "calls": [],
    "top_level_sites": {"classify": ["gauges/report.py:5"]},
    "findings": [BASE_DRIFT],
    "parse_failures": [],
}

REPORT_WITH_DRIFT = """\
## Callers

| caller | callee | ruling |
|---|---|---|
| `gauges/report.py:5` | `classify` | fits |

## Extractor findings

| where | kind | ruling |
|---|---|---|
| `gauges/alarms.py:1` | `input_type_mismatch` | finding F-1 |

## Findings

| id | requirement | test |
|---|---|---|
| F-1 | R-1 | `tests.test_alarms.ClassifyTest.test_above_is_alarm` |
"""


def _clean_bytecode_env(extra=None):
    """Build subprocess env without bytecode-suppression vars so tests are non-vacuous."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PYTHONDONTWRITEBYTECODE", "PYTHONPYCACHEPREFIX")
    }
    if extra:
        env.update(extra)
    return env


def _find_bytecode(folder):
    """Return relative paths of any __pycache__ directory or .pyc file under folder."""
    found = []
    for dirpath, dirnames, filenames in os.walk(folder):
        for d in dirnames:
            if d == "__pycache__":
                found.append(os.path.relpath(os.path.join(dirpath, d), folder))
        for fn in filenames:
            if fn.endswith(".pyc"):
                found.append(os.path.relpath(os.path.join(dirpath, fn), folder))
    return sorted(found)


def _fresh_tools_copy(parent_dir, name="tools_clean"):
    """Copy real TOOLS without any bytecode caches."""
    dst = os.path.join(parent_dir, name)
    shutil.copytree(TOOLS, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return dst


@contextlib.contextmanager
def _in_dir(path):
    """Temporarily switch cwd and always restore it."""
    orig = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(orig)


def _load_codewire_extract_no_pyc():
    """Import codewire_extract from TOOLS without writing bytecode into TOOLS."""
    prev_flag = sys.dont_write_bytecode
    added = TOOLS not in sys.path
    sys.dont_write_bytecode = True
    if added:
        sys.path.insert(0, TOOLS)
    try:
        return importlib.import_module("codewire_extract")
    finally:
        sys.dont_write_bytecode = prev_flag
        if added and TOOLS in sys.path:
            sys.path.remove(TOOLS)


def _line_of(text, exact_line):
    """Find the 1-based line number of exact_line in text without hand-counting."""
    matches = [idx for idx, line in enumerate(text.splitlines(), 1) if line == exact_line]
    assert len(matches) == 1, f"expected 1 match for {exact_line!r}, found {matches}"
    return matches[0]


def _has_line_numbered_fence_gap(gaps, allowed_lines=None):
    """Return True if gaps contains a line-numbered unclosed-fence diagnostic."""
    for g in gaps:
        m = re.search(r"\bline (\d+):", g)
        if not m:
            continue
        low = g.lower()
        if "fence" not in low and "unclosed" not in low and "closed" not in low:
            continue
        if allowed_lines is None or int(m.group(1)) in allowed_lines:
            return True
    return False


def _init_git_repo(root):
    """Initialize a clean git repo with local identity, independent of operator gitconfig."""
    os.makedirs(root, exist_ok=True)
    S.git(root, "init", "-q", "-b", "main")


def _build_gauges_toy(root):
    """Build committed gauges toy repo with graph.md and graph-after.md."""
    os.makedirs(root, exist_ok=True)
    S.base(root, CHECKOUT)
    graph = S.graph(T.EX_FROM_CODE)
    S.write(root, RUN + "/graph.md", graph)
    S.write(root, RUN + "/graph-after.md", graph)
    S.commit(root, "graphs")
    return S.git(root, "rev-parse", "HEAD")


def _run_report_check_cli(cwd, codewire=TOOLS, stage="C", run=RUN, isolated_no_pyc=True, extra=(), env=None):
    """Invoke report_check.py as a subprocess with explicit UTF-8 decoding."""
    flags = ["-I", "-B"] if isolated_no_pyc else []
    cmd = [
        sys.executable,
        *flags,
        os.path.join(SCRIPTS, "report_check.py"),
        "--stage",
        stage,
        "--codewire",
        codewire,
        "--run",
        run,
        *extra,
    ]
    p = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        env=env,
    )
    return p.returncode, p.stdout, p.stderr


def _run_extract_stage_cli(cwd, codewire=TOOLS, stage="C", run=RUN, extra=(), env=None):
    """Invoke extract_stage.py as a subprocess with explicit UTF-8 decoding."""
    cmd = [
        sys.executable,
        "-I",
        "-B",
        os.path.join(SCRIPTS, "extract_stage.py"),
        "--stage",
        stage,
        "--codewire",
        codewire,
        "--run",
        run,
        *extra,
    ]
    p = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        env=env,
    )
    return p.returncode, p.stdout, p.stderr


def _run_example_check_cli(cwd, stage="C", run=RUN, base=None, codewire=TOOLS, extra=(), env=None):
    """Invoke example_check.py as a subprocess with explicit UTF-8 decoding."""
    cmd = [
        sys.executable,
        "-I",
        "-B",
        os.path.join(SCRIPTS, "example_check.py"),
        "--stage",
        stage,
        "--codewire",
        codewire,
        "--run",
        run,
    ]
    if base is not None:
        cmd += ["--base", base]
    cmd += list(extra)
    p = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        stdin=subprocess.DEVNULL,
        env=env,
    )
    return p.returncode, p.stdout, p.stderr


class NoBytecodeTests(unittest.TestCase):
    """R-CW340-025: child tool launches and in-process tool imports leave zero bytecode caches in tools/."""

    def test_extract_stage_run_tool_flags_and_no_pycache(self):
        """R-CW340-025 (T-01): extract_stage.run_tool must pass -I and -B so tools stay bytecode-free."""
        with tempfile.TemporaryDirectory() as tmp:
            standin = os.path.join(tmp, "standin_tools")
            os.makedirs(standin)
            with open(os.path.join(standin, "sibling_mod.py"), "w", encoding="utf-8") as f:
                f.write("MARKER = 42\n")
            probe_src = (
                "import json, os, sys\n"
                "sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n"
                "import sibling_mod\n"
                "print(json.dumps({\n"
                "    'isolated': sys.flags.isolated,\n"
                "    'dont_write_bytecode': sys.flags.dont_write_bytecode,\n"
                "    'marker': sibling_mod.MARKER,\n"
                "}))\n"
            )
            with open(os.path.join(standin, "probe.py"), "w", encoding="utf-8") as f:
                f.write(probe_src)
            self.assertEqual(_find_bytecode(standin), [])

            p, why = extract_stage.run_tool(standin, "probe.py", [], 30)
            self.assertEqual(why, "")
            self.assertIsNotNone(p)
            self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
            payload = json.loads(p.stdout.decode("utf-8"))
            self.assertEqual(payload["isolated"], 1, "child Python must run isolated (-I)")
            self.assertEqual(payload["dont_write_bytecode"], 1, "child Python must suppress bytecode (-B)")
            self.assertEqual(payload["marker"], 42)
            self.assertEqual(
                _find_bytecode(standin),
                [],
                "importing a sibling module under run_tool must not create __pycache__",
            )

            # Also verify run_tool directly against real codewire_marks.py on a fresh tools copy.
            fresh_tools = _fresh_tools_copy(tmp, "fresh_tools")
            toy = os.path.join(tmp, "toy")
            _build_gauges_toy(toy)
            self.assertEqual(_find_bytecode(fresh_tools), [])
            p2, why2 = extract_stage.run_tool(
                fresh_tools,
                "codewire_marks.py",
                [
                    "--repo",
                    toy,
                    "--layered",
                    "--graph",
                    os.path.join(toy, RUN, "graph.md"),
                ],
                120,
            )
            self.assertEqual(why2, "")
            self.assertIsNotNone(p2)
            self.assertEqual(
                p2.returncode,
                0,
                p2.stdout.decode("utf-8", "replace") + p2.stderr.decode("utf-8", "replace"),
            )
            self.assertEqual(
                _find_bytecode(fresh_tools),
                [],
                "real codewire_marks.py run via run_tool must leave zero __pycache__ in fresh tools copy",
            )

    def test_extract_stage_cli_fresh_tools_no_pycache(self):
        """R-CW340-025 (T-01): full extract_stage.py CLI on a clean tools copy must leave zero __pycache__."""
        with tempfile.TemporaryDirectory() as tmp:
            fresh_tools = _fresh_tools_copy(tmp)
            toy = os.path.join(tmp, "toy")
            _build_gauges_toy(toy)
            self.assertEqual(_find_bytecode(fresh_tools), [])

            code, out, err = _run_extract_stage_cli(
                toy, codewire=fresh_tools, stage="C", run=RUN, env=_clean_bytecode_env()
            )
            self.assertEqual(code, 0, out + err)
            self.assertTrue(os.path.isfile(os.path.join(toy, RUN, "extract", "extract.json")))
            self.assertEqual(out.splitlines()[-1], "extract_stage: drift 0 · 0 gap(s) · PASS")
            self.assertEqual(
                _find_bytecode(fresh_tools),
                [],
                "extract_stage.py CLI must not create __pycache__ inside --codewire tools folder",
            )

    def test_report_check_direct_without_B_no_pycache(self):
        """R-CW340-025 (T-08, F-13): direct python report_check.py without -B must suppress bytecode before importing both sibling scripts and tools."""
        with tempfile.TemporaryDirectory() as tmp:
            fresh_tools = _fresh_tools_copy(tmp)
            scripts_copy = os.path.join(tmp, "scripts_copy")
            os.makedirs(scripts_copy)
            for name in ("report_check.py", "report_md.py", "extract_stage.py"):
                shutil.copyfile(os.path.join(SCRIPTS, name), os.path.join(scripts_copy, name))
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/report.md", REPORT_WITH_DRIFT)
            S.write(repo, RUN + "/extract/extract.json", json.dumps(BASE_EXTRACT))
            self.assertEqual(_find_bytecode(fresh_tools), [])
            self.assertEqual(_find_bytecode(scripts_copy), [])

            p = subprocess.run(
                [
                    sys.executable,
                    os.path.join(scripts_copy, "report_check.py"),
                    "--stage",
                    "C",
                    "--codewire",
                    fresh_tools,
                    "--run",
                    RUN,
                ],
                cwd=repo,
                capture_output=True,
                text=True,
                encoding="utf-8",
                stdin=subprocess.DEVNULL,
                env=_clean_bytecode_env(),
                timeout=120,
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(p.stdout.splitlines()[-1], "report_check: callers 1 · 0 gap(s) · PASS")
            self.assertEqual(
                _find_bytecode(fresh_tools),
                [],
                "direct report_check.py without -B must leave zero __pycache__ in --codewire tools folder",
            )
            self.assertEqual(
                _find_bytecode(scripts_copy),
                [],
                "direct report_check.py without -B must leave zero __pycache__ in scripts folder",
            )


class DisambiguatedCallersAndExtractTests(unittest.TestCase):
    """R-CW340-026: module-disambiguated callees, non-node callee filtering, and extract node shape validation."""

    def _make_report_repo(self, tmp, extract_data, report_text, graph_after=None):
        repo = os.path.join(tmp, "repo")
        _init_git_repo(repo)
        S.write(repo, RUN + "/report.md", report_text)
        S.write(
            repo,
            RUN + "/extract/extract.json",
            extract_data if isinstance(extract_data, str) else json.dumps(extract_data),
        )
        if graph_after is not None:
            S.write(repo, RUN + "/graph-after.md", graph_after)
        return repo

    def test_expected_callers_disambiguated_calls_and_sites(self):
        """R-CW340-026 (T-03): disambiguated b.py:run in calls and top_level_sites requires caller ruling rows."""
        data = {
            "marks": [],
            "graph_nodes": [
                {"name": "run", "module": "b.py"},
                {"name": "classify", "module": "gauges/alarms.py"},
            ],
            "calls": [
                {"caller": "entry", "callee": "b.py:run"},
                {"caller": "entry", "callee": "classify"},
            ],
            "top_level_sites": {
                "b.py:run": ["app.py:5"],
                "classify": ["gauges/report.py:5"],
            },
            "findings": [],
            "parse_failures": [],
        }
        got = report_check.expected_callers(data)
        self.assertEqual(
            got,
            {
                ("entry", "b.py:run"),
                ("entry", "classify"),
                ("app.py:5", "b.py:run"),
                ("gauges/report.py:5", "classify"),
            },
        )

        # Full CLI demands the disambiguated rows and passes once both are ruled.
        cli_extract = {
            "marks": [],
            "graph_nodes": [{"name": "run", "module": "b.py"}],
            "calls": [{"caller": "entry", "callee": "b.py:run"}],
            "top_level_sites": {"b.py:run": ["app.py:5"]},
            "findings": [],
            "parse_failures": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._make_report_repo(tmp, cli_extract, NONE_REPORT)
            code, out, err = _run_report_check_cli(repo)
            self.assertEqual(code, 1, out + err)
            self.assertIn("missing row for entry | b.py:run", out)
            self.assertIn("missing row for app.py:5 | b.py:run", out)

            ruled = (
                "## Callers\n\n"
                "| caller | callee | ruling |\n"
                "|---|---|---|\n"
                "| `entry` | `b.py:run` | fits |\n"
                "| `app.py:5` | `b.py:run` | fits |\n\n"
                "## Extractor findings\n\nnone.\n\n"
                "## Findings\n\nnone.\n"
            )
            S.write(repo, RUN + "/report.md", ruled)
            code2, out2, err2 = _run_report_check_cli(repo)
            self.assertEqual(code2, 0, out2 + err2)
            self.assertIn('COUNTS {"callers": 2}', out2)
            self.assertEqual(out2.splitlines()[-1], "report_check: callers 2 · 0 gap(s) · PASS")

    def test_expected_callers_ignores_non_node_callee_even_when_caller_matches(self):
        """R-CW340-026 (T-03): callees matching no graph node are ignored even when the caller matches b.py:run."""
        data = {
            "marks": [],
            "graph_nodes": [{"name": "run", "module": "b.py"}],
            "calls": [
                {"caller": "entry", "callee": "b.py:run"},
                {"caller": "b.py:run", "callee": "other"},
                {"caller": "run", "callee": "a.py:run"},
            ],
            "top_level_sites": {
                "b.py:run": ["app.py:5"],
                "other": ["app.py:9"],
                "a.py:run": ["app.py:12"],
            },
            "findings": [],
            "parse_failures": [],
        }
        self.assertEqual(
            report_check.expected_callers(data),
            {("entry", "b.py:run"), ("app.py:5", "b.py:run")},
        )

        with tempfile.TemporaryDirectory() as tmp:
            ruled = (
                "## Callers\n\n"
                "| caller | callee | ruling |\n"
                "|---|---|---|\n"
                "| `entry` | `b.py:run` | fits |\n"
                "| `app.py:5` | `b.py:run` | fits |\n\n"
                "## Extractor findings\n\nnone.\n\n"
                "## Findings\n\nnone.\n"
            )
            repo = self._make_report_repo(tmp, data, ruled)
            code, out, err = _run_report_check_cli(repo)
            self.assertEqual(code, 0, out + err)
            self.assertIn('COUNTS {"callers": 2}', out)

            extra_row = ruled.replace(
                "| `app.py:5` | `b.py:run` | fits |\n",
                "| `app.py:5` | `b.py:run` | fits |\n| `b.py:run` | `other` | fits |\n",
            )
            S.write(repo, RUN + "/report.md", extra_row)
            code2, out2, err2 = _run_report_check_cli(repo)
            self.assertEqual(code2, 1, out2 + err2)
            self.assertIn("a row the extractor does not list: b.py:run | other", out2)

    def test_load_extract_missing_none_and_invalid_module_types(self):
        """R-CW340-026 (T-02): load_extract accepts missing/None module without None:name and rejects bad shapes."""
        with tempfile.TemporaryDirectory() as tmp:
            valid_path = os.path.join(tmp, "valid.json")
            valid_data = {
                "marks": [],
                "graph_nodes": [
                    {"name": "orphan"},
                    {"name": "none_mod", "module": None},
                    {"name": "empty_mod", "module": ""},
                ],
                "calls": [
                    {"caller": "c", "callee": "orphan"},
                    {"caller": "c", "callee": "None:none_mod"},
                    {"caller": "c", "callee": ":empty_mod"},
                ],
                "top_level_sites": {
                    "None:none_mod": ["app.py:1"],
                    ":empty_mod": ["app.py:2"],
                },
                "findings": [],
                "parse_failures": [],
            }
            with open(valid_path, "w", encoding="utf-8") as f:
                json.dump(valid_data, f)
            loaded, gaps = report_check.load_extract(valid_path)
            self.assertEqual(gaps, [])
            self.assertIsNotNone(loaded)
            self.assertEqual(
                report_check.expected_callers(loaded),
                {("c", "orphan")},
                "missing, None, or empty module must never synthesize None:name or :name keys",
            )

            bad_cases = (
                ("non_dict_node", ["not-a-dict"]),
                ("mixed_non_dict", [{"name": "ok", "module": "a.py"}, 99]),
                ("int_module", [{"name": "run", "module": 123}]),
                ("list_module", [{"name": "run", "module": ["b.py"]}]),
                ("missing_name", [{"module": "b.py"}]),
            )
            for label, bad_nodes in bad_cases:
                bad_path = os.path.join(tmp, f"{label}.json")
                payload = dict(valid_data, graph_nodes=bad_nodes)
                with open(bad_path, "w", encoding="utf-8") as f:
                    json.dump(payload, f)
                data, bad_gaps = report_check.load_extract(bad_path)
                self.assertIsNone(data, label)
                self.assertTrue(
                    any("shape this check does not know" in g for g in bad_gaps),
                    f"{label}: {bad_gaps}",
                )

            # Confirm CLI rejects int module with exit 1 and no traceback.
            repo = self._make_report_repo(
                tmp, dict(valid_data, graph_nodes=[{"name": "run", "module": 123}]), NONE_REPORT
            )
            code, out, err = _run_report_check_cli(repo)
            self.assertEqual(code, 1, out + err)
            self.assertNotIn("Traceback", err)
            self.assertIn("shape this check does not know", out)

    def test_expected_callers_numeric_node_name_not_disambiguated(self):
        """R-CW340-026 (T-03): numeric node name '5' in gauges/report.py must not register 'gauges/report.py:5'."""
        data = {
            "marks": [],
            "graph_nodes": [
                {"name": "run", "module": "b.py"},
                {"name": "5", "module": "gauges/report.py"},
            ],
            "calls": [
                {"caller": "entry", "callee": "b.py:run"},
                {"caller": "entry", "callee": "gauges/report.py:5"},
            ],
            "top_level_sites": {
                "b.py:run": ["app.py:5"],
                "gauges/report.py:5": ["app.py:9"],
            },
            "findings": [],
            "parse_failures": [],
        }
        self.assertEqual(
            report_check.expected_callers(data),
            {("entry", "b.py:run"), ("app.py:5", "b.py:run")},
            "only identifier-shaped node names may register module:name disambiguated keys",
        )


class GraphFixedTests(unittest.TestCase):
    """R-CW340-027: stage C graph-fixed node matching, cross-module isolation, and numeric site guard."""

    def _run_with_extract_bound(self, run_dir):
        cw = _load_codewire_extract_no_pyc()
        prev = report_check.extract
        report_check.extract = cw
        try:
            return report_check.graph_after_names(TOOLS, run_dir)
        finally:
            report_check.extract = prev

    def test_graph_after_names_disambiguation_and_guards(self):
        """R-CW340-027 (T-04): graph_after_names returns bare and valid disambiguated keys, excluding None:orphan and file:5."""
        graph_after = (
            "# Graph\n\n## Nodes\n\n"
            "run\nreq: R-1\nin: int x\nout: int y\nmodule: b.py\n\n"
            "orphan\nreq: R-1\nin: int x\nout: int y\n\n"
            "5\nreq: R-1\nin: int x\nout: int y\nmodule: gauges/report.py\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = os.path.join(tmp, RUN)
            os.makedirs(run_dir)
            with open(os.path.join(run_dir, "graph-after.md"), "w", encoding="utf-8") as f:
                f.write(graph_after)

            names, gaps = self._run_with_extract_bound(run_dir)
            self.assertEqual(gaps, [])
            self.assertEqual(names, {"run", "b.py:run", "orphan", "5"})
            self.assertNotIn("None:orphan", names)
            self.assertNotIn("gauges/report.py:5", names)

            # Unread line in graph-after.md must fail with a gap.
            with open(os.path.join(run_dir, "graph-after.md"), "w", encoding="utf-8") as f:
                f.write(graph_after + "unknown_key: bad\n")
            bad_names, bad_gaps = self._run_with_extract_bound(run_dir)
            self.assertEqual(bad_names, set())
            self.assertTrue(any("not read" in g for g in bad_gaps), bad_gaps)

    def test_graph_fixed_accepts_bare_and_disambiguated_caller_or_callee(self):
        """R-CW340-027 (T-04, T-07): stage C graph fixed passes when caller or callee matches bare or disambiguated graph-after node."""
        fixed = {"run", "b.py:run"}
        rows = [
            {"caller": "entry", "callee": "b.py:run", "ruling": "graph fixed"},
            {"caller": "b.py:run", "callee": "helper", "ruling": "graph fixed"},
            {"caller": "entry", "callee": "run", "ruling": "graph fixed"},
            {"caller": "run", "callee": "helper", "ruling": "graph fixed"},
        ]
        self.assertEqual(
            report_check.ruling_gaps("Callers", rows, report_check.CALLER_WORDS, set(), fixed, "caller", "callee"),
            [],
        )

        graph_after = "# Graph\n\n## Nodes\n\nrun\nreq: R-1\nin: int x\nout: int y\nmodule: b.py\n"
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/graph-after.md", graph_after)

            # Case 1: disambiguated callee b.py:run
            ex1 = {
                "marks": [],
                "graph_nodes": [{"name": "run", "module": "b.py"}],
                "calls": [{"caller": "entry", "callee": "b.py:run"}],
                "top_level_sites": {},
                "findings": [],
                "parse_failures": [],
            }
            rep1 = (
                "## Callers\n\n| caller | callee | ruling |\n|---|---|---|\n"
                "| `entry` | `b.py:run` | graph fixed |\n\n"
                "## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n"
            )
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex1))
            S.write(repo, RUN + "/report.md", rep1)
            code1, out1, err1 = _run_report_check_cli(repo)
            self.assertEqual(code1, 0, out1 + err1)

            # Case 2: disambiguated caller b.py:run calling another node helper (not in graph-after.md)
            ex2 = {
                "marks": [],
                "graph_nodes": [
                    {"name": "run", "module": "b.py"},
                    {"name": "helper", "module": "c.py"},
                ],
                "calls": [{"caller": "b.py:run", "callee": "helper"}],
                "top_level_sites": {},
                "findings": [],
                "parse_failures": [],
            }
            rep2 = rep1.replace("| `entry` | `b.py:run` |", "| `b.py:run` | `helper` |")
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex2))
            S.write(repo, RUN + "/report.md", rep2)
            code2, out2, err2 = _run_report_check_cli(repo)
            self.assertEqual(code2, 0, out2 + err2)

            # Case 3: bare callee run
            ex3 = {
                "marks": [],
                "graph_nodes": [{"name": "run", "module": "b.py"}],
                "calls": [{"caller": "entry", "callee": "run"}],
                "top_level_sites": {},
                "findings": [],
                "parse_failures": [],
            }
            rep3 = rep1.replace("`b.py:run`", "`run`")
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex3))
            S.write(repo, RUN + "/report.md", rep3)
            code3, out3, err3 = _run_report_check_cli(repo)
            self.assertEqual(code3, 0, out3 + err3)

    def test_graph_fixed_rejects_cross_module_and_moduleless_mismatch(self):
        """R-CW340-027 (T-04, T-07): updating a.py run must reject graph fixed on b.py:run, and moduleless orphan rejects b.py:orphan."""
        graph_after = (
            "# Graph\n\n## Nodes\n\n"
            "run\nreq: R-1\nin: int x\nout: int y\nmodule: a.py\n\n"
            "orphan\nreq: R-1\nin: int x\nout: int y\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/graph-after.md", graph_after)

            # Disambiguated caller mismatch: b.py:run vs updated a.py:run
            ex_caller = {
                "marks": [],
                "graph_nodes": [
                    {"name": "run", "module": "a.py"},
                    {"name": "run", "module": "b.py"},
                    {"name": "helper", "module": "c.py"},
                ],
                "calls": [{"caller": "b.py:run", "callee": "helper"}],
                "top_level_sites": {},
                "findings": [],
                "parse_failures": [],
            }
            rep_caller = (
                "## Callers\n\n| caller | callee | ruling |\n|---|---|---|\n"
                "| `b.py:run` | `helper` | graph fixed |\n\n"
                "## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n"
            )
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex_caller))
            S.write(repo, RUN + "/report.md", rep_caller)
            code1, out1, err1 = _run_report_check_cli(repo)
            self.assertEqual(code1, 1, out1 + err1)
            self.assertIn("graph-after.md has no node of that name", out1)

            # Positive companion: matching a.py:run passes cleanly.
            ex_match = dict(ex_caller, calls=[{"caller": "a.py:run", "callee": "helper"}])
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex_match))
            S.write(repo, RUN + "/report.md", rep_caller.replace("b.py:run", "a.py:run"))
            code_ok, out_ok, err_ok = _run_report_check_cli(repo)
            self.assertEqual(code_ok, 0, out_ok + err_ok)

            # Disambiguated callee mismatch: b.py:run vs updated a.py:run
            ex_callee = dict(ex_caller, calls=[{"caller": "entry", "callee": "b.py:run"}])
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex_callee))
            S.write(repo, RUN + "/report.md", rep_caller.replace("| `b.py:run` | `helper` |", "| `entry` | `b.py:run` |"))
            code2, out2, err2 = _run_report_check_cli(repo)
            self.assertEqual(code2, 1, out2 + err2)
            self.assertIn("graph-after.md has no node of that name", out2)

            # Moduleless orphan in graph-after.md must NOT match b.py:orphan or None:orphan.
            ex_orphan = {
                "marks": [],
                "graph_nodes": [{"name": "orphan", "module": "b.py"}],
                "calls": [{"caller": "entry", "callee": "b.py:orphan"}],
                "top_level_sites": {},
                "findings": [],
                "parse_failures": [],
            }
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex_orphan))
            S.write(repo, RUN + "/report.md", rep_caller.replace("| `b.py:run` | `helper` |", "| `entry` | `b.py:orphan` |"))
            code3, out3, err3 = _run_report_check_cli(repo)
            self.assertEqual(code3, 1, out3 + err3)
            self.assertIn("graph-after.md has no node of that name", out3)

            none_gaps = report_check.ruling_gaps(
                "Callers",
                [{"caller": "entry", "callee": "None:orphan", "ruling": "graph fixed"}],
                report_check.CALLER_WORDS,
                set(),
                {"run", "a.py:run", "orphan"},
                "caller",
                "callee",
            )
            self.assertTrue(any("graph-after.md has no node of that name" in g for g in none_gaps), none_gaps)

    def test_graph_fixed_rejects_numeric_site_collision(self):
        """R-CW340-027 (T-04): bogus numeric node '5' in module gauges/report.py must not let site gauges/report.py:5 pass graph fixed."""
        graph_after = (
            "# Graph\n\n## Nodes\n\n"
            "5\nreq: R-1\nin: int x\nout: int y\nmodule: gauges/report.py\n\n"
            "run\nreq: R-2\nin: int x\nout: int y\nmodule: b.py\n"
        )
        ex = {
            "marks": [],
            "graph_nodes": [
                {"name": "classify", "module": "gauges/alarms.py"},
                {"name": "run", "module": "b.py"},
            ],
            "calls": [],
            "top_level_sites": {
                "classify": ["gauges/report.py:5"],
                "b.py:run": ["app.py:7"],
            },
            "findings": [],
            "parse_failures": [],
        }
        rep = (
            "## Callers\n\n| caller | callee | ruling |\n|---|---|---|\n"
            "| `gauges/report.py:5` | `classify` | graph fixed |\n"
            "| `app.py:7` | `b.py:run` | graph fixed |\n\n"
            "## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/graph-after.md", graph_after)
            S.write(repo, RUN + "/extract/extract.json", json.dumps(ex))
            S.write(repo, RUN + "/report.md", rep)
            code, out, err = _run_report_check_cli(repo)
            self.assertEqual(code, 1, out + err)
            self.assertIn("gauges/report.py:5 | classify: `graph fixed` but graph-after.md has no node of that name", out)
            self.assertNotIn("app.py:7 | b.py:run", out)


class RulingVocabularyDiagnosticTests(unittest.TestCase):
    """R-CW340-028: closed-word diagnostics print exact per-table allowed ruling lists."""

    def test_extractor_findings_invalid_ruling_lists_allowed_words(self):
        """R-CW340-028 (T-05): Extractor findings row with code fixed, graph fixed, or invalid word prints allowed: fits, finding <id>."""
        for bad_word in ("code fixed", "graph fixed", "ok"):
            gaps = report_check.ruling_gaps(
                "Extractor findings",
                [{"where": "gauges/alarms.py:1", "kind": "input_type_mismatch", "ruling": bad_word}],
                ("fits",),
                {"F-1"},
                None,
                "where",
                "kind",
            )
            self.assertEqual(len(gaps), 1, (bad_word, gaps))
            self.assertIn(f"ruling not one of the closed words ({bad_word!r})", gaps[0])
            self.assertIn("allowed: fits, finding <id>", gaps[0])
            allowed_part = gaps[0].split("allowed:", 1)[1]
            self.assertNotIn("code fixed", allowed_part)
            self.assertNotIn("graph fixed", allowed_part)

        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/extract/extract.json", json.dumps(BASE_EXTRACT))
            for bad_word in ("code fixed", "graph fixed", "ok"):
                S.write(repo, RUN + "/report.md", REPORT_WITH_DRIFT.replace("finding F-1", bad_word))
                code, out, err = _run_report_check_cli(repo)
                self.assertEqual(code, 1, out + err)
                self.assertIn(f"ruling not one of the closed words ({bad_word!r})", out)
                self.assertIn("allowed: fits, finding <id>", out)

    def test_callers_invalid_ruling_lists_allowed_words(self):
        """R-CW340-028 (T-06): Callers row with invalid word prints allowed: fits, code fixed, graph fixed, finding <id>."""
        for bad_word in ("ok", "Fits"):
            gaps = report_check.ruling_gaps(
                "Callers",
                [{"caller": "gauges/report.py:5", "callee": "classify", "ruling": bad_word}],
                report_check.CALLER_WORDS,
                {"F-1"},
                None,
                "caller",
                "callee",
            )
            self.assertEqual(len(gaps), 1, (bad_word, gaps))
            self.assertIn(f"ruling not one of the closed words ({bad_word!r})", gaps[0])
            self.assertIn("allowed: fits, code fixed, graph fixed, finding <id>", gaps[0])

        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/extract/extract.json", json.dumps(BASE_EXTRACT))
            S.write(repo, RUN + "/report.md", REPORT_WITH_DRIFT.replace("| fits |", "| ok |"))
            code, out, err = _run_report_check_cli(repo)
            self.assertEqual(code, 1, out + err)
            self.assertIn("ruling not one of the closed words ('ok')", out)
            self.assertIn("allowed: fits, code fixed, graph fixed, finding <id>", out)


class ReportMdProseAndFencesAllowedTests(unittest.TestCase):
    """R-CW340-029: inline-pipe prose, blockquotes, horizontal rules, setext underlines, and closed fences outside sections."""

    def test_report_md_allows_inline_pipe_prose_outside_sections(self):
        """R-CW340-029 (T-09, T-12): prose outside the three sections containing inline pipe union syntax emits zero gaps."""
        text = (
            GOOD_REPORT.replace(
                "Prose is allowed here.",
                "Returns int | None when missing.\nType `str | int` is normalized.",
            )
            + "\n## Notes\n\nAccepts list[str] | tuple[str, ...] | None without drift.\n"
        )
        _, outside, split_gaps = report_md.split_sections(text.splitlines())
        self.assertEqual(outside, [])
        self.assertEqual(split_gaps, [])
        tables, gaps = report_md.parse(text)
        self.assertEqual(gaps, [])
        self.assertEqual(len(tables["Callers"]), 1)

    def test_report_md_allows_blockquote_inline_pipe_prose(self):
        """R-CW340-029 (T-09): blockquote prose containing inline pipe text outside sections emits zero gaps."""
        text = (
            GOOD_REPORT.replace(
                "Prose is allowed here.",
                "> Returns int | None when missing.\n> > Nested note about str | bytes.",
            )
            + "\n## Notes\n\n> Quoted union `int | float`.\n"
        )
        _, outside, split_gaps = report_md.split_sections(text.splitlines())
        self.assertEqual(outside, [])
        self.assertEqual(split_gaps, [])
        _, gaps = report_md.parse(text)
        self.assertEqual(gaps, [])

    def test_report_md_allows_horizontal_rules_and_setext_underlines(self):
        """R-CW340-029 (T-09, T-12): bare horizontal rules and setext underlines without pipes emit zero gaps."""
        text = (
            GOOD_REPORT.replace(
                "Prose is allowed here.",
                "Summary | overview\n---\n\n-----\n\nReturns int | None.\n\n---   \n\n> ---",
            )
            + "\n## Notes\n\nSection title\n---\n\n---\n"
        )
        _, outside, split_gaps = report_md.split_sections(text.splitlines())
        self.assertEqual(outside, [], "bare --- horizontal rules and setext underlines must never match as GFM table separators")
        self.assertEqual(split_gaps, [])
        _, gaps = report_md.parse(text)
        self.assertEqual(gaps, [])

    def test_report_md_allows_closed_fenced_blocks_with_pipes_and_headings(self):
        """R-CW340-029 (T-09, T-12): closed backtick and tilde code fences holding pipe tables and ## headings emit zero gaps."""
        fenced_before = (
            "```python\n"
            "# example snippet\n"
            "| a | b |\n"
            "|---|---|\n"
            "## Callers\n"
            "## Extractor findings\n"
            "## Findings\n"
            "```\n\n"
            "~~~markdown\n"
            "a | b\n"
            "-|-\n"
            "1 | 2\n"
            "## Callers\n"
            "~~~\n"
        )
        fenced_after = (
            "\n## Notes\n\n"
            "   ```txt\n"
            "| indented | fence |\n"
            "## Findings\n"
            "   ````   \n"
        )
        text = GOOD_REPORT.replace("Prose is allowed here.", fenced_before) + fenced_after
        _, outside, split_gaps = report_md.split_sections(text.splitlines())
        self.assertEqual(outside, [])
        self.assertEqual(split_gaps, [])
        tables, gaps = report_md.parse(text)
        self.assertEqual(gaps, [])
        self.assertEqual(len(tables["Callers"]), 1)
        self.assertEqual(len(tables["Findings"]), 1)


class ReportMdHostileTablesAndFencesTests(unittest.TestCase):
    """R-CW340-030: hidden tables and malformed/unclosed CommonMark 4.5 fences outside sections are rejected."""

    def test_report_md_rejects_leading_pipe_indented_and_blockquote_rows(self):
        """R-CW340-030 (T-10, F-10, F-11, F-14): leading-pipe rows (0-3 spaces, blockquote with space or tab, and list containers) emit exact deduplicated ascending outside-table gaps; list-indented fences and non-CommonMark vertical whitespace cannot hide tables."""
        prose = "Returns int | None when missing."
        r1 = "| a | b |"
        r1_sep = "|---|---|"
        r1_body = "| 1 | 2 |"
        r2 = "  | c | d |"
        r3 = "   | e | f |"
        r4 = "> | g | h |"
        r5 = "> > | i | j |"
        r6 = ">\t| k | l |"
        block = "\n".join([prose, "", r1, r1_sep, r1_body, "", r2, r3, r4, r5, r6])
        text = GOOD_REPORT + "\n## Notes\n\n" + block + "\n"

        expected = [_line_of(text, row) for row in (r1, r1_sep, r1_body, r2, r3, r4, r5, r6)]
        prose_ln = _line_of(text, prose)

        _, outside, split_gaps = report_md.split_sections(text.splitlines())
        self.assertEqual(split_gaps, [])
        self.assertEqual(outside, sorted(set(expected)))
        self.assertNotIn(prose_ln, outside)

        _, gaps = report_md.parse(text)
        self.assertEqual(
            gaps,
            [f"line {ln}: a `|` line outside the three tables" for ln in expected],
        )

        list_tbl = GOOD_REPORT + "\n## Notes\n\n10. a | b\n    -|-\n    1 | 2\n\n- outer\n    - c | d\n      -|-\n      3 | 4\n\n>\te | f\n>\t-|-\n>\t5 | 6\n"
        _, list_gaps = report_md.parse(list_tbl)
        self.assertEqual(len(list_gaps), 9, list_gaps)

        list_fence = GOOD_REPORT + "\n## Notes\n\n- item\n  ```\n| a | b |\n|---|---|\n| 1 | 2 |\n```\n"
        _, lf_gaps = report_md.parse(list_fence)
        self.assertTrue(any("outside the three tables" in g for g in lf_gaps), lf_gaps)

        u2028_open = GOOD_REPORT + "\n## Notes\n\nProse\u2028```\n| a | b |\n```\n"
        _, u2028_gaps = report_md.parse(u2028_open)
        self.assertTrue(any("outside the three tables" in g for g in u2028_gaps), u2028_gaps)
        ff_close = GOOD_REPORT + "\n## Notes\n\n```\n| a | b |\n```\x0cnot-closing\n"
        _, ff_gaps = report_md.parse(ff_close)
        self.assertTrue(any("unclosed code fence" in g for g in ff_gaps), ff_gaps)

    def test_report_md_rejects_gfm_pipeless_one_and_two_dash_tables(self):
        """R-CW340-030 (T-10, T-13): GFM 1-dash and 2-dash pipe-less tables (plain and blockquoted) flag header, separator, and all body rows."""
        # Plain 1-dash table with 2 body rows; adjacent inline pipe prose separated by blank line stays allowed.
        prose = "Returns int | None."
        h1, s1, b1, b2 = "a | b", "-|-", "1 | 2", "3 | 4"
        text1 = GOOD_REPORT + "\n## Notes\n\n" + "\n".join([prose, "", h1, s1, b1, b2]) + "\n"
        exp1 = [_line_of(text1, ln) for ln in (h1, s1, b1, b2)]
        prose1_ln = _line_of(text1, prose)

        _, outside1, split_gaps1 = report_md.split_sections(text1.splitlines())
        self.assertEqual(split_gaps1, [])
        self.assertEqual(outside1, exp1, "all 4 lines (header, 1-dash sep, row 1, row 2) must be flagged in ascending order")
        self.assertNotIn(prose1_ln, outside1)
        _, gaps1 = report_md.parse(text1)
        self.assertEqual(gaps1, [f"line {n}: a `|` line outside the three tables" for n in exp1])

        # Blockquoted 2-dash table with alignment colons and 2 body rows.
        qprose = "> Returns str | int."
        qh, qs, qb1, qb2 = "> col1 | col2", "> :--|--:", "> x1 | y1", "> x2 | y2"
        text2 = GOOD_REPORT + "\n## Notes\n\n" + "\n".join([qprose, ">", qh, qs, qb1, qb2]) + "\n"
        exp2 = [_line_of(text2, ln) for ln in (qh, qs, qb1, qb2)]
        qprose_ln = _line_of(text2, qprose)

        _, outside2, split_gaps2 = report_md.split_sections(text2.splitlines())
        self.assertEqual(split_gaps2, [])
        self.assertEqual(outside2, exp2)
        self.assertNotIn(qprose_ln, outside2)
        _, gaps2 = report_md.parse(text2)
        self.assertEqual(gaps2, [f"line {n}: a `|` line outside the three tables" for n in exp2])

        # Deduplication check on a leading-pipe table with separator row.
        lh, ls, lb1, lb2 = "| h1 | h2 |", "|---|---|", "| v1 | v2 |", "| v3 | v4 |"
        text3 = GOOD_REPORT + "\n## Notes\n\n" + "\n".join([lh, ls, lb1, lb2]) + "\n"
        exp3 = [_line_of(text3, ln) for ln in (lh, ls, lb1, lb2)]
        _, outside3, _ = report_md.split_sections(text3.splitlines())
        self.assertEqual(outside3, exp3)

    def test_report_md_rejects_inline_triple_backtick_fence_bypass(self):
        """R-CW340-030 (T-10): inline ```x``` is not a CommonMark fence opener so following pipe row and trailing ``` are both flagged."""
        inline_ticks = "```x```"
        hidden_row = "| a | b |"
        trailing_fence = "```"
        text = GOOD_REPORT + "\n## Notes\n\n" + "\n".join([inline_ticks, hidden_row, trailing_fence]) + "\n"
        row_ln = _line_of(text, hidden_row)
        trail_ln = _line_of(text, trailing_fence)
        eof_ln = len(text.splitlines())

        _, outside, split_gaps = report_md.split_sections(text.splitlines())
        self.assertIn(row_ln, outside, "inline triple-backtick text must not hide the following table row")
        self.assertTrue(
            _has_line_numbered_fence_gap(split_gaps, {trail_ln, eof_ln}),
            f"trailing ``` opens an unclosed fence and must emit a line-numbered gap: {split_gaps}",
        )

        _, gaps = report_md.parse(text)
        self.assertIn(f"line {row_ln}: a `|` line outside the three tables", gaps)
        self.assertTrue(_has_line_numbered_fence_gap(gaps, {trail_ln, eof_ln}), gaps)

    def test_report_md_enforces_commonmark_fence_closing_rules(self):
        """R-CW340-030 (T-10, T-11): 4-backtick opener not closed by 3 backticks, mismatched tilde closer, and info-text closer stay unclosed."""
        cases = (
            ("four_ticks_vs_three", "````", "```"),
            ("backtick_vs_tilde", "```", "~~~"),
            ("closer_with_info_text", "```", "```python"),
        )
        for label, opener, bad_closer in cases:
            text = GOOD_REPORT + "\n## Notes\n\n" + opener + "\n| a | b |\n" + bad_closer + "\n"
            open_ln = _line_of(text, opener)
            eof_ln = len(text.splitlines())
            _, _, split_gaps = report_md.split_sections(text.splitlines())
            self.assertTrue(
                _has_line_numbered_fence_gap(split_gaps, {open_ln, eof_ln}),
                f"{label}: expected unclosed-fence gap, got {split_gaps}",
            )
            _, gaps = report_md.parse(text)
            self.assertTrue(
                _has_line_numbered_fence_gap(gaps, {open_ln, eof_ln}),
                f"{label}: expected unclosed-fence gap from parse, got {gaps}",
            )

        # Positive companion: 4-backtick opener containing 3-backtick inner line closed by 4 backticks passes cleanly.
        closed_four = GOOD_REPORT + "\n## Notes\n\n````\n```\n| a | b |\n````\n"
        self.assertEqual(report_md.parse(closed_four)[1], [])

    def test_report_md_four_space_indent_does_not_open_fence(self):
        """R-CW340-030 (T-10): 4-space indented ``` does not open a fence per CommonMark 4.5, so following pipe row is flagged."""
        prose = "Returns int | None."
        indented = "    ```"
        hidden_row = "| a | b |"
        text = GOOD_REPORT + "\n## Notes\n\n" + "\n".join([prose, "", indented, hidden_row]) + "\n"
        row_ln = _line_of(text, hidden_row)
        prose_ln = _line_of(text, prose)

        _, outside, split_gaps = report_md.split_sections(text.splitlines())
        self.assertEqual(outside, [row_ln])
        self.assertNotIn(prose_ln, outside)
        self.assertFalse(_has_line_numbered_fence_gap(split_gaps), split_gaps)

        _, gaps = report_md.parse(text)
        self.assertEqual(gaps, [f"line {row_ln}: a `|` line outside the three tables"])

    def test_report_md_unclosed_eof_fence_and_fence_inside_section_fail(self):
        """R-CW340-030 (T-11): unclosed EOF fence emits line-numbered gap; fence inside ## Callers still fails read_table."""
        for opener in ("```python", "~~~"):
            text = GOOD_REPORT + f"\n## Notes\n\n{opener}\nx = 1\n"
            open_ln = _line_of(text, opener)
            eof_ln = len(text.splitlines())
            _, _, split_gaps = report_md.split_sections(text.splitlines())
            self.assertTrue(
                _has_line_numbered_fence_gap(split_gaps, {open_ln, eof_ln}),
                f"{opener}: expected unclosed-fence gap, got {split_gaps}",
            )
            _, gaps = report_md.parse(text)
            self.assertTrue(_has_line_numbered_fence_gap(gaps, {open_ln, eof_ln}), gaps)

        # Fence markers inside ## Callers must NOT suppress read_table validation.
        fenced_section = GOOD_REPORT.replace(
            "| caller | callee | ruling |",
            "```\n| caller | callee | ruling |",
        ).replace(
            "| `gauges/report.py:5` | `classify` | fits |",
            "| `gauges/report.py:5` | `classify` | fits |\n```",
        )
        _, sec_gaps = report_md.parse(fenced_section)
        self.assertTrue(
            any("header must be exactly" in g or "not a row of `## Callers`" in g for g in sec_gaps),
            sec_gaps,
        )

        # Also test a trailing fence inside ## Callers after a valid row.
        trailing_inside = GOOD_REPORT.replace(
            "| `gauges/report.py:5` | `classify` | fits |\n",
            "| `gauges/report.py:5` | `classify` | fits |\n```\n| `a` | `b` | fits |\n```\n",
        )
        _, sec_gaps2 = report_md.parse(trailing_inside)
        self.assertTrue(any("not a row of `## Callers`" in g for g in sec_gaps2), sec_gaps2)


class DocstringOnlyExcludedTests(unittest.TestCase):
    """R-CW340-031: docstring-only diffs in sync, async, nested defs/classes, and docstring-only bodies are excluded at stage C."""

    def _init_src_repo(self, tmp, rel, initial_src):
        repo = os.path.join(tmp, "repo")
        _init_git_repo(repo)
        S.write(repo, RUN + "/.keep", "")
        S.write(repo, rel, initial_src)
        S.commit(repo, "base")
        return repo, S.git(repo, "rev-parse", "HEAD")

    def _dumps_and_changed(self, repo, base, rel):
        cw = _load_codewire_extract_no_pyc()
        prev_cw = example_check.cw
        example_check.cw = cw
        try:
            with _in_dir(repo):
                old_d, old_fault = example_check.def_dumps(base, rel)
                new_d, new_fault = example_check.def_dumps("HEAD", rel)
                changed, gaps = example_check.changed_defs(RUN, base)
        finally:
            example_check.cw = prev_cw
        return old_d, old_fault, new_d, new_fault, changed, gaps

    def test_docstring_only_sync_and_async_excluded_and_ast_unmutated(self):
        """R-CW340-031 (T-14): adding, editing, or removing leading docstrings of sync/async defs keeps def_dumps equal without mutating AST."""
        rel = "pkg/mod.py"
        v_no_doc = (
            "def sync_fn(x: int) -> int:\n"
            "    return x + 1\n\n"
            "async def async_fn(x: int) -> int:\n"
            "    return x + 2\n"
        )
        v_with_doc = (
            "def sync_fn(x: int) -> int:\n"
            "    \"\"\"Sync doc v1.\"\"\"\n"
            "    return x + 1\n\n"
            "async def async_fn(x: int) -> int:\n"
            "    \"\"\"Async doc v1.\"\"\"\n"
            "    return x + 2\n"
        )
        v_edited_doc = v_with_doc.replace("v1", "v2")

        with tempfile.TemporaryDirectory() as tmp:
            repo, base = self._init_src_repo(tmp, rel, v_no_doc)

            # 1) Add leading docstrings.
            S.write(repo, rel, v_with_doc)
            S.commit(repo, "add docstrings")
            old_d, f1, new_d, f2, changed, gaps = self._dumps_and_changed(repo, base, rel)
            self.assertEqual((f1, f2, gaps), (None, None, []))
            self.assertEqual(new_d, old_d)
            self.assertEqual(changed, [])

            # Verify def_dumps does NOT mutate the shared AST returned by ast.parse.
            cw = _load_codewire_extract_no_pyc()
            prev_cw = example_check.cw
            example_check.cw = cw
            captured = []
            real_parse = ast.parse

            def spy_parse(*args, **kwargs):
                tree = real_parse(*args, **kwargs)
                captured.append((tree, ast.dump(tree)))
                return tree

            try:
                with _in_dir(repo), mock.patch.object(ast, "parse", side_effect=spy_parse):
                    _, fault = example_check.def_dumps("HEAD", rel)
                    self.assertIsNone(fault)
            finally:
                example_check.cw = prev_cw

            self.assertTrue(captured, "ast.parse must have been invoked by def_dumps")
            for tree, before_dump in captured:
                self.assertEqual(
                    ast.dump(tree),
                    before_dump,
                    "def_dumps must deep-copy defs and never mutate the shared AST in place",
                )

            # 2) Edit leading docstrings.
            rev_with_doc = S.git(repo, "rev-parse", "HEAD")
            S.write(repo, rel, v_edited_doc)
            S.commit(repo, "edit docstrings")
            old_d, f1, new_d, f2, changed, gaps = self._dumps_and_changed(repo, rev_with_doc, rel)
            self.assertEqual((f1, f2, gaps), (None, None, []))
            self.assertEqual(new_d, old_d)
            self.assertEqual(changed, [])

            # 3) Remove leading docstrings.
            rev_edited = S.git(repo, "rev-parse", "HEAD")
            S.write(repo, rel, v_no_doc)
            S.commit(repo, "remove docstrings")
            old_d, f1, new_d, f2, changed, gaps = self._dumps_and_changed(repo, rev_edited, rel)
            self.assertEqual((f1, f2, gaps), (None, None, []))
            self.assertEqual(new_d, old_d)
            self.assertEqual(changed, [])

    def test_docstring_only_nested_def_and_class_in_branches_excluded(self):
        """R-CW340-031 (T-14, F-12, F-14): adding, editing, and removing docstrings on nested defs and classes across if/try/with/for/match keeps def_dumps equal; deep 300-term expression chains do not hit RecursionError."""
        rel = "pkg/nested.py"
        v1 = (
            "def outer(flag: bool, ctx, items, kind):\n"
            "    \"\"\"Outer v1.\"\"\"\n"
            "    def inner():\n"
            "        \"\"\"Inner v1.\"\"\"\n"
            "        return 1\n"
            "    async def ainner():\n"
            "        return 2\n"
            "    class Local:\n"
            "        def method(self):\n"
            "            \"\"\"Method v1.\"\"\"\n"
            "            return 3\n"
            "    if flag:\n"
            "        def in_if():\n"
            "            \"\"\"If fn v1.\"\"\"\n"
            "            return 4\n"
            "    try:\n"
            "        class InTry:\n"
            "            \"\"\"Try cls v1.\"\"\"\n"
            "            def tm(self):\n"
            "                \"\"\"Try method v1.\"\"\"\n"
            "                return 5\n"
            "    except RuntimeError:\n"
            "        pass\n"
            "    with ctx:\n"
            "        def in_with():\n"
            "            return 6\n"
            "    for _ in items:\n"
            "        class InFor:\n"
            "            \"\"\"For cls v1.\"\"\"\n"
            "            def fm(self):\n"
            "                return 7\n"
            "    match kind:\n"
            "        case 1:\n"
            "            def in_match():\n"
            "                \"\"\"Match fn v1.\"\"\"\n"
            "                return 8\n"
            "    return inner, ainner, Local\n"
            "def deep_sum(x):\n"
            "    \"\"\"Deep v1.\"\"\"\n"
            "    return " + " + ".join(["x"] * 300) + "\n"
        )
        v2 = (
            "def outer(flag: bool, ctx, items, kind):\n"
            "    def inner():\n"
            "        \"\"\"Inner v2 updated.\"\"\"\n"
            "        return 1\n"
            "    async def ainner():\n"
            "        \"\"\"AInner added in v2.\"\"\"\n"
            "        return 2\n"
            "    class Local:\n"
            "        \"\"\"Class added in v2.\"\"\"\n"
            "        def method(self):\n"
            "            return 3\n"
            "    if flag:\n"
            "        def in_if():\n"
            "            return 4\n"
            "    try:\n"
            "        class InTry:\n"
            "            def tm(self):\n"
            "                \"\"\"Try method v2.\"\"\"\n"
            "                return 5\n"
            "    except RuntimeError:\n"
            "        pass\n"
            "    with ctx:\n"
            "        def in_with():\n"
            "            \"\"\"With fn added in v2.\"\"\"\n"
            "            return 6\n"
            "    for _ in items:\n"
            "        class InFor:\n"
            "            def fm(self):\n"
            "                \"\"\"For method added in v2.\"\"\"\n"
            "                return 7\n"
            "    match kind:\n"
            "        case 1:\n"
            "            def in_match():\n"
            "                \"\"\"Match fn v2.\"\"\"\n"
            "                return 8\n"
            "    return inner, ainner, Local\n"
            "def deep_sum(x):\n"
            "    \"\"\"Deep v2.\"\"\"\n"
            "    return " + " + ".join(["x"] * 300) + "\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = self._init_src_repo(tmp, rel, v1)
            S.write(repo, rel, v2)
            S.commit(repo, "edit nested docstrings")
            old_d, f1, new_d, f2, changed, gaps = self._dumps_and_changed(repo, base, rel)
            self.assertEqual((f1, f2, gaps), (None, None, []))
            self.assertEqual(new_d, old_d)
            self.assertEqual(changed, [])

    def test_docstring_only_body_edit_excluded(self):
        """R-CW340-031 (T-14): editing only the docstring of a docstring-only function keeps def_dumps identical."""
        rel = "pkg/stubs.py"
        v1 = "def stub():\n    \"\"\"Original docstring-only body.\"\"\"\n"
        v2 = "def stub():\n    \"\"\"Rewritten docstring-only body.\"\"\"\n"
        with tempfile.TemporaryDirectory() as tmp:
            repo, base = self._init_src_repo(tmp, rel, v1)
            S.write(repo, rel, v2)
            S.commit(repo, "edit docstring-only function")
            old_d, f1, new_d, f2, changed, gaps = self._dumps_and_changed(repo, base, rel)
            self.assertEqual((f1, f2, gaps), (None, None, []))
            self.assertEqual(new_d, old_d)
            self.assertEqual(changed, [])

    def test_stage_c_docstring_only_commit_and_mixed_commit(self):
        """R-CW340-031 (T-16): docstring-only commit yields empty changed_defs and stage C 'nothing changed since base'; mixed commit reports only real changed def."""
        with tempfile.TemporaryDirectory() as tmp:
            toy = os.path.join(tmp, "toy")
            base = _build_gauges_toy(toy)

            # Commit 1: docstring-only edit on classify.
            doc_alarms = (
                "def classify(reading: float, limit: float) -> str:\n"
                "    \"\"\"Return ALARM at or above limit.\"\"\"\n"
                "    return \"ALARM\" if reading >= limit else \"OK\"\n"
            )
            S.write(toy, "gauges/alarms.py", doc_alarms)
            S.commit(toy, "docstring only")

            code1, out1, err1 = _run_example_check_cli(toy, stage="C", base=base)
            self.assertEqual(code1, 1, out1 + err1)
            self.assertIn("nothing changed since base", out1)
            self.assertIn('COUNTS {"changed": 0}', out1)
            self.assertEqual(out1.splitlines()[-1], "example_check: changed 0 · 1 gap(s) · FAIL")

            # Commit 2: docstring-only edit on classify + real edit on write_alarms.
            S.write(toy, "gauges/alarms.py", doc_alarms.replace("at or above", "at/above"))
            S.write(toy, "gauges/store.py", T.STORE.replace("count += 1", "count = count + 1"))
            S.commit(toy, "mixed docstring and code edit")

            cw = _load_codewire_extract_no_pyc()
            prev_cw = example_check.cw
            example_check.cw = cw
            try:
                with _in_dir(toy):
                    defs, c_gaps = example_check.changed_defs(RUN, base)
            finally:
                example_check.cw = prev_cw
            self.assertEqual(c_gaps, [])
            self.assertEqual(defs, [("gauges/store.py", "write_alarms")])

            code2, out2, err2 = _run_example_check_cli(toy, stage="C", base=base)
            self.assertEqual(code2, 0, out2 + err2)
            self.assertIn('COUNTS {"changed": 1}', out2)
            self.assertEqual(out2.splitlines()[-1], "example_check: changed 1 · 0 gap(s) · PASS")


class NonDocstringEditsIncludedTests(unittest.TestCase):
    """R-CW340-032: all non-docstring edits remain detected in def_dumps and changed_defs at stage C."""

    def _diff_module(self, v1, v2, rel="pkg/mod.py"):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/.keep", "")
            S.write(repo, rel, v1)
            S.commit(repo, "base")
            base = S.git(repo, "rev-parse", "HEAD")
            S.write(repo, rel, v2)
            S.commit(repo, "edit")

            cw = _load_codewire_extract_no_pyc()
            prev_cw = example_check.cw
            example_check.cw = cw
            try:
                with _in_dir(repo):
                    old_d, f1 = example_check.def_dumps(base, rel)
                    new_d, f2 = example_check.def_dumps("HEAD", rel)
                    changed, gaps = example_check.changed_defs(RUN, base)
            finally:
                example_check.cw = prev_cw
            self.assertEqual((f1, f2, gaps), (None, None, []))
            return old_d, new_d, changed

    def test_second_string_statement_top_level_and_nested_included(self):
        """R-CW340-032 (T-15): editing a second string statement in top-level or nested function must be included in changed_defs."""
        v1 = (
            "def top():\n"
            "    \"\"\"doc\"\"\"\n"
            "    \"second\"\n"
            "    return 1\n\n"
            "def outer():\n"
            "    \"\"\"outer doc\"\"\"\n"
            "    def inner():\n"
            "        \"\"\"inner doc\"\"\"\n"
            "        \"nested second\"\n"
            "        return 2\n"
            "    return inner\n"
        )
        v2 = v1.replace('"second"', '"second edited"').replace('"nested second"', '"nested second edited"')
        old_d, new_d, changed = self._diff_module(v1, v2)
        self.assertNotEqual(old_d["top"], new_d["top"])
        self.assertNotEqual(old_d["outer"], new_d["outer"])
        self.assertEqual(set(changed), {("pkg/mod.py", "top"), ("pkg/mod.py", "outer")})

    def test_leading_bytes_fstring_and_ellipsis_included(self):
        """R-CW340-032 (T-15): leading bytes, f-string (JoinedStr), and ellipsis at body[0] must never be stripped as docstrings."""
        v1 = (
            "def f_bytes():\n"
            "    b\"v1\"\n"
            "    return 1\n\n"
            "def f_fstr(x):\n"
            "    f\"{x}1\"\n"
            "    return x\n\n"
            "def f_ellipsis():\n"
            "    ...\n\n"
            "def f_ellipsis_body():\n"
            "    ...\n"
            "    return 1\n"
        )
        v2 = (
            "def f_bytes():\n"
            "    b\"v2\"\n"
            "    return 1\n\n"
            "def f_fstr(x):\n"
            "    f\"{x}2\"\n"
            "    return x\n\n"
            "def f_ellipsis():\n"
            "    pass\n\n"
            "def f_ellipsis_body():\n"
            "    return 1\n"
        )
        old_d, new_d, changed = self._diff_module(v1, v2)
        for name in ("f_bytes", "f_fstr", "f_ellipsis", "f_ellipsis_body"):
            self.assertNotEqual(old_d[name], new_d[name], name)
        self.assertEqual(
            set(changed),
            {
                ("pkg/mod.py", "f_bytes"),
                ("pkg/mod.py", "f_fstr"),
                ("pkg/mod.py", "f_ellipsis"),
                ("pkg/mod.py", "f_ellipsis_body"),
            },
        )

    def test_assigned_and_returned_string_literals_included(self):
        """R-CW340-032 (T-15): changing an assigned or returned string literal must be included in changed_defs."""
        v1 = (
            "def assign_str():\n"
            "    \"\"\"doc\"\"\"\n"
            "    msg = \"old\"\n"
            "    return msg\n\n"
            "def return_str():\n"
            "    \"\"\"doc\"\"\"\n"
            "    return \"old\"\n"
        )
        v2 = v1.replace('"old"', '"new"')
        _, _, changed = self._diff_module(v1, v2)
        self.assertEqual(set(changed), {("pkg/mod.py", "assign_str"), ("pkg/mod.py", "return_str")})

    def test_type_annotation_edit_included(self):
        """R-CW340-032 (T-15): changing a parameter or return type annotation must be included in changed_defs."""
        v1 = (
            "def param_ann(x: int) -> str:\n"
            "    \"\"\"doc\"\"\"\n"
            "    return str(x)\n\n"
            "def ret_ann(x: int) -> str:\n"
            "    \"\"\"doc\"\"\"\n"
            "    return str(x)\n"
        )
        v2 = (
            "def param_ann(x: float) -> str:\n"
            "    \"\"\"doc\"\"\"\n"
            "    return str(x)\n\n"
            "def ret_ann(x: int) -> object:\n"
            "    \"\"\"doc\"\"\"\n"
            "    return str(x)\n"
        )
        _, _, changed = self._diff_module(v1, v2)
        self.assertEqual(set(changed), {("pkg/mod.py", "param_ann"), ("pkg/mod.py", "ret_ann")})

    def test_default_value_edit_included(self):
        """R-CW340-032 (T-15): changing a parameter default value must be included in changed_defs."""
        v1 = "def thresh(limit: float = 50.0) -> float:\n    \"\"\"doc\"\"\"\n    return limit\n"
        v2 = "def thresh(limit: float = 60.0) -> float:\n    \"\"\"doc\"\"\"\n    return limit\n"
        _, _, changed = self._diff_module(v1, v2)
        self.assertEqual(changed, [("pkg/mod.py", "thresh")])

    def test_decorator_edit_included(self):
        """R-CW340-032 (T-15): changing or adding a function decorator must be included in changed_defs."""
        v1 = (
            "def dec_a(fn):\n    return fn\n\n"
            "def dec_b(fn):\n    return fn\n\n"
            "@dec_a\n"
            "def decorated():\n"
            "    \"\"\"doc\"\"\"\n"
            "    return 1\n\n"
            "def plain():\n"
            "    \"\"\"doc\"\"\"\n"
            "    return 2\n"
        )
        v2 = (
            "def dec_a(fn):\n    return fn\n\n"
            "def dec_b(fn):\n    return fn\n\n"
            "@dec_b\n"
            "def decorated():\n"
            "    \"\"\"doc\"\"\"\n"
            "    return 1\n\n"
            "@dec_a\n"
            "def plain():\n"
            "    \"\"\"doc\"\"\"\n"
            "    return 2\n"
        )
        _, _, changed = self._diff_module(v1, v2)
        self.assertEqual(set(changed), {("pkg/mod.py", "decorated"), ("pkg/mod.py", "plain")})

    def test_docstring_only_replaced_by_pass_or_return_included(self):
        """R-CW340-032 (T-15): replacing a docstring-only body with pass or return 1 must be detected at stage C."""
        v1 = (
            "def stub_pass():\n"
            "    \"\"\"only a doc\"\"\"\n\n"
            "def stub_return():\n"
            "    \"\"\"only a doc\"\"\"\n"
        )
        v2 = (
            "def stub_pass():\n"
            "    pass\n\n"
            "def stub_return():\n"
            "    return 1\n"
        )
        old_d, new_d, changed = self._diff_module(v1, v2)
        self.assertNotEqual(old_d["stub_pass"], new_d["stub_pass"])
        self.assertNotEqual(old_d["stub_return"], new_d["stub_return"])
        self.assertEqual(set(changed), {("pkg/mod.py", "stub_pass"), ("pkg/mod.py", "stub_return")})

        # Verify via full example_check.py --stage C CLI.
        with tempfile.TemporaryDirectory() as tmp:
            toy = os.path.join(tmp, "toy")
            _build_gauges_toy(toy)
            S.write(toy, "gauges/stubs.py", v1)
            S.commit(toy, "add stubs")
            base = S.git(toy, "rev-parse", "HEAD")
            S.write(toy, "gauges/stubs.py", v2)
            S.commit(toy, "replace docstring-only bodies")

            code, out, err = _run_example_check_cli(toy, stage="C", base=base)
            self.assertEqual(code, 1, out + err)
            self.assertIn('COUNTS {"changed": 2}', out)
            self.assertIn("gauges/stubs.py:stub_pass: no node", out)
            self.assertIn("gauges/stubs.py:stub_return: no node", out)


class CompatibilityAndEncodingTests(unittest.TestCase):
    """R-CW340-033: UTF-8 stdout setup, exit codes 0/1/2, COUNTS/summary formats, and backwards compatibility."""

    def test_utf8_stdout_reconfigure_preserved_all_scripts(self):
        """R-CW340-033: all stage script entry points keep UTF-8 stdout reconfigure as their first statement."""
        self.assertEqual(test_check_encoding.lacking(SKILL_ROOT), [])
        for script_name in ("extract_stage.py", "report_check.py", "example_check.py"):
            with open(os.path.join(SCRIPTS, script_name), encoding="utf-8") as f:
                self.assertTrue(
                    test_check_encoding.has_form(f.read()),
                    f"{script_name} lost its first-statement UTF-8 stdout reconfigure",
                )
        with open(os.path.abspath(__file__), encoding="utf-8") as f:
            self.assertEqual(
                test_check_encoding.unnamed_readers(f.read(), "tests/test_check_cw3_stage_fixes.py"),
                [],
            )

    def test_extract_stage_preserves_exit_codes_and_summary_format(self):
        """R-CW340-033: extract_stage preserves exit codes 0/1/2, COUNTS, summary format, and UTF-8 middle dot."""
        with tempfile.TemporaryDirectory() as tmp:
            toy = os.path.join(tmp, "toy")
            _build_gauges_toy(toy)

            # Exit 0
            c0, o0, e0 = _run_extract_stage_cli(toy)
            self.assertEqual(c0, 0, o0 + e0)
            self.assertIn('COUNTS {"drift": 0}', o0)
            self.assertEqual(o0.splitlines()[-1], "extract_stage: drift 0 · 0 gap(s) · PASS")

            # Exit 2 on invalid stage
            c2, o2, e2 = _run_extract_stage_cli(toy, stage="P")
            self.assertEqual((c2, o2), (2, ""))
            self.assertTrue(e2.strip())

            # Exit 1 on uncommitted edit + UTF-8 middle dot under cp1252
            S.write(toy, "gauges/report.py", T.REPORT + "\n# dirty\n")
            c1, o1, e1 = _run_extract_stage_cli(toy)
            self.assertEqual(c1, 1, o1 + e1)
            self.assertIn('COUNTS {"drift": 0}', o1)
            self.assertEqual(o1.splitlines()[-1], "extract_stage: drift 0 · 1 gap(s) · FAIL")

            env_cp = dict(os.environ, PYTHONIOENCODING="cp1252")
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    os.path.join(SCRIPTS, "extract_stage.py"),
                    "--stage",
                    "C",
                    "--codewire",
                    TOOLS,
                    "--run",
                    RUN,
                ],
                cwd=toy,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                env=env_cp,
            )
            self.assertEqual(p.returncode, 1)
            self.assertNotIn(b"Traceback", p.stderr)
            self.assertIn("\u00b7".encode("utf-8"), p.stdout)

    def test_report_check_and_report_md_preserve_contracts(self):
        """R-CW340-033: report_check and report_md preserve exit codes 0/1/2, summary lines, UTF-8 output, and table parsing."""
        tables, gaps = report_md.parse(GOOD_REPORT)
        self.assertEqual(gaps, [])
        self.assertEqual(
            tables["Callers"],
            [{"caller": "gauges/report.py:5", "callee": "classify", "ruling": "fits"}],
        )
        self.assertEqual(tables["Extractor findings"], [])
        self.assertTrue(any("missing the heading `## Findings`" in g for g in report_md.parse(GOOD_REPORT.split("## Findings")[0])[1]))

        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            _init_git_repo(repo)
            S.write(repo, RUN + "/report.md", REPORT_WITH_DRIFT)
            S.write(repo, RUN + "/extract/extract.json", json.dumps(BASE_EXTRACT))

            # Exit 0
            c0, o0, e0 = _run_report_check_cli(repo)
            self.assertEqual(c0, 0, o0 + e0)
            self.assertIn('COUNTS {"callers": 1}', o0)
            self.assertEqual(o0.splitlines()[-1], "report_check: callers 1 · 0 gap(s) · PASS")

            # Exit 2 on invalid stage
            c2, o2, e2 = _run_report_check_cli(repo, stage="P")
            self.assertEqual((c2, o2), (2, ""))
            self.assertTrue(e2.strip())

            # Exit 1 on missing caller row
            S.write(repo, RUN + "/report.md", NONE_REPORT)
            c1, o1, e1 = _run_report_check_cli(repo)
            self.assertEqual(c1, 1, o1 + e1)
            self.assertIn('COUNTS {"callers": 1}', o1)
            self.assertTrue(o1.splitlines()[-1].startswith("report_check: callers 1 · "))
            self.assertTrue(o1.splitlines()[-1].endswith(" · FAIL"))

            # UTF-8 middle dot under cp1252
            env_cp = dict(os.environ, PYTHONIOENCODING="cp1252")
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    os.path.join(SCRIPTS, "report_check.py"),
                    "--stage",
                    "C",
                    "--codewire",
                    TOOLS,
                    "--run",
                    RUN,
                ],
                cwd=repo,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                env=env_cp,
            )
            self.assertEqual(p.returncode, 1)
            self.assertNotIn(b"Traceback", p.stderr)
            self.assertIn("\u00b7".encode("utf-8"), p.stdout)

    def test_example_check_preserves_exit_codes_and_summary_format(self):
        """R-CW340-033: example_check preserves exit codes 0/1/2, COUNTS, summary format, UTF-8 output, and UTF-8 BOM parsing."""
        with tempfile.TemporaryDirectory() as tmp:
            toy = os.path.join(tmp, "toy")
            base = _build_gauges_toy(toy)

            # Exit 0 on real change with UTF-8 BOM
            S.write(toy, "gauges/alarms.py", "\ufeff" + T.ALARMS.replace(">=", ">"))
            S.commit(toy, "change classify with bom")
            c0, o0, e0 = _run_example_check_cli(toy, stage="C", base=base)
            self.assertEqual(c0, 0, o0 + e0)
            self.assertIn('COUNTS {"changed": 1}', o0)
            self.assertEqual(o0.splitlines()[-1], "example_check: changed 1 · 0 gap(s) · PASS")

            # Exit 2 on missing --base for stage C
            c2, o2, e2 = _run_example_check_cli(toy, stage="C", base=None)
            self.assertEqual((c2, o2), (2, ""))
            self.assertTrue(e2.strip())

            # Exit 1 on uncovered extra function + UTF-8 middle dot under cp1252
            S.write(toy, "gauges/extra.py", "def extra():\n    return 1\n")
            S.commit(toy, "uncovered extra")
            c1, o1, e1 = _run_example_check_cli(toy, stage="C", base=base)
            self.assertEqual(c1, 1, o1 + e1)
            self.assertIn('COUNTS {"changed": 2}', o1)
            self.assertEqual(o1.splitlines()[-1], "example_check: changed 2 · 1 gap(s) · FAIL")

            env_cp = dict(os.environ, PYTHONIOENCODING="cp1252")
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    os.path.join(SCRIPTS, "example_check.py"),
                    "--stage",
                    "C",
                    "--codewire",
                    TOOLS,
                    "--run",
                    RUN,
                    "--base",
                    base,
                ],
                cwd=toy,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                env=env_cp,
            )
            self.assertEqual(p.returncode, 1)
            self.assertNotIn(b"Traceback", p.stderr)
            self.assertIn("\u00b7".encode("utf-8"), p.stdout)


if __name__ == "__main__":
    unittest.main()
