"""Fix round CW2-1 for example_check.py: a linked graph file is never read (T1, T8) and a clash in one file is a gap (T2)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import eval_states as E  # noqa: E402

SCRIPT = os.path.join(HERE, "..", "scripts", "example_check.py")
CHECKOUT = os.path.abspath(os.path.join(HERE, "..", ".."))
RUN = ".code-wire/alarms"
NODE = """classify
req: R-1
in: float reading; float limit
out: str label
module: gauges/alarms.py
examples: (R-1) reading `60.0` limit `50.0` → "ALARM"
"""
GRAPH = "# Graph\n\n## Nodes\n\n" + NODE


class Links(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cw-links-")
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        E.base(self.repo, CHECKOUT)
        os.makedirs(os.path.join(self.repo, RUN))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def check(self, stage="P"):
        argv = [sys.executable, "-I", "-B", SCRIPT, "--stage", stage, "--codewire", "vendor/codewire/tools", "--run", RUN]
        p = subprocess.run(argv, cwd=self.repo, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, timeout=120)
        self.assertNotIn("Traceback", p.stderr)
        return p.returncode, p.stdout + p.stderr

    def test_t8_a_linked_graph_is_exit_2_and_never_echoed(self):
        E.write(self.repo, RUN + "/graph.md", GRAPH)
        self.assertEqual(self.check()[0], 0)  # the twin
        os.remove(os.path.join(self.repo, RUN, "graph.md"))
        E.write(self.repo, "secret.md", "TOKEN=abc123\n")
        os.symlink(os.path.join(self.repo, "secret.md"), os.path.join(self.repo, RUN, "graph.md"))
        code, out = self.check()
        self.assertEqual(code, 2, out)
        self.assertIn("graph.md is a link", out)
        self.assertNotIn("abc123", out)

    def test_t2_two_nodes_of_one_name_with_other_contracts(self):
        E.write(self.repo, RUN + "/graph.md", GRAPH + "\n" + NODE.replace("float limit", "int limit"))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("gauges/alarms.py.classify is given twice", out)

    def test_t2_the_same_node_twice_with_one_contract_is_not_a_clash(self):
        E.write(self.repo, RUN + "/graph.md", GRAPH + "\n" + NODE)
        self.assertEqual(self.check()[0], 0)


if __name__ == "__main__":
    unittest.main()
