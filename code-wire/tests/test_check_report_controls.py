"""Controls added by the independent tester for report_md.py and report_check.py: each test kills a mutant that the builders' tests
let live (separator line, caller-or-callee for `graph fixed`, the stage that reads graph-after.md, callees that are no node, text after
`finding <id>`) or pins a behaviour found by probing and since ruled. A hand-written extract.json stands for the extractor."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "report_check.py")
TOOLS = os.path.abspath(os.path.join(HERE, "..", "..", "tools"))
RUN = ".code-wire/alarms"
NODES = [{"name": "classify", "module": "gauges/alarms.py"}, {"name": "write_alarms", "module": "gauges/store.py"}]
SITE = "gauges/report.py:5"
EXTRACT = {"marks": [], "graph_nodes": NODES, "calls": [], "top_level_sites": {"classify": [SITE]}, "findings": [], "parse_failures": []}
NONE = "none.\n"
CALLERS = "| caller | callee | ruling |\n|---|---|---|\n"
FINDINGS = "| id | requirement | test |\n|---|---|---|\n| F-1 | R-1 | tests.test_alarms.ClassifyTest.test_x |\n"


def report(callers=CALLERS + f"| `{SITE}` | `classify` | fits |\n", drift=NONE, found=NONE):
    return f"# Report\n\n## Callers\n\n{callers}\n## Extractor findings\n\n{drift}\n## Findings\n\n{found}"


def after(*names):
    return "# Graph\n\n## Nodes\n\n" + "".join(f"{n}\nreq: R-1\nin: float reading; float limit\nout: str label\nmodule: gauges/alarms.py\n\n" for n in names)


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        subprocess.run(["git", "init", "-q", self.tmp.name], check=True, capture_output=True)
        os.makedirs(os.path.join(self.tmp.name, RUN, "extract"))
        self.put("extract/extract.json", json.dumps(EXTRACT))
        self.put("report.md", report())

    def put(self, name, text):
        with open(os.path.join(self.tmp.name, RUN, name), "w", encoding="utf-8") as f:
            f.write(text)

    def check(self, stage="C"):
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--stage", stage, "--codewire", TOOLS, "--run", RUN], cwd=self.tmp.name,
                           capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr

    def gap(self, needle, **kw):
        code, out, err = self.check(**kw)
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("Traceback", err)
        self.assertIn(needle, out)

    def passes(self, **kw):
        code, out, err = self.check(**kw)
        self.assertEqual(code, 0, out + err)


class Tables(Fixture):
    def test_a_table_without_its_separator_line_is_refused(self):
        self.put("report.md", report(callers="| caller | callee | ruling |\n" + f"| `{SITE}` | `classify` | fits |\n| a | b | fits |\n"))
        self.gap("no separator line")
        self.put("report.md", report())  # the twin
        self.passes()

    def test_text_after_a_finding_id_is_not_a_ruling(self):
        self.put("report.md", report(callers=CALLERS + f"| `{SITE}` | `classify` | finding F-1 and more |\n", found=FINDINGS))
        self.gap("closed words")
        self.put("report.md", report(callers=CALLERS + f"| `{SITE}` | `classify` | finding F-1 |\n", found=FINDINGS))
        self.passes()

    def test_duplicate_ids_in_findings_are_refused(self):
        # ruled: two rows with one id make `finding F-1` ambiguous
        twice = FINDINGS + "| F-1 | R-2 | tests.test_alarms.ClassifyTest.test_y |\n"
        self.put("report.md", report(callers=CALLERS + f"| `{SITE}` | `classify` | finding F-1 |\n", found=twice))
        self.gap("the id F-1 is given twice")

    def test_an_escaped_pipe_inside_a_cell_is_a_gap_with_a_reason(self):
        self.put("report.md", report(found=FINDINGS.replace("R-1", "R-1 \\| R-2")))
        self.gap("not a row of `## Findings`")


class CallersOfExtract(Fixture):
    def test_a_callee_that_is_no_graph_node_asks_for_no_row(self):
        data = dict(EXTRACT, calls=[{"caller": "helper", "callee": "elsewhere"}])
        self.put("extract/extract.json", json.dumps(data))
        self.passes()

    def test_a_site_row_is_still_demanded_for_a_node(self):
        self.put("report.md", report(callers=NONE))
        self.gap(f"missing row for {SITE} | classify")


class GraphFixed(Fixture):
    CALL = {"caller": "write_alarms", "callee": "classify"}

    def setUp(self):
        super().setUp()
        self.put("extract/extract.json", json.dumps(dict(EXTRACT, top_level_sites={}, calls=[self.CALL])))
        self.put("report.md", report(callers=CALLERS + "| `write_alarms` | `classify` | graph fixed |\n"))

    def test_the_caller_cell_may_be_the_corrected_node(self):
        self.put("graph-after.md", after("write_alarms"))
        self.passes()

    def test_the_callee_cell_may_be_the_corrected_node(self):
        self.put("graph-after.md", after("classify"))
        self.passes()

    def test_neither_cell_a_node_is_a_gap(self):
        self.put("graph-after.md", after("summary"))
        self.gap("graph-after.md has no node of that name")

    def test_at_stage_a_graph_fixed_is_taken_at_its_word(self):
        # declared limit (SPEC, "Not turned into a checkable rule"): no graph-after.md exists at A, so nothing can confirm the word; contract says "at C"
        self.passes(stage="A")

    def test_T_a_deeply_nested_extract_json_is_a_gap_not_a_traceback(self):
        # defect: RecursionError escapes the reader of extract.json (same family as extract_stage)
        self.put("extract/extract.json", "[" * 5000)
        code, out, err = self.check()
        self.assertNotIn("Traceback", err)
        self.assertEqual(code, 1, out)


if __name__ == "__main__":
    unittest.main()
