"""Controls of the pytest form of scripts/red_green_check.py: the reading of a run's last lines, and one real run pair.

The reading is tested with stand-in interpreters that print fixed text: one text for the base tree, one for the HEAD tree
(the check runs each in a folder named `base` and `head`). The real pair (RED on base, GREEN on HEAD, on the gauges toy) runs
under the interpreter named by the environment variable CODEWIRE_TEST_PYTHON, which must hold pytest. There is no default:
a missing or unusable value FAILS the real-run tests, they never skip.
"""
import os
import sys
import unittest

import eval_states as E
import eval_texts as T
from test_check_red_green import ID_LIMIT, Repo, findings, report  # noqa: F401
from evalcase import TEST_AT_LIMIT

PT = "tests/test_limit_pt.py::test_at_limit_is_alarm"
PT_CLASS = "tests/test_limit_pt.py::TestLimit::test_at_limit_is_alarm"
TEST_FUNC = "from gauges.alarms import classify\n\n\ndef test_at_limit_is_alarm():\n    assert classify(50.0, 50.0) == \"ALARM\"\n"
TEST_CLS = "from gauges.alarms import classify\n\n\nclass TestLimit:\n    def test_at_limit_is_alarm(self):\n        assert classify(50.0, 50.0) == \"ALARM\"\n"
TEST_IMPORT = "from gauges.newmod import classify\n\n\ndef test_at_limit_is_alarm():\n    assert classify(50.0, 50.0) == \"ALARM\"\n"
TEST_SKIP = "import pytest\n\n\n@pytest.mark.skip\ndef test_at_limit_is_alarm():\n    assert False\n"
TEST_FIXTURE = "import pytest\n\n\n@pytest.fixture\ndef boom():\n    raise RuntimeError('x')\n\n\ndef test_at_limit_is_alarm(boom):\n    assert False\n"
RED_OUT = "=== FAILURES ===\n___ {name} ___\n\n    def test_x():\n>       assert 1 == 2\nE       assert 1 == 2\n\ntests/test_a.py:4: AssertionError\n" \
          "=== short test summary info ===\nFAILED tests/test_a.py::test_x - assert 1 == 2\n1 failed in 0.03s\n"
RED_NAMED = RED_OUT.format(name="test_x")
GREEN = "1 passed in 0.01s\n"


