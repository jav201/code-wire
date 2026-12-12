"""Controls of scripts/red_green_check.py (R5), unittest form. Each refusal ships its known-bad input and a twin that passes.

Rows G1 to G8 of the contract are the tests named test_G<n>_...; the usage rows (exit 2) are test_usage_...
The fixture is the gauges toy of eval_states.base: a commit `base` whose classify has an off-by-one bug, then a fix commit (HEAD).
"""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

import eval_states as E
import eval_texts as T
from evalcase import CHECKOUT, TEST_AT_LIMIT, TEST_IMPORT_ERROR

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "red_green_check.py")
RUN = ".code-wire/alarms"
BUG = T.ALARMS.replace(">=", ">")
ID_LIMIT = "tests.test_limit.AtLimitTest.test_at_limit_is_alarm"
NONE = "none.\n"
TABLE = "| id | requirement | test |\n|---|---|---|\n"
SKIPPED = TEST_AT_LIMIT.replace("    def test_at", "    @unittest.skip('x')\n    def test_at")
FAILS_ALWAYS = TEST_AT_LIMIT.replace('self.assertEqual(classify(50.0, 50.0), "ALARM")', "self.fail('x')")
TEST_NEW_MODULE = TEST_IMPORT_ERROR.replace("gauges.nothing", "gauges.newmod")


def findings(*rows):
    return TABLE + "".join(f"| {i} | R-1 | `{t}` |\n" for i, t in rows)


def report(callers=NONE, drift=NONE, found=NONE):
    return f"# Report\n\n## Callers\n\n{callers}\n## Extractor findings\n\n{drift}\n## Findings\n\n{found}"


