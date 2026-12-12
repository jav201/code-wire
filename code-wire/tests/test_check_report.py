"""test_check_report.py: report_check.py, tables R1-R9 of the contract (the gauges toy; invented vocabulary).

Test names carry the table row: test_r1_..., test_r2_... A hand-written extract.json stands for the extractor; the last class
runs the real extractor on the toy repository."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SCRIPTS = os.path.join(HERE, "..", "scripts")
CHECKOUT = os.path.abspath(os.path.join(HERE, "..", ".."))
TOOLS = os.path.join(CHECKOUT, "tools")
RUN = ".code-wire/alarms"

NODES = [{"name": "classify", "module": "gauges/alarms.py"}, {"name": "write_alarms", "module": "gauges/store.py"}]
SITE = "gauges/report.py:5"
DRIFT = {"kind": "input_type_mismatch", "where": "gauges/alarms.py:1", "msg": "`reading`: graph `int` vs code `float`"}
EXTRACT = {"marks": [], "graph_nodes": NODES, "calls": [], "top_level_sites": {"classify": [SITE]}, "findings": [DRIFT], "parse_failures": []}
REPORT = """\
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
| F-1 | R-1 | tests.test_alarms.ClassifyTest.test_at_limit_is_alarm |
"""
NODE_AFTER = "# Graph\n\n## Nodes\n\nclassify\nreq: R-1\nin: float reading; float limit\nout: str label\nmodule: gauges/alarms.py\n"
NONE = "## Callers\n\nnone.\n\n## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n"


def run_check(cwd, stage="C", run=RUN, extra=()):
    p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "report_check.py"), "--stage", stage, "--codewire", TOOLS, "--run", run, *extra],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout, p.stderr


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q", self.root], check=True, capture_output=True)
        os.makedirs(os.path.join(self.root, RUN, "extract"))
        self.put("report.md", REPORT)
        self.extract(EXTRACT)

    def put(self, name, text):
        with open(os.path.join(self.root, RUN, name), "w", encoding="utf-8") as f:
            f.write(text)

    def extract(self, data):
        self.put("extract/extract.json", data if isinstance(data, str) else json.dumps(data))

    def run_c(self, **kw):
        return run_check(self.root, **kw)

    def assertFails(self, *needles, **kw):
        code, out, err = self.run_c(**kw)
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("Traceback", err)
        for needle in needles:
            self.assertIn(needle, out)
        self.assertIn("FAIL", out.splitlines()[-1])


class TableRowsTest(Fixture):
    def test_r1_every_caller_and_drift_ruled_passes(self):
        code, out, err = self.run_c()
        self.assertEqual(code, 0, out + err)
        self.assertIn("COUNTS {\"callers\": 1}", out)
        self.assertEqual(out.splitlines()[-1], "report_check: callers 1 · 0 gap(s) · PASS")

    def test_r2_the_caller_row_missing(self):
        self.put("report.md", REPORT.replace("| `gauges/report.py:5` | `classify` | fits |\n", "").replace("| caller | callee | ruling |\n|---|---|---|\n", "").replace("## Callers\n\n", "## Callers\n\nnone.\n\n"))
        self.assertFails("missing row for gauges/report.py:5 | classify")

    def test_r3_a_row_for_a_caller_the_extractor_does_not_list(self):
        self.put("report.md", REPORT.replace("| fits |\n", "| fits |\n| `gauges/panel.py:9` | `classify` | fits |\n", 1))
        self.assertFails("a row the extractor does not list: gauges/panel.py:9 | classify")

    def test_r3_a_drift_row_the_extractor_does_not_list(self):
        self.put("report.md", REPORT.replace("input_type_mismatch", "default_mismatch"))
        self.assertFails("a row the extractor does not list", "missing row for gauges/alarms.py:1 | input_type_mismatch")

    def test_duplicate_row_is_refused(self):
        self.put("report.md", REPORT.replace("| fits |\n", "| fits |\n| `gauges/report.py:5` | `classify` | fits |\n", 1))
        self.assertFails("duplicate row")

    def test_a_marked_caller_is_expected_by_its_name(self):
        data = dict(EXTRACT, calls=[{"caller": "summary", "callee": "classify", "sites": ["gauges/report.py:5"]}], top_level_sites={})
        self.extract(data)
        self.assertFails("missing row for summary | classify")
        self.put("report.md", REPORT.replace("`gauges/report.py:5`", "`summary`"))
        self.assertEqual(self.run_c()[0], 0)

    def test_info_findings_and_unmarked_callees_are_not_expected(self):
        data = dict(EXTRACT, findings=[{"kind": "info_type_loose", "where": "gauges/store.py:1", "msg": "m"}],
                    top_level_sites={"classify": [SITE], "helper": ["gauges/report.py:9"]})
        self.extract(data)
        self.put("report.md", REPORT.split("## Extractor findings")[0] + "## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n")
        code, out, err = self.run_c()
        self.assertEqual(code, 0, out + err)


class RulingTest(Fixture):
    def test_r4_rulings_outside_the_closed_words(self):
        for word in ("ok", "looks fine", "Fits"):
            self.put("report.md", REPORT.replace("| fits |", f"| {word} |"))
            self.assertFails("ruling not one of the closed words")

    def test_r5_finding_with_no_row_in_findings(self):
        self.put("report.md", REPORT.replace("| fits |", "| finding F-9 |"))
        self.assertFails("names no row of `## Findings`")

    def test_r5_a_listed_drift_ruled_code_fixed_is_a_gap(self):
        self.put("report.md", REPORT.replace("finding F-1", "code fixed"))
        self.assertFails("ruling not one of the closed words")

    def test_r5_a_listed_drift_ruled_graph_fixed_is_a_gap(self):
        self.put("report.md", REPORT.replace("finding F-1", "graph fixed"))
        self.assertFails("ruling not one of the closed words")

    def test_caller_ruled_finding_with_a_findings_row_passes(self):
        self.put("report.md", REPORT.replace("| fits |", "| finding F-1 |"))
        self.assertEqual(self.run_c()[0], 0)

    def test_graph_fixed_at_c_needs_a_node_in_graph_after(self):
        self.put("report.md", REPORT.replace("| fits |", "| graph fixed |"))
        self.put("graph-after.md", NODE_AFTER.replace("classify", "other_node"))
        self.assertFails("graph-after.md has no node of that name")
        self.put("graph-after.md", NODE_AFTER)
        self.assertEqual(self.run_c()[0], 0)

    def test_graph_after_with_a_line_the_parser_does_not_read_is_a_gap(self):
        self.put("report.md", REPORT.replace("| fits |", "| graph fixed |"))
        self.put("graph-after.md", NODE_AFTER.replace("classify", "classify") + "foo: bar\n")
        self.assertFails("not read")
        self.put("graph-after.md", NODE_AFTER)
        self.assertEqual(self.run_c()[0], 0)

    def test_graph_fixed_at_c_with_no_graph_after_is_nothing_to_inspect(self):
        self.put("report.md", REPORT.replace("| fits |", "| graph fixed |"))
        self.assertFails("graph-after.md is missing or unreadable")

    def test_code_fixed_passes_on_a_caller_row(self):
        self.put("report.md", REPORT.replace("| fits |", "| code fixed |"))
        self.assertEqual(self.run_c()[0], 0)


class ShapeTest(Fixture):
    def test_r6_a_result_column(self):
        self.put("report.md", REPORT.replace("| ruling |\n|---|---|---|\n| `gauges", "| result |\n|---|---|---|\n| `gauges", 1))
        self.assertFails("header must be exactly")

    def test_r7_callers_heading_missing(self):
        self.put("report.md", REPORT.split("## Extractor findings")[1].join(["## Extractor findings", ""]))
        self.assertFails("missing the heading `## Callers`")

    def test_r7_callers_heading_twice(self):
        self.put("report.md", REPORT + "\n## Callers\n\nnone.\n")
        self.assertFails("appears twice")

    def test_r7_callers_empty_without_none(self):
        self.put("report.md", REPORT.replace("## Callers\n\n| caller | callee | ruling |\n|---|---|---|\n| `gauges/report.py:5` | `classify` | fits |\n", "## Callers\n"))
        self.assertFails("is empty")

    def test_r8_no_extract_json_is_nothing_to_inspect(self):
        os.remove(os.path.join(self.root, RUN, "extract", "extract.json"))
        self.assertFails("missing or unreadable (nothing to inspect)")

    def test_r8_extract_json_of_another_shape(self):
        for bad in ('{"calls": 3}', "[1, 2]", "not json", json.dumps(dict(EXTRACT, calls=[{"caller": ["x"], "callee": "classify"}])),
                    json.dumps(dict(EXTRACT, top_level_sites={"classify": "x"}))):
            self.extract(bad)
            self.assertFails("shape this check does not know" if bad != "not json" else "unreadable")

    def test_r9_extractor_lists_nothing_and_both_tables_none(self):
        self.extract(dict(EXTRACT, findings=[], top_level_sites={}))
        self.put("report.md", NONE)
        code, out, err = self.run_c()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.splitlines()[-1], "report_check: callers 0 · 0 gap(s) · PASS")

    def test_none_while_the_extractor_lists_rows_fails(self):
        self.put("report.md", NONE)
        self.assertFails("missing row for gauges/report.py:5 | classify")

    def test_no_report_md_is_nothing_to_inspect(self):
        os.remove(os.path.join(self.root, RUN, "report.md"))
        self.assertFails("nothing to inspect")


class UsageTest(Fixture):
    def test_exit_2_and_nothing_written_on_bad_arguments(self):
        for kw in ({"run": "/abs/run"}, {"run": ".code-wire/../alarms"}, {"run": ".code-wire\\alarms"}, {"run": ".code-wire//alarms"},
                   {"run": ".code-wire/none"}, {"stage": "P"}, {"extra": ("--base", "x")}):
            code, out, err = self.run_c(**kw)
            self.assertEqual((code, out), (2, ""), kw)

    def test_symbolic_link_in_run_is_refused(self):
        os.symlink(os.path.join(self.root, RUN), os.path.join(self.root, "linked"))
        self.assertEqual(self.run_c(run="linked")[0], 2)

    def test_cwd_not_a_work_tree(self):
        with tempfile.TemporaryDirectory() as plain:
            shutil.copytree(os.path.join(self.root, RUN), os.path.join(plain, RUN))
            self.assertEqual(run_check(plain)[0], 2)

    def test_codewire_folder_without_the_extractor_is_usage(self):
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "report_check.py"), "--stage", "C", "--codewire", self.root,
                            "--run", RUN], cwd=self.root, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((p.returncode, p.stdout), (2, ""))

    def test_t1_a_linked_report_md_is_exit_2(self):
        saved = os.path.join(self.root, "real-report.md")
        os.rename(os.path.join(self.root, RUN, "report.md"), saved)
        os.symlink(saved, os.path.join(self.root, RUN, "report.md"))
        code, out, err = self.run_c()
        self.assertEqual((code, out), (2, ""))
        self.assertIn("report.md is a link", err)

    def test_t6a_extract_json_nested_too_deep_is_a_gap(self):
        self.extract("[" * 5000)
        self.assertFails("unreadable")

    def test_stage_is_required(self):
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "report_check.py"), "--run", RUN], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 2)


class ToyChainTest(unittest.TestCase):
    """The real extractor on the toy: report_check reads what extract_stage wrote."""

    def test_real_extract_then_report_check(self):
        import eval_states as S
        import eval_texts as T
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "toy")
            os.makedirs(root)
            S.base(root, CHECKOUT)
            graph = S.graph(T.EX_FROM_CODE)
            S.write(root, RUN + "/graph.md", graph)
            S.write(root, RUN + "/graph-after.md", graph)
            S.commit(root, "graphs")
            tools = os.path.join(root, "vendor", "codewire", "tools")
            stage = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, "extract_stage.py"), "--stage", "C",
                                    "--codewire", tools, "--run", RUN], cwd=root, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(stage.returncode, 0, stage.stdout + stage.stderr)
            S.write(root, RUN + "/report.md", REPORT.split("## Extractor findings")[0] + "## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n")
            self.assertEqual(run_check(root)[0], 0)
            S.write(root, RUN + "/report.md", NONE)
            code, out, _ = run_check(root)
            self.assertEqual(code, 1)
            self.assertIn("missing row for gauges/report.py:5 | classify", out)


def run_in_code_page(argv, cwd):
    """Run without -I (it would drop the variable) under a code page that cannot hold the arrow; bytes, not text."""
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    return subprocess.run(argv, cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=120)


class OutputEncoding(Fixture):
    def test_summary_dot_is_utf8_under_a_code_page(self):
        argv = [sys.executable, "-B", os.path.join(SCRIPTS, "report_check.py"), "--stage", "C", "--codewire", TOOLS, "--run", RUN]
        p = run_in_code_page(argv, self.root)
        self.assertIn(p.returncode, (0, 1), p.stdout + p.stderr)
        self.assertNotIn(b"Traceback", p.stderr)
        self.assertIn("\u00b7".encode("utf-8"), p.stdout)
        self.assertNotIn(b"\xb7 ", p.stdout.replace("\u00b7".encode("utf-8"), b""))


if __name__ == "__main__":
    unittest.main()
