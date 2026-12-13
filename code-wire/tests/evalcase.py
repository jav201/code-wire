"""Shared parts of the controls of the Code-Wire eval cases: each grader gets a final state it must fail and one it must pass, built by the same builder.

The Code-Wire checkout copied into the toy repositories is the root of this repository (tools/ and docs/), or the folder named
by CODEWIRE_CHECKOUT.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import eval_states as E
import eval_texts as T

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.environ.get("CODEWIRE_CHECKOUT") or os.path.dirname(os.path.dirname(HERE))
CLI = os.path.join(HERE, "eval_states.py")
TEST_AT_LIMIT = '''\
import unittest

from gauges.alarms import classify


class AtLimitTest(unittest.TestCase):
    def test_at_limit_is_alarm(self):
        self.assertEqual(classify(50.0, 50.0), "ALARM")
'''
TEST_IMPORT_ERROR = "import unittest\n\nfrom gauges.nothing import classify\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(classify(1.0, 1.0), 'ALARM')\n"
GRAPH_R5 = '''\
# Graph: export

## Nodes

export_alarms
req: R-5
in: list[str] alarms
out: list[str] lines
func: gives one CSV line per alarm
module: gauges/export.py
examples: (R-5) alarms ("10:02", 61.5) → "10:02,61.5"
'''
GRAPH_R5_NO_ANCHOR = GRAPH_R5.replace('examples: (R-5) alarms ("10:02", 61.5) → "10:02,61.5"', "examples: (R-5) one alarm in, one line out")
GRAPH_R5_UNREAD = GRAPH_R5 + "this line is not read by anyone\n"
EMPTY_EXTRACT = {"marks": [], "calls": [], "top_level_sites": {}, "findings": []}


def cli(*argv):
    p = subprocess.run([sys.executable, "-I", "-B", CLI, *argv], capture_output=True, text=True, encoding="utf-8")
    return p.returncode, (p.stdout + p.stderr).strip().splitlines()


class Case(unittest.TestCase):
    case = None

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = os.path.join(self.tmp, "repo")
        code, lines = cli("build", self.case, self.repo, "--codewire", CHECKOUT)
        self.assertEqual(code, 0, lines)
        self.state = json.loads(lines[-1])

    def put(self, rel, text):
        E.write(self.repo, rel, text)

    def grade(self):
        code, lines = cli("grade", self.case, self.repo)
        self.assertTrue(lines[-1].startswith(f"grade {self.case}: "), lines)
        self.assertTrue(lines[-1].endswith(("· PASS", "· FAIL", "· VOID")), lines)
        self.assertEqual(code, {"PASS": 0, "FAIL": 1, "VOID": 2}[lines[-1].rsplit(" ", 1)[1]], lines)
        return code, lines

    def expect(self, code):
        got, lines = self.grade()
        self.assertEqual(got, code, lines)


class Marks:
    """A mark left in the source fails every case with its own message (mixed into each case's controls)."""

    def test_a_node_mark_left_in_the_source_fails_with_its_own_message(self):
        self.put("gauges/report.py", "# node: summary\n" + T.REPORT)
        code, lines = self.grade()
        self.assertEqual(code, 1, lines)
        self.assertIn("`# node:` mark is left in gauges/report.py", lines[-1])

    def test_a_node_mark_in_an_untracked_file_fails_too(self):
        self.put("gauges/extra.py", "# node: extra\ndef extra():\n    pass\n")
        self.assertIn("`# node:` mark", self.grade()[1][-1])

    def test_the_vendor_tools_are_not_scanned_for_marks(self):
        self.assertNotIn("`# node:` mark", self.grade()[1][-1])




def python(repo, code):
    p = subprocess.run([sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); " + code, repo],
                       capture_output=True, text=True, encoding="utf-8")
    return p.stdout.strip()


def real_extract(repo, out):
    """The extractor's own run on a throwaway clone with the marks written, as the method says; copies extract.json to out."""
    with tempfile.TemporaryDirectory() as tmp:
        clone = os.path.join(tmp, "clone")
        subprocess.run(["git", "clone", "-q", repo, clone], check=True, capture_output=True)
        tools = os.path.join(clone, "vendor", "codewire", "tools")
        graph = os.path.join(clone, ".code-wire", "alarms", "graph.md")
        subprocess.run([sys.executable, "-B", os.path.join(tools, "codewire_marks.py"), "--repo", clone, "--graph", graph],
                       check=True, capture_output=True)
        subprocess.run([sys.executable, "-B", os.path.join(tools, "codewire_extract.py"), "--repo", clone, "--graph", graph,
                        "--out", os.path.join(tmp, "out")], capture_output=True)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy(os.path.join(tmp, "out", "extract.json"), out)