class Repo:
    """Mixin: a scratch repository with a buggy base commit; `head` adds the fix and the given test files."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cw-rgtest-")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        E.base(self.repo, CHECKOUT)
        E.write(self.repo, "gauges/alarms.py", BUG)
        E.commit(self.repo, "bug")
        self.base = E.git(self.repo, "rev-parse", "HEAD")

    def head(self, files, fix=True):
        if fix:
            E.write(self.repo, "gauges/alarms.py", T.ALARMS)
        for rel, text in (files or {"notes.txt": "x\n"}).items():
            E.write(self.repo, rel, text)
        E.commit(self.repo, "head")

    def report(self, text):
        E.write(self.repo, f"{RUN}/report.md", text)

    def stand_in(self, text="done\n", name="py", body=None):
        program = body if body is not None else f"import sys\nsys.stdout.write({text!r})\n"
        path = os.path.join(self.tmp, name)
        if os.name != "nt":
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"#!{sys.executable}\n{program}")
            os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
            return path
        with open(path + ".py", "w", encoding="utf-8") as f:
            f.write(program)
        with open(path + ".cmd", "w", encoding="utf-8") as f:
            f.write(f'@"{sys.executable}" "{os.path.abspath(path + ".py")}" %*\n')
        return path + ".cmd"

    def check(self, stage="C", run=RUN, base=None, tests="tests", python=None, extra=(), cwd=None, env=None):
        argv = [sys.executable, "-I", "-B", SCRIPT, "--stage", stage, "--run", run, "--base", base or self.base,
                "--tests", tests, "--python", python or sys.executable, *extra]
        p = subprocess.run(argv, cwd=cwd or self.repo, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, env=env)
        self.assertNotIn("Traceback", p.stderr + p.stdout, "a traceback is a defect")
        return p.returncode, p.stdout.strip().splitlines(), p.stderr

    def expect(self, code, text=None, **kw):
        got, lines, err = self.check(**kw)
        self.assertEqual(got, code, (lines, err))
        if text is not None:
            self.assertTrue(any(text in ln for ln in lines + [err]), (text, lines, err))
        if code in (0, 1):
            self.assertTrue(lines[-1].startswith("red_green_check.py: ") and lines[-1].endswith(("PASS", "FAIL")), lines)
            self.assertTrue(lines[-2].startswith("COUNTS {"), lines)
        return lines


class RedGreen(Repo, unittest.TestCase):
    def good(self):
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        self.report(report(found=findings(("F-1", ID_LIMIT))))

    def test_G1_red_on_base_green_on_head_passes(self):
        self.good()
        lines = self.expect(0)
        self.assertEqual(lines[-1], "red_green_check.py: red-green 1 · 0 gap(s) · PASS")

    def test_G1_pythonpath_of_the_caller_does_not_reach_the_test_run(self):
        self.good()
        poison = os.path.join(self.tmp, "poison")
        os.makedirs(poison)
        E.write(poison, "sitecustomize.py", "import atexit\natexit.register(print, 'poisoned')\n")
        self.expect(0, env=dict(os.environ, PYTHONPATH=poison))

    def test_G1_the_repository_is_left_untouched(self):
        self.good()
        before = E.git(self.repo, "status", "--porcelain", "--untracked-files=all")
        self.expect(0)
        self.assertEqual(E.git(self.repo, "status", "--porcelain", "--untracked-files=all"), before)

    def test_G1_two_rows_count_two(self):
        self.head({"tests/test_limit.py": TEST_AT_LIMIT, "tests/test_again.py": TEST_AT_LIMIT.replace("AtLimitTest", "AtLimitAgain")})
        self.report(report(found=findings(("F-1", ID_LIMIT), ("F-2", "tests.test_again.AtLimitAgain.test_at_limit_is_alarm"))))
        self.assertEqual(self.expect(0)[-1], "red-green 2 · 0 gap(s) · PASS".join(["red_green_check.py: ", ""]))

    def test_G2_import_error_is_not_red(self):
        self.head({"gauges/newmod.py": T.ALARMS, "tests/test_new.py": TEST_NEW_MODULE})
        self.report(report(found=findings(("F-1", "tests.test_new.T.test_x"))))
        lines = self.expect(1, "not RED on base")
        self.assertTrue(any("errors=1 (an import error is not RED)" in ln for ln in lines), lines)

    def test_G3_passes_on_base_is_not_red(self):
        self.head({}, fix=False)
        self.report(report(found=findings(("F-1", "tests.test_alarms.ClassifyTest.test_above_is_alarm"))))
        self.expect(1, "not RED on base")

    def test_G3_fails_on_head_is_not_green(self):
        self.head({"tests/test_limit.py": FAILS_ALWAYS})
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        self.expect(1, "not GREEN on HEAD")

    def test_G3_skipped_is_not_red_and_not_green(self):
        self.head({"tests/test_limit.py": SKIPPED})
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        self.expect(1, "OK (skipped=1)")

    def test_G3_base_and_head_swapped_fails(self):
        self.good()
        got, lines, _ = self.check(base=E.git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(got, 1, lines)

    def test_G3_a_test_that_is_not_there_is_not_red(self):
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        self.report(report(found=findings(("F-1", "tests.test_limit.AtLimitTest.test_missing"))))
        self.expect(1, "not RED on base")

    def test_G4_refused_cells(self):
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        for cell in ("RED, see transcript", "a.b", "tests/../x.py::test_x", "/etc/x.py::test_x", "-x.py::t", "tests/test_a.py",
                     "tests.test_limit.AtLimitTest.test_at_limit_is_alarm; echo", "tests/a.py::t::u::v", "tests\\a.py::t"):
            with self.subTest(cell=cell):
                self.report(report(found=findings(("F-1", cell))))
                self.expect(1, "not a test id")

    def test_G4_twin_a_unittest_id_is_run(self):
        self.good()
        self.expect(0)

    def test_G5_unreadable_run_is_a_gap(self):
        self.good()
        self.expect(1, "cannot read the test run", python=self.stand_in("done\n"))

    def test_G5_a_stand_in_that_says_ok_without_ran_line_is_a_gap(self):
        self.good()
        self.expect(1, "cannot read the test run", python=self.stand_in("OK\n"))

    def test_G6_python_not_runnable_exits_2(self):
        self.good()
        got, lines, err = self.check(python=os.path.join(self.tmp, "no-such-python"))
        self.assertEqual((got, lines), (2, []), err)

    def test_G7_stage_c_without_findings_is_a_gap(self):
        self.head({})
        self.report(report())
        self.expect(1, "name its test")

    def test_G7_stage_a_names_a_finding_but_has_none(self):
        self.head({})
        self.report(report(callers="| caller | callee | ruling |\n|---|---|---|\n| a | b | finding F-1 |\n"))
        self.expect(1, "names a finding", stage="A")

    def test_G8_stage_a_with_none_and_no_finding_named_passes(self):
        self.head({})
        self.report(report())
        lines = self.expect(0, stage="A")
        self.assertEqual(lines[-1], "red_green_check.py: red-green 0 · 0 gap(s) · PASS")

    def test_G8_twin_stage_a_with_a_fits_ruling_passes(self):
        self.head({})
        self.report(report(callers="| caller | callee | ruling |\n|---|---|---|\n| a | b | fits |\n"))
        self.expect(0, stage="A")


class Reports(Repo, unittest.TestCase):
    def test_missing_report_is_a_gap(self):
        self.head({})
        os.makedirs(os.path.join(self.repo, RUN))
        self.expect(1, "nothing to inspect")

    def test_typed_result_column_is_refused_by_the_shared_reader(self):
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        self.report(report(found="| id | requirement | test | result |\n|---|---|---|---|\n| F-1 | R-1 | `x.y.z` | RED |\n"))
        self.expect(1, "header must be exactly")

    def test_report_with_no_findings_heading_is_a_gap(self):
        self.head({})
        self.report("# Report\n")
        self.expect(1, "Findings")


class Usage(Repo, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        self.report(report(found=findings(("F-1", ID_LIMIT))))

    def no_output(self, **kw):
        got, lines, err = self.check(**kw)
        self.assertEqual((got, lines), (2, []), err)

    def test_usage_twin_the_plain_call_passes(self):
        self.expect(0)

    def test_usage_absolute_run(self):
        self.no_output(run=os.path.join(self.repo, RUN))

    def test_usage_dotdot_and_backslash_and_empty_part(self):
        for run in ("../repo/" + RUN, ".code-wire\\alarms", ".code-wire//alarms", ""):
            with self.subTest(run=run):
                self.no_output(run=run)

    def test_usage_run_is_not_a_folder(self):
        self.no_output(run=RUN + "/report.md")

    def test_usage_a_linked_report_is_refused_and_not_read(self):
        # ruled: a link at report.md (or another name the script uses) is exit 2, nothing read; twin: the plain file runs (test_usage_twin)
        target = os.path.join(self.tmp, "secret.md")
        with open(target, "w", encoding="utf-8") as f:
            f.write("TOKEN-IN-THE-TARGET\n")
        os.remove(os.path.join(self.repo, RUN, "report.md"))
        os.symlink(target, os.path.join(self.repo, RUN, "report.md"))
        got, lines, err = self.check()
        self.assertEqual((got, lines), (2, []), err)
        self.assertIn("report.md is a link", err)
        self.assertNotIn("TOKEN-IN-THE-TARGET", err)

    def test_usage_run_through_a_symbolic_link(self):
        os.symlink(os.path.join(self.repo, ".code-wire"), os.path.join(self.repo, "link"))
        self.no_output(run="link/alarms")

    def test_usage_base_not_a_commit(self):
        self.no_output(base="no-such-rev")
        self.no_output(base="-x")

    def test_usage_extra_or_missing_argument(self):
        self.no_output(extra=("--surprise", "1"))
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--stage", "C", "--run", RUN], cwd=self.repo, capture_output=True)
        self.assertEqual(p.returncode, 2)

    def test_usage_stage_not_c_or_a(self):
        self.no_output(stage="P")

    def test_usage_not_a_git_work_tree(self):
        outside = tempfile.mkdtemp(prefix="cw-rgnogit-")
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        os.makedirs(os.path.join(outside, RUN))
        self.no_output(cwd=outside)

    def test_usage_base_not_an_ancestor_of_head(self):
        # ruled: a side branch commit is a commit but not an ancestor; twin: the real base passes (test_usage_twin)
        E.git(self.repo, "checkout", "-q", "-b", "side", self.base)
        E.write(self.repo, "side.txt", "x\n")
        E.git(self.repo, "add", "side.txt")
        E.git(self.repo, "commit", "-q", "-m", "side")
        side = E.git(self.repo, "rev-parse", "HEAD")
        E.git(self.repo, "checkout", "-q", "main")
        got, lines, err = self.check(base=side)
        self.assertEqual((got, lines), (2, []), err)
        self.assertIn("base is not an ancestor of HEAD", err)

    def test_usage_tests_folder_with_dotdot(self):
        self.no_output(tests="../tests")

    def test_head_without_the_tests_folder_is_a_gap(self):
        self.expect(1, "holds no", tests="spec")


if __name__ == "__main__":
    unittest.main()