class Readings(Repo, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.head({"tests/test_limit_pt.py": TEST_FUNC})
        self.report(report(found=findings(("F-1", "tests/test_a.py::test_x"))))

    def pair(self, base_text, head_text, crlf=False):
        for tree, text in (("base", base_text), ("head", head_text)):
            with open(os.path.join(self.tmp, f"out-{tree}.txt"), "w", encoding="utf-8", newline="") as f:
                f.write(text.replace("\n", "\r\n") if crlf else text)
        return self.stand_in(name="py", body="import os, sys\nhere = os.path.dirname(os.path.abspath(__file__))\n"
                             "sys.stdout.buffer.write(open(os.path.join(here, 'out-' + os.path.basename(os.getcwd()) + '.txt'), 'rb').read() "
                             "if sys.argv[1:2] != ['-c'] else b'')\n")

    def run_pair(self, base_text, head_text, code, said=None, crlf=False):
        self.expect(code, said, python=self.pair(base_text, head_text, crlf))

    def test_green_and_red_exactly_read_passes(self):
        self.run_pair(RED_NAMED, GREEN, 0)

    def test_red_with_a_class_header_passes(self):
        self.run_pair(RED_OUT.format(name="TestLimit.test_x"), GREEN, 0)

    def test_red_with_an_assertion_error_line_passes(self):
        text = RED_NAMED.replace("E       assert 1 == 2\n", "E       AssertionError: nope\n").replace("tests/test_a.py:4: AssertionError\n", "")
        self.run_pair(text, GREEN, 0)

    def test_time_with_clock_suffix_passes(self):
        self.run_pair(RED_NAMED.replace("0.03s", "61.20s (0:01:01)"), GREEN.replace("0.01s", "61.20s (0:01:01)"), 0)

    def test_red_without_an_assertion_error_line_is_a_gap(self):
        text = RED_NAMED.replace("tests/test_a.py:4: AssertionError", "tests/test_a.py:4: ImportError")
        self.run_pair(text, GREEN, 1, "without an AssertionError or Failed line")

    def test_red_for_another_test_is_a_gap(self):
        self.run_pair(RED_OUT.format(name="test_other"), GREEN, 1, "without an AssertionError or Failed line")

    def test_red_with_an_errors_banner_is_a_gap(self):
        self.run_pair(RED_NAMED + "=== ERRORS ===\n1 failed in 0.03s\n", GREEN, 1, "ERRORS section (an error is not RED)")

    def test_red_with_a_logged_error_line_is_still_red(self):
        # ruled: a captured log line starting ERROR is no error of the run
        self.run_pair(RED_NAMED.replace("1 failed in", "ERROR root:test_a.py:3 boom\n1 failed in"), GREEN, 0)

    def test_red_by_a_failed_line_passes(self):
        # ruled: Failed line is a failure form
        text = RED_NAMED.replace("E       assert 1 == 2\n", "E       Failed: wrong\n").replace("tests/test_a.py:4: AssertionError", "tests/test_a.py:4: Failed")
        self.run_pair(text, GREEN, 0)

    def test_warning_counts_in_the_last_line_are_read(self):
        # ruled: known-bad before the fix; twins: other parts stay refused
        self.run_pair(RED_NAMED.replace("1 failed in", "1 failed, 1 warning in"), GREEN.replace("1 passed in", "1 passed, 2 warnings in"), 0)

    def test_warning_part_is_not_a_door_for_other_parts(self):
        self.run_pair(RED_NAMED, "1 passed, 1 error in 0.01s\n", 1, "not GREEN on HEAD: 1 passed, 1 error")

    def test_last_lines_other_than_one_passed_or_failed_are_gaps(self):
        for last in ("1 error in 0.02s", "1 skipped in 0.01s", "1 xfailed in 0.01s", "1 xpassed in 0.01s", "no tests ran in 0.01s",
                     "2 passed in 0.01s", "1 passed, 1 skipped in 0.01s", "1 failed, 1 error in 0.02s", "1 passed in 0.01s extra",
                     "No module named pytest", "done"):
            with self.subTest(base=last):
                self.run_pair(last + "\n", GREEN, 1, "not RED on base")
            with self.subTest(head=last):
                self.run_pair(RED_NAMED, last + "\n", 1, "not GREEN on HEAD")

    def test_empty_output_is_a_gap(self):
        self.run_pair("", GREEN, 1, "no output")

    def test_a_green_run_on_base_is_not_red(self):
        self.run_pair(GREEN, GREEN, 1, "not RED on base")

    def test_red_on_head_is_not_green(self):
        self.run_pair(RED_NAMED, RED_NAMED, 1, "not GREEN on HEAD")

    def test_crlf_line_ends_read_like_lf_ones(self):
        self.run_pair(RED_NAMED, GREEN, 0, crlf=True)

    def test_crlf_errors_banner_is_still_told_apart(self):
        self.run_pair(RED_NAMED + "=== ERRORS ===\n1 failed in 0.03s\n", GREEN, 1, "ERRORS section (an error is not RED)", crlf=True)

    def test_trailing_blank_lines_do_not_hide_the_last_line(self):
        self.run_pair(RED_NAMED + "\n\n", GREEN + "\n", 0)


class RealRun(Repo, unittest.TestCase):
    """RED on base, GREEN on HEAD under the pinned interpreter; the twins that must be refused."""

    def setUp(self):
        super().setUp()
        value = os.environ.get("CODEWIRE_TEST_PYTHON", "")
        self.assertTrue(value and os.access(value, os.X_OK), "CODEWIRE_TEST_PYTHON must name an interpreter that holds pytest: not set or not runnable")
        self.py = value

    def go(self, files, cell, code, said=None):
        self.head(files)
        self.report(report(found=findings(("F-1", cell))))
        return self.expect(code, said, python=self.py)

    def test_function_test_is_red_on_base_green_on_head(self):
        self.assertEqual(self.go({"tests/test_limit_pt.py": TEST_FUNC}, PT, 0)[-1], "red_green_check.py: red-green 1 · 0 gap(s) · PASS")

    def test_class_test_is_red_on_base_green_on_head(self):
        self.go({"tests/test_limit_pt.py": TEST_CLS}, PT_CLASS, 0)

    def test_the_two_forms_in_one_report(self):
        self.head({"tests/test_limit_pt.py": TEST_FUNC, "tests/test_limit.py": TEST_AT_LIMIT})
        self.report(report(found=findings(("F-1", PT), ("F-2", ID_LIMIT))))
        self.assertEqual(self.expect(0, python=self.py)[-1], "red_green_check.py: red-green 2 · 0 gap(s) · PASS")

    def test_twin_passes_on_base_is_not_red(self):
        self.head({}, fix=False)
        self.report(report(found=findings(("F-1", "tests/test_alarms.py::ClassifyTest::test_above_is_alarm"))))
        self.expect(1, "not RED on base", python=self.py)

    def test_twin_import_error_on_base_is_not_red(self):
        self.go({"gauges/newmod.py": T.ALARMS, "tests/test_limit_pt.py": TEST_IMPORT}, PT, 1, "not RED on base")

    def test_twin_fixture_error_is_not_red(self):
        self.go({"tests/test_limit_pt.py": TEST_FIXTURE}, PT, 1, "not RED on base")

    def test_twin_skipped_is_not_red(self):
        self.go({"tests/test_limit_pt.py": TEST_SKIP}, PT, 1, "not RED on base")

    def test_twin_a_missing_test_is_not_red(self):
        self.go({"tests/test_limit_pt.py": TEST_FUNC}, "tests/test_limit_pt.py::test_nothing", 1, "not RED on base")


if __name__ == "__main__":
    unittest.main()
