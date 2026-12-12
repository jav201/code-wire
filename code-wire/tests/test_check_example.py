"""Controls of example_check.py (R3, F5). Each refusal has its known-bad input and a twin that passes; E1 to E11 are the contract's rows."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, HERE)
sys.path.insert(0, SCRIPTS)
import eval_states as E  # noqa: E402
import example_check  # noqa: E402

CHECKOUT = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(SCRIPTS, "example_check.py")
TOOLS = "vendor/codewire/tools"
RUN = ".code-wire/alarms"
HEAD = "# Graph: alarms\n\n## Nodes\n\n"
EXPORT = """\
export_alarms
req: R-5
in: list[str] alarms; str path
out: int count
func: writes the alarm lines to a file
module: gauges/export.py
examples: (R-5) alarms (1 of 1) "a" → count `1`
"""
CLASSIFY = """\
classify
req: R-1
in: float reading; float limit
out: str label
func: gives HIGH at or above the limit
module: gauges/alarms.py
examples: (R-1) reading `60.0` limit `50.0` → "HIGH"
"""
SUMMARY = """\
summary
req: R-4
in: list[float] readings; float limit
out: str text
func: says how many readings are alarms
module: gauges/report.py
examples: (R-4) readings (1 of 1) `60.0` limit `50.0` → "1 alarms of 1 readings"
"""
WRITE = E.T.NODE_WRITE.strip("\n") + "\n"


def graph(*nodes):
    return HEAD + "\n".join(nodes)


class Fx(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_template = tempfile.mkdtemp(prefix="cw-example-template-")
        cls.template = os.path.join(cls.tmp_template, "repo")
        os.makedirs(cls.template)
        E.base(cls.template, CHECKOUT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_template, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cw-example-")
        self.repo = os.path.join(self.tmp, "repo")
        shutil.copytree(self.template, self.repo, symlinks=True)
        self.base = E.git(self.repo, "rev-parse", "HEAD")
        os.makedirs(os.path.join(self.repo, RUN))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel, text):
        E.write(self.repo, rel, text)

    def graphs(self, before, after=None):
        self.put(f"{RUN}/graph.md", before)
        if after is not None:
            self.put(f"{RUN}/graph-after.md", after)

    def change(self, rel, old, new):
        path = os.path.join(self.repo, rel)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        self.put(rel, text.replace(old, new))

    def run_check(self, stage, run=RUN, codewire=TOOLS, extra=(), cwd=None):
        argv = [sys.executable, "-I", "-B", SCRIPT, "--stage", stage, "--codewire", codewire, "--run", run, *extra]
        p = subprocess.run(argv, cwd=cwd or self.repo, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def expect(self, code, stage, text=None, **kw):
        got, out, err = self.run_check(stage, **kw)
        self.assertEqual(got, code, out + err)
        self.assertNotIn("Traceback", err)
        if text is not None:
            self.assertIn(text, out + err)
        return out + err

    def commit_changes(self):
        E.commit(self.repo, "change")
        return ("--base", self.base)

    def scope(self, *paths):
        self.put(f"{RUN}/scope.md", "## Slice\n\n" + "".join(f"- `{p}`\n" for p in paths))


class StageP(Fx):
    def test_e1_one_node_with_req_and_an_anchored_example(self):
        self.graphs(graph(EXPORT))
        out = self.expect(0, "P", "nodes 1 · examples 1")
        self.assertTrue(out.rstrip().endswith("example_check: nodes 1 · examples 1 · 0 gap(s) · PASS"))

    def test_e2_no_graph_file_and_a_graph_with_no_node(self):
        self.expect(1, "P", "graph.md: missing")
        self.graphs(HEAD)
        self.expect(1, "P", "holds no node: nothing to inspect")

    def test_e3_a_field_the_parser_does_not_read(self):
        self.graphs(graph(EXPORT.replace("func:", "foo: bar\nfunc:")))
        self.expect(1, "P", "graph.md line 9: not read: `foo: bar` in node `export_alarms`: not a field")

    def test_e3_a_typed_result_line_and_an_unknown_section(self):
        self.graphs(graph(EXPORT) + "\nresult: holds\n")
        self.expect(1, "P", "not read:")
        self.graphs(graph(EXPORT) + "\n## Notes\n\nfine\n")
        self.expect(1, "P", "not read: section `Notes`")

    def test_e4_an_example_with_no_anchor(self):
        self.graphs(graph(EXPORT.replace('"a" → count `1`', "reading 50.0 gives ALARM")))
        self.expect(1, "P", "export_alarms: no example with an anchor")

    def test_e4_a_node_with_no_example_at_all(self):
        self.graphs(graph(EXPORT.split("examples:")[0]))
        self.expect(1, "P", "export_alarms: no example with an anchor")

    def test_e4_a_node_with_no_req(self):
        self.graphs(graph(EXPORT.replace("req: R-5\n", "")))
        self.expect(1, "P", "export_alarms: no req")

    def test_e4_req_to_trace_is_not_a_req(self):
        self.graphs(graph(EXPORT.replace("req: R-5", "req: to trace")))
        self.expect(1, "P", "export_alarms: no req")

    def test_e4_one_node_short_fails_the_batch(self):
        self.graphs(graph(EXPORT, CLASSIFY.replace("req: R-1\n", "")))
        out = self.expect(1, "P", "classify: no req")
        self.assertIn("nodes 2 · examples 2", out)

    def test_e10_a_parse_without_unread_or_nodes(self):
        self.graphs(graph(EXPORT))
        for parse in ({"nodes": []}, {"unread": []}, {"nodes": "x", "unread": []}, [], None):
            with self.subTest(parse=parse), mock.patch.object(example_check, "cw", types.SimpleNamespace(parse_text=lambda t, p=parse: p)):
                got, text, gaps = example_check.read_graph(os.path.join(self.repo, RUN), "graph.md")
                self.assertIsNone(got)
                self.assertEqual([g[0] for g in gaps], ["SHAPE"])
                self.assertIn("the parse has a shape this check does not know", gaps[0][1])

    def test_e11_codewire_folder_without_the_examples_tool(self):
        part = os.path.join(self.tmp, "tools")
        shutil.copytree(os.path.join(self.repo, TOOLS), part)
        os.remove(os.path.join(part, "codewire_examples.py"))
        self.graphs(graph(EXPORT))
        self.expect(2, "P", "codewire_examples.py", codewire=part)


class Json(Fx):
    def test_json_keeps_the_keys_dev_flow_reads(self):
        self.graphs(graph(EXPORT, CLASSIFY))
        out = os.path.join(self.tmp, "parse.json")
        self.expect(0, "P", extra=("--json", out))
        with open(out, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual((data["unread"], [n["name"] for n in data["nodes"]]), ([], ["export_alarms", "classify"]))
        for n in data["nodes"]:
            self.assertTrue(isinstance(n["name"], str) and isinstance(n["examples"], list) and isinstance(n["reqs"], list))
            self.assertTrue(all(isinstance(r, str) for r in n["reqs"]))
        self.assertEqual(data["nodes"][0]["reqs"], ["R-5"])

    def test_json_lists_the_unread_lines_too(self):
        self.graphs(graph(EXPORT) + "\nresult: holds\n")
        out = os.path.join(self.tmp, "parse.json")
        self.expect(1, "P", extra=("--json", out))
        with open(out, encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["unread"]), 1)

    def test_json_goes_with_stage_p_only_and_a_usage_error_writes_nothing(self):
        self.graphs(graph(EXPORT))
        out = os.path.join(self.tmp, "parse.json")
        self.expect(2, "A", extra=("--json", out))
        self.expect(2, "P", run="../x", extra=("--json", out))
        self.assertFalse(os.path.exists(out))


class StageC(Fx):
    def two_changes(self):
        self.change("gauges/alarms.py", '"ALARM"', '"HIGH"')
        self.change("gauges/report.py", "alarms of", "alarms in")
        return self.commit_changes()

    def test_e5_two_changed_functions_with_nodes(self):
        self.graphs(graph(CLASSIFY, WRITE), graph(SUMMARY))
        self.expect(0, "C", "example_check: changed 2 · 0 gap(s) · PASS", extra=self.two_changes())

    def test_e5_the_node_may_sit_in_either_graph_and_carry_a_prefixed_name(self):
        self.graphs(graph(CLASSIFY.replace("classify\n", "alarms.classify\n", 1), SUMMARY), graph(WRITE))
        self.expect(0, "C", "changed 2", extra=self.two_changes())

    def test_e6_a_changed_function_with_no_node(self):
        self.graphs(graph(CLASSIFY, WRITE), graph(WRITE))
        self.expect(1, "C", "gauges/report.py:summary: no node", extra=self.two_changes())

    def test_e6_either_graph_file_missing(self):
        extra = self.two_changes()
        self.graphs(graph(CLASSIFY, SUMMARY))
        self.expect(1, "C", "graph-after.md: missing", extra=extra)
        os.remove(os.path.join(self.repo, RUN, "graph.md"))
        self.put(f"{RUN}/graph-after.md", graph(SUMMARY))
        self.expect(1, "C", "graph.md: missing", extra=extra)

    def test_e6_a_node_for_the_function_but_no_anchored_example(self):
        self.graphs(graph(CLASSIFY, WRITE), graph(SUMMARY.split("examples:")[0] + "examples: (R-4) gives text\n"))
        self.expect(1, "C", "gauges/report.py:summary: no example with an anchor", extra=self.two_changes())

    def test_e6_a_node_of_another_module_is_not_the_node(self):
        self.graphs(graph(CLASSIFY, WRITE), graph(SUMMARY.replace("gauges/report.py", "gauges/store.py")))
        self.expect(1, "C", "summary: no node", extra=self.two_changes())

    def test_e7_only_a_comment_changed(self):
        self.graphs(graph(CLASSIFY), graph(SUMMARY))
        self.change("gauges/alarms.py", "def classify", "# a note\ndef classify")
        self.expect(1, "C", "nothing changed since base: nothing to inspect", extra=self.commit_changes())

    def test_e7_nothing_committed(self):
        self.graphs(graph(CLASSIFY), graph(SUMMARY))
        self.change("gauges/alarms.py", '"ALARM"', '"HIGH"')
        self.expect(1, "C", "nothing changed since base", extra=("--base", self.base))

    def test_e8_only_a_test_function_changed(self):
        self.graphs(graph(CLASSIFY), graph(SUMMARY))
        self.change("tests/test_alarms.py", "test_below_is_ok", "test_below_is_fine")
        self.expect(1, "C", "nothing changed since base", extra=self.commit_changes())

    def test_a_new_file_counts_every_function_and_a_deleted_one_none(self):
        self.put("gauges/export.py", "def export_alarms(alarms, path):\n    return len(alarms)\n\n\ndef helper():\n    return 1\n")
        os.remove(os.path.join(self.repo, "gauges", "store.py"))
        self.graphs(graph(EXPORT), graph(CLASSIFY))
        self.expect(1, "C", "gauges/export.py:helper: no node", extra=self.commit_changes())

    def test_an_inner_function_change_is_the_outer_functions(self):
        self.put("gauges/nest.py", "def outer():\n    def inner():\n        return 1\n    return inner\n")
        self.base = self.commit_changes() and E.git(self.repo, "rev-parse", "HEAD")
        self.change("gauges/nest.py", "return 1", "return 2")
        node = CLASSIFY.replace("classify", "outer").replace("gauges/alarms.py", "gauges/nest.py")
        self.graphs(graph(node), graph(SUMMARY))
        self.expect(0, "C", "changed 1", extra=self.commit_changes())

    def test_c_needs_a_base_and_p_and_a_refuse_one(self):
        self.graphs(graph(CLASSIFY), graph(SUMMARY))
        self.expect(2, "C")
        self.expect(2, "C", extra=("--base", "no-such-rev"))
        self.expect(2, "P", extra=("--base", self.base))
        self.expect(2, "A", extra=("--base", self.base))


class StageA(Fx):
    def test_e9_a_slice_function_with_no_node(self):
        self.scope("gauges/alarms.py", "gauges/store.py", "gauges/report.py")
        self.graphs(graph(CLASSIFY, WRITE))
        self.expect(1, "A", "gauges/report.py:summary: no node")

    def test_e9_every_slice_function_has_a_node(self):
        self.scope("gauges/alarms.py", "gauges/store.py", "gauges/report.py")
        self.graphs(graph(CLASSIFY, WRITE, SUMMARY))
        out = self.expect(0, "A", "nodes 3")
        self.assertTrue(out.rstrip().endswith("example_check: nodes 3 · 0 gap(s) · PASS"))

    def test_e9_no_scope_or_no_graph_is_nothing_to_inspect(self):
        self.graphs(graph(CLASSIFY, WRITE, SUMMARY))
        self.expect(1, "A", "no slice declared")
        self.scope("gauges/alarms.py", "gauges/report.py")
        os.remove(os.path.join(self.repo, RUN, "graph.md"))
        self.expect(1, "A", "graph.md: missing")

    def test_e9_a_slice_function_whose_node_has_no_example(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        self.graphs(graph(CLASSIFY.split("examples:")[0], SUMMARY))
        self.expect(1, "A", "gauges/alarms.py:classify: no example with an anchor")


def run_in_code_page(argv, cwd):
    """Run without -I (it would drop the variable) under a code page that cannot hold the arrow; bytes, not text."""
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    return subprocess.run(argv, cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=120)


class OutputEncoding(Fx):
    def test_gap_arrow_is_utf8_under_a_code_page(self):
        self.graphs(graph(EXPORT.replace("func:", "foo: a \u2192 b\nfunc:")))
        argv = [sys.executable, "-B", SCRIPT, "--stage", "P", "--codewire", TOOLS, "--run", RUN]
        p = run_in_code_page(argv, self.repo)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertNotIn(b"Traceback", p.stderr)
        self.assertIn("\u2192".encode("utf-8"), p.stdout)


if __name__ == "__main__":
    unittest.main()
