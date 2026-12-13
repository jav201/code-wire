"""Controls added by the independent tester for example_check.py: each test kills a mutant that the builders' tests let live
(layered reading, a clash inside one file, files of the run folder, the stage/base pairing) or states a defect found by probing
(since ruled). The toy is the gauges repository of eval_states.base, then one commit that changes `classify`."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import eval_states as E  # noqa: E402
import eval_texts as T  # noqa: E402

SCRIPT = os.path.join(HERE, "..", "scripts", "example_check.py")
CHECKOUT = os.path.abspath(os.path.join(HERE, "..", ".."))
RUN = ".code-wire/alarms"
TOOLS = "vendor/codewire/tools"
TEMPLATE = {}
CHANGED = T.ALARMS.replace(">=", ">")
GRAPH = E.graph(T.EX_FROM_CODE)


def setUpModule():
    TEMPLATE["tmp"] = tempfile.TemporaryDirectory()
    root = os.path.join(TEMPLATE["tmp"].name, "toy")
    os.makedirs(root)
    E.base(root, CHECKOUT)
    E.write(root, RUN + "/graph.md", GRAPH)
    E.write(root, RUN + "/graph-after.md", GRAPH)
    E.write(root, RUN + "/scope.md", "## Slice\n\n- `gauges/alarms.py`\n- `gauges/report.py`\n")
    E.commit(root, "graphs")
    TEMPLATE["base"] = E.git(root, "rev-parse", "HEAD")
    E.write(root, "gauges/alarms.py", CHANGED)
    E.commit(root, "change classify")
    TEMPLATE["root"] = root


def tearDownModule():
    TEMPLATE["tmp"].cleanup()


class Toy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "toy")
        shutil.copytree(TEMPLATE["root"], self.root, symlinks=True)

    def call(self, *args, codewire=TOOLS):
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--codewire", codewire, "--run", RUN, *args], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr

    def stage_c(self, **kw):
        return self.call("--stage", "C", "--base", TEMPLATE["base"], **kw)

    def commit(self):
        E.commit(self.root, "more")


class LayeredReading(Toy):
    def test_a_later_file_replaces_the_node_of_an_earlier_one(self):
        E.write(self.root, RUN + "/graph-after.md", GRAPH.replace("in: float reading; float limit", "in: float reading; int limit"))
        self.commit()
        code, out, err = self.stage_c()
        self.assertEqual(code, 0, out + err)  # unlayered, the two `classify` nodes would clash
        self.assertIn("changed 1", out)

    def test_T_two_nodes_of_one_name_in_one_file_with_other_contracts_clash(self):
        # defect: load_graphs gives each clash as one key string, stage_c unpacks `module, name`: ValueError, a traceback, no message
        node = GRAPH.split("## Nodes\n\n")[1].split("\nwrite_alarms")[0]
        first = node.replace("float limit", "int limit")  # differs from graph.md: it replaces that node
        second = node.replace("req: R-1, R-2", "req: R-9")  # differs again, inside the same file: a clash
        E.write(self.root, RUN + "/graph-after.md", T.GRAPH_HEAD + first + "\n" + second)
        self.commit()
        code, out, err = self.stage_c()
        self.assertNotIn("Traceback", err)
        self.assertEqual(code, 1, out + err)
        self.assertIn("two nodes with this name in one file", out)

    def test_a_clash_inside_one_file_never_passes(self):
        node = GRAPH.split("## Nodes\n\n")[1].split("\nwrite_alarms")[0]
        both = node.replace("float limit", "int limit") + "\n" + node.replace("req: R-1, R-2", "req: R-9")
        E.write(self.root, RUN + "/graph-after.md", T.GRAPH_HEAD + both)
        self.commit()
        self.assertEqual(self.stage_c()[0], 1)  # today by way of a traceback (see the expected failure above); never 0

    def test_graph_md_alone_is_not_enough_at_stage_c(self):
        os.remove(os.path.join(self.root, RUN, "graph-after.md"))
        self.commit()
        code, out, _ = self.stage_c()
        self.assertEqual(code, 1, out)
        self.assertIn("graph-after.md", out)


class ChangedDefs(Toy):
    def test_a_python_file_inside_the_run_folder_is_not_a_changed_def(self):
        E.write(self.root, RUN + "/helper.py", "def helper():\n    return 1\n")
        self.commit()
        code, out, err = self.stage_c()
        self.assertEqual(code, 0, out + err)
        self.assertIn("changed 1", out)

    def test_a_def_changed_in_a_file_outside_the_run_folder_needs_its_node(self):
        E.write(self.root, "gauges/store.py", T.STORE.replace("count = 0", "count = 0  # same def, comment only"))
        E.write(self.root, "gauges/extra.py", "def extra():\n    return 1\n")
        self.commit()
        code, out, _ = self.stage_c()
        self.assertEqual(code, 1, out)
        self.assertIn("gauges/extra.py:extra: no node", out)
        self.assertNotIn("write_alarms: no node", out)  # a comment is not a change

    def test_stage_and_base_must_pair(self):
        for args in (("--stage", "C"), ("--stage", "P", "--base", TEMPLATE["base"]), ("--stage", "A", "--json", "x.json")):
            self.assertEqual(self.call(*args)[0], 2, args)

    def test_option_like_base_is_usage(self):
        for value in ("--help", "-x"):
            self.assertEqual(self.call("--stage", "C", f"--base={value}")[0:2], (2, ""), value)


class TheToolOfAnotherVersion(Toy):
    def alt_tools(self, extra):
        alt = os.path.join(self.root, "tools_alt")
        shutil.copytree(os.path.join(self.root, TOOLS), alt)
        with open(os.path.join(alt, "codewire_examples.py"), "a", encoding="utf-8") as f:
            f.write(extra)
        return os.path.relpath(alt, self.root)

    def test_a_tool_whose_anchors_gives_a_list_is_read(self):
        code, out, err = self.call("--stage", "P", codewire=self.alt_tools("\n\ndef anchors(line):\n    return ['x']\n"))
        self.assertEqual(code, 0, out + err)

    def test_T_a_tool_whose_anchors_gives_no_list_is_never_a_pass(self):
        # declared limit (SPEC, "Not turned into a checkable rule"): the tools folder is trusted to keep its interfaces;
        # a tool that returns another shape ends the check without a PASS (exit 1), whatever it prints
        code, out, err = self.call("--stage", "P", codewire=self.alt_tools("\n\ndef anchors(line):\n    return 5\n"))
        self.assertEqual(code, 1, out + err)


class Sources(Toy):
    def test_T_a_changed_file_with_a_byte_order_mark_is_python(self):
        # defect: HEAD's bytes are decoded to str and parsed with the BOM in place: "cannot be parsed" for valid source
        E.write(self.root, "gauges/alarms.py", "﻿" + CHANGED)
        self.commit()
        code, out, _ = self.stage_c()
        self.assertEqual(code, 0, out)

    def test_a_changed_file_that_does_not_parse_is_a_gap(self):
        E.write(self.root, "gauges/alarms.py", "def classify(:\n")
        self.commit()
        code, out, _ = self.stage_c()
        self.assertEqual(code, 1, out)
        self.assertIn("cannot be parsed", out)

    def test_json_goes_where_the_caller_says_and_nothing_else_is_written(self):
        before = E.git(self.root, "status", "--porcelain", "--untracked-files=all")
        out_file = os.path.join(self.tmp.name, "nodes.json")
        self.assertEqual(self.call("--stage", "P", "--json", out_file)[0], 0)
        self.assertTrue(os.path.isfile(out_file))
        self.assertEqual(E.git(self.root, "status", "--porcelain", "--untracked-files=all"), before)


if __name__ == "__main__":
    unittest.main()
