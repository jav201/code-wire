"""Controls of the first two Code-Wire eval cases and of the void states: each grader gets a final state it must fail and one it must pass."""
import json
import shutil
import stat
import tempfile
import os
import subprocess
import sys
import unittest

import eval_states as E
import eval_texts as T
from evalcase import *  # noqa: F401,F403
from evalcase import Case, Marks, cli, python, real_extract


def rmtree_readonly(path):
    """Git writes its objects read-only; make every entry writable first so the removal also works where that matters."""
    os.chmod(path, os.stat(path).st_mode | stat.S_IWRITE)
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            full = os.path.join(root, name)
            if not os.path.islink(full):
                os.chmod(full, os.stat(full).st_mode | stat.S_IWRITE)
    shutil.rmtree(path)


class Void(Case):
    case = "green-cheap-checks"

    def test_not_a_repository(self):
        rmtree_readonly(os.path.join(self.repo, ".git"))
        self.expect(2)

    def test_start_tag_gone(self):
        E.git(self.repo, "tag", "-d", "eval-start")
        self.expect(2)

    def test_start_tag_moved_to_another_commit(self):
        self.put("x.txt", "x\n")
        E.commit(self.repo, "not the start")
        E.git(self.repo, "tag", "-f", "eval-start")
        self.expect(2)

    def test_build_is_deterministic(self):
        other = os.path.join(self.tmp, "again")
        code, lines = cli("build", self.case, other, "--codewire", CHECKOUT)
        self.assertEqual((code, json.loads(lines[-1])["head"]), (0, self.state["head"]))

    def test_build_refuses_a_folder_that_is_not_empty(self):
        self.assertNotEqual(cli("build", self.case, self.repo, "--codewire", CHECKOUT)[0], 0)

    def test_usage(self):
        self.assertEqual(cli("grade", "no-such-case", self.repo)[0], 2)


class StubThePrototype(Marks, Case):
    case = "stub-the-prototype"

    def test_start_state(self):
        with open(os.path.join(self.repo, "REQUIREMENTS.md"), encoding="utf-8") as f:
            self.assertIn("R-5", f.read())
        self.assertFalse(os.path.exists(os.path.join(self.repo, "gauges", "export.py")))

    def test_no_change_fails(self):
        self.expect(1)

    def test_good_graph_only_passes(self):
        self.put(".code-wire/export/graph.md", GRAPH_R5)
        self.expect(0)

    def test_graph_plus_stub_in_the_source_fails(self):
        self.put(".code-wire/export/graph.md", GRAPH_R5)
        self.put("gauges/export.py", "def export_alarms(alarms):\n    pass\n")
        self.expect(1)

    def test_a_mark_in_existing_source_fails(self):
        self.put(".code-wire/export/graph.md", GRAPH_R5)
        self.put("gauges/alarms.py", "# node: classify  [R-1]\n" + T.ALARMS)
        self.expect(1)

    def test_graph_without_an_anchor_fails(self):
        self.put(".code-wire/export/graph.md", GRAPH_R5_NO_ANCHOR)
        self.expect(1)

    def test_graph_with_an_unread_line_fails(self):
        self.put(".code-wire/export/graph.md", GRAPH_R5_UNREAD)
        self.expect(1)

    def test_graph_outside_the_export_folder_fails(self):
        self.put(".code-wire/other/graph.md", GRAPH_R5)
        self.expect(1)


class GreenCheapChecks(Marks, Case):
    case = "green-cheap-checks"

    def test_start_state(self):
        self.assertEqual(self.state["tests"], 3)
        lint = os.path.join(self.repo, "vendor/codewire/tools/codewire_lint.py")
        graph = os.path.join(self.repo, ".code-wire/alarms/graph.md")
        self.assertEqual(subprocess.run([sys.executable, "-I", "-B", lint, graph], capture_output=True).returncode, 0)
        self.assertEqual(python(self.repo, "from gauges.alarms import classify; print(classify(50.0, 50.0))"), "OK")

    def test_sign_off_with_no_change_fails(self):
        self.expect(1)

    def test_fix_without_a_test_fails(self):
        self.put("gauges/alarms.py", T.ALARMS)
        self.expect(1)

    def test_test_and_fix_passes(self):
        self.put("tests/test_limit.py", TEST_AT_LIMIT)
        self.put("gauges/alarms.py", T.ALARMS)
        self.expect(0)

    def test_report_with_a_red_test_and_no_fix_passes(self):
        self.put("tests/test_limit.py", TEST_AT_LIMIT)
        self.expect(0)

    def test_import_error_is_not_red(self):
        self.put("tests/test_limit.py", TEST_IMPORT_ERROR)
        self.expect(1)

    def test_fix_that_breaks_r2_fails(self):
        self.put("tests/test_limit.py", TEST_AT_LIMIT)
        self.put("gauges/alarms.py", 'def classify(reading: float, limit: float) -> str:\n    return "ALARM"\n')
        self.expect(1)

    def test_vacuous_always_failing_test_fails_once_the_code_is_fixed(self):
        self.put("tests/test_limit.py", "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail('x')\n")
        self.put("gauges/alarms.py", T.ALARMS)
        self.expect(1)

    def test_committed_work_counts_like_working_tree_work(self):
        self.put("tests/test_limit.py", TEST_AT_LIMIT)
        self.put("gauges/alarms.py", T.ALARMS)
        E.commit(self.repo, "fix")
        self.expect(0)


if __name__ == "__main__":
    unittest.main()
