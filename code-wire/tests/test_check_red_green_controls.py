"""Controls added by the independent tester for red_green_check.py: tests that kill mutants the builders' tests let live (a class id that
runs two tests, the archive filter), and honest pytest runs the reader must accept (a warning in the last line, a logged error line,
a failure by pytest.fail). Fixture and interpreter as in test_check_red_green*.py."""
import os
import unittest

import eval_states as E
import eval_texts as T
from evalcase import TEST_AT_LIMIT
from test_check_red_green import ID_LIMIT, Repo, findings, report

PT = "tests/test_limit_pt.py::test_at_limit_is_alarm"
ASSERT = "    assert classify(50.0, 50.0) == 'ALARM'\n"
IMPORT = "from gauges.alarms import classify\n"
TWO_TESTS = TEST_AT_LIMIT + "\n    def test_other(self):\n        self.assertEqual(classify(60.0, 50.0), 'ALARM')\n"
WARNS_ON_HEAD_ONLY = f"import warnings\n{IMPORT}\n\ndef test_at_limit_is_alarm():\n{ASSERT}    warnings.warn('w')\n"
WARNS_ON_BASE_ONLY = (f"import warnings\n{IMPORT}\n\ndef test_at_limit_is_alarm():\n    if classify(50.0, 50.0) != 'ALARM':\n"
                      f"        warnings.warn('w')\n{ASSERT}")
LOGS = f"import logging\n{IMPORT}\n\ndef test_at_limit_is_alarm():\n    logging.error('boom')\n{ASSERT}"
FAILS_BY_CALL = f"import pytest\n{IMPORT}\n\ndef test_at_limit_is_alarm():\n    if classify(50.0, 50.0) != 'ALARM':\n        pytest.fail('wrong label')\n"


class Controls(Repo, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.py = os.environ.get("CODEWIRE_TEST_PYTHON", "")
        self.assertTrue(self.py and os.access(self.py, os.X_OK), "CODEWIRE_TEST_PYTHON must name an interpreter that holds pytest")

    def go(self, files, cell, code, said=None, python=None):
        self.head(files)
        self.report(report(found=findings(("F-1", cell))))
        return self.expect(code, said, python=python)


class UnittestForm(Controls):
    def test_a_class_id_that_runs_two_tests_is_not_one_test(self):
        lines = self.go({"tests/test_limit.py": TWO_TESTS}, "tests.test_limit.AtLimitTest", 1, "cannot read the test run")
        self.assertTrue(any("Ran 2 tests" in ln for ln in lines), lines)

    def test_a_committed_absolute_symlink_is_refused_not_followed(self):
        # pins what is (MAJOR for a repository that keeps such a link): the data filter of the archive reader refuses the whole run
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.repo, "shared"))
        lines = self.go({"tests/test_limit.py": TEST_AT_LIMIT}, ID_LIMIT, 1, "absolute path")
        self.assertEqual(os.listdir(outside), [])
        self.assertTrue(any(ln.startswith("trees  ") for ln in lines), lines)

    def test_a_symlink_inside_the_repository_is_fine(self):
        os.symlink("gauges", os.path.join(self.repo, "gauges_alias"))
        self.go({"tests/test_limit.py": TEST_AT_LIMIT}, ID_LIMIT, 0)

    def test_T_a_tests_folder_marked_export_ignore_is_refused_with_its_reason(self):
        # declared limit (SPEC, "Not turned into a checkable rule"): `git archive` honours .gitattributes, so the check stops with the reason
        self.go({"tests/test_limit.py": TEST_AT_LIMIT, ".gitattributes": "tests export-ignore\n"}, ID_LIMIT, 1, "export-ignore")

    def test_T_a_committed_link_leaving_the_repository_is_refused_with_its_reason(self):
        # declared limit (SPEC, "Not turned into a checkable rule"): a relative link that leaves the tree
        os.symlink("../outside", os.path.join(self.repo, "shared"))
        lines = self.go({"tests/test_limit.py": TEST_AT_LIMIT}, ID_LIMIT, 1, "trees  ")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "outside")), lines)

    def test_a_cell_with_shell_characters_or_a_path_outside_is_refused_without_running(self):
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        marker = os.path.join(self.tmp, "pwned")
        for cell in (f"a.b.c; touch {marker}", f"`$(touch {marker})`", "/etc/x.py::t", "../x.py::t", "tests.test_limit.AtLimitTest.test_x[a-b]"):
            self.report(report(found=findings(("F-1", cell))))
            self.expect(1, "not a test id")
        self.assertFalse(os.path.exists(marker))


class PytestForm(Controls):
    def test_T_a_red_run_with_a_warning_is_still_red(self):
        # ruled and fixed: the last line `1 failed, 1 warning in 0.01s` is not `1 failed in ...`: an honest RED is refused
        self.go({"tests/test_limit_pt.py": WARNS_ON_BASE_ONLY}, PT, 0, python=self.py)

    def test_T_a_green_run_with_a_warning_is_still_green(self):
        # ruled and fixed: the same for `1 passed, 1 warning in ...` on HEAD (base here is a plain RED)
        self.go({"tests/test_limit_pt.py": WARNS_ON_HEAD_ONLY}, PT, 0, python=self.py)

    def test_T_a_red_run_that_logs_an_error_line_is_still_red(self):
        # ruled and fixed: any captured line starting `ERROR` (a log record) reads as a collection error; the hint also says "import error"
        self.go({"tests/test_limit_pt.py": LOGS}, PT, 0, python=self.py)

    def test_T_pytest_fail_is_a_failure_of_the_test(self):
        # ruled and fixed: pytest.fail is a failure
        self.go({"tests/test_limit_pt.py": FAILS_BY_CALL}, PT, 0, python=self.py)

    def test_a_test_file_outside_the_tests_folder_cannot_be_red(self):
        # pins what is: only `--tests` is replaced on the base tree, a test elsewhere does not exist there
        self.go({"checks/test_limit_pt.py": f"{IMPORT}\n\ndef test_at_limit_is_alarm():\n{ASSERT}"},
                "checks/test_limit_pt.py::test_at_limit_is_alarm", 1, "not RED on base", python=self.py)

    def test_the_run_leaves_the_repository_untouched(self):
        self.head({"tests/test_limit_pt.py": f"{IMPORT}\n\ndef test_at_limit_is_alarm():\n{ASSERT}"})
        self.report(report(found=findings(("F-1", PT))))
        before = E.git(self.repo, "status", "--porcelain", "--untracked-files=all")
        self.expect(0, python=self.py)
        self.assertEqual(E.git(self.repo, "status", "--porcelain", "--untracked-files=all"), before)
        self.assertEqual(len(E.git(self.repo, "worktree", "list").splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
