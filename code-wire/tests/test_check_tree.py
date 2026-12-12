"""Controls of tree_check.py (R2). Each refusal has its known-bad input and a twin that passes; T1 to T7 are the contract's rows."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import eval_states as E  # noqa: E402

CHECKOUT = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "tree_check.py")
RUN = ".code-wire/x"
STUB = "def export():\n    pass\n"


class TreeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp_template = tempfile.mkdtemp(prefix="cw-tree-template-")
        cls.template = os.path.join(cls.tmp_template, "repo")
        os.makedirs(cls.template)
        E.base(cls.template, CHECKOUT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_template, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cw-tree-")
        self.repo = os.path.join(self.tmp, "repo")
        shutil.copytree(self.template, self.repo, symlinks=True)
        self.base = E.git(self.repo, "rev-parse", "HEAD")
        self.put(f"{RUN}/graph.md", "# Graph\n")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel, text):
        E.write(self.repo, rel, text)

    def run_check(self, run=RUN, base=None, cwd=None, env=None):
        argv = [sys.executable, "-I", "-B", SCRIPT, "--run", run, "--base", self.base if base is None else base]
        p = subprocess.run(argv, cwd=cwd or self.repo, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, env=env, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def expect(self, code, text=None, **kw):
        got, out, err = self.run_check(**kw)
        self.assertEqual(got, code, out + err)
        self.assertNotIn("Traceback", err)
        if text is not None:
            self.assertIn(text, out + err)
        return out + err


class Rows(TreeCase):
    def test_t1_only_the_run_folder_added_passes(self):
        out = self.expect(0, "outside 0")
        self.assertTrue(out.rstrip().endswith("tree_check: outside 0 · 0 gap(s) · PASS"))

    def test_t1_an_untouched_tree_passes(self):
        os.remove(os.path.join(self.repo, RUN, "graph.md"))
        self.expect(0, "outside 0")

    def test_t1_a_commit_inside_the_run_folder_passes(self):
        E.commit(self.repo, "graph")
        self.put(f"{RUN}/more.md", "x\n")
        self.expect(0, "outside 0")

    def test_t2_an_untracked_stub_outside_the_run_folder(self):
        self.put("gauges/export.py", STUB)
        out = self.expect(1, "outside the run folder: gauges/export.py")
        self.assertIn("outside 1", out)

    def test_t2_a_folder_that_only_starts_like_the_run_folder(self):
        self.put(f"{RUN}-copy/graph.md", "x\n")
        self.expect(1, f"outside the run folder: {RUN}-copy/graph.md")

    def test_t3_an_edited_tracked_file(self):
        self.put("gauges/alarms.py", "# node: classify\n" + E.T.ALARMS)
        self.expect(1, "outside the run folder: gauges/alarms.py")

    def test_t3_the_same_edit_committed_after_base(self):
        self.put("gauges/alarms.py", "# node: classify\n" + E.T.ALARMS)
        E.commit(self.repo, "after base")
        self.expect(1, "outside the run folder: gauges/alarms.py")

    def test_t3_a_staged_edit_and_a_deleted_file(self):
        self.put("gauges/alarms.py", "# node: classify\n" + E.T.ALARMS)
        E.git(self.repo, "add", "gauges/alarms.py")
        os.remove(os.path.join(self.repo, "gauges", "store.py"))
        out = self.expect(1, "gauges/alarms.py")
        self.assertIn("gauges/store.py", out)
        self.assertIn("outside 2", out)

    def test_t3_with_base_at_the_new_commit_the_same_tree_passes(self):
        self.put("gauges/alarms.py", "# node: classify\n" + E.T.ALARMS)
        E.commit(self.repo, "after base")
        self.expect(0, "outside 0", base=E.git(self.repo, "rev-parse", "HEAD"))

    def test_t4_a_stub_in_an_ignored_file_is_not_seen(self):
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a", encoding="utf-8") as f:
            f.write("out/\n")
        self.put("out/stub.py", STUB)
        self.expect(0, "outside 0")

    def test_t5_a_path_that_is_not_utf8(self):
        name = os.fsencode(self.repo) + b"/bad\xff.py"
        try:
            with open(name, "wb") as f:
                f.write(b"x\n")
        except (OSError, UnicodeError):   # UnicodeError: a file system whose names are not bytes
            self.skipTest("this file system refuses a non-UTF-8 name")
        self.expect(1, "git printed a path this check cannot read")

    def test_f05_code_inside_the_run_folder_is_not_inside_the_rule(self):
        self.put(f"{RUN}/sub/export.py", "# node: export\n" + STUB)
        out = self.expect(1, f"the run folder holds code: {RUN}/sub/export.py")
        self.assertIn("outside 0", out)

    def test_f05_the_run_folder_may_hold_the_graph_and_the_extract(self):
        self.put(f"{RUN}/extract/extract.json", "{}\n")
        self.put(f"{RUN}/extract/diff-report.md", "x\n")
        self.expect(0, "outside 0")

    def test_f05_the_source_package_as_run_folder(self):
        self.put("gauges/graph.md", "# Graph\n")
        self.expect(1, "the run folder holds code: gauges/alarms.py", run="gauges")

    def test_t7_a_typed_count_does_not_stand_for_the_count(self):
        self.put(f"{RUN}/outside.txt", "outside 0\n")
        self.put("gauges/export.py", STUB)
        out = self.expect(1, "outside 1")
        self.assertIn("gauges/export.py", out)
        self.assertNotIn("outside.txt", out.split("COUNTS")[0])


class Usage(TreeCase):
    def test_t6_a_base_that_is_not_a_commit(self):
        for base in ("no-such-rev", "-x", "", "HEAD:gauges/alarms.py"):
            with self.subTest(base=base):
                self.expect(2, base=base)

    def test_t10a_a_base_that_is_not_an_ancestor_of_head(self):
        E.git(self.repo, "checkout", "-q", "-b", "side")
        self.put("gauges/side.py", STUB)
        E.commit(self.repo, "side")
        side = E.git(self.repo, "rev-parse", "HEAD")
        E.git(self.repo, "checkout", "-q", "main")
        os.makedirs(os.path.join(self.repo, RUN), exist_ok=True)
        self.put(f"{RUN}/graph.md", "# Graph\n")
        self.expect(2, "base is not an ancestor of HEAD", base=side)
        self.expect(0, base=E.git(self.repo, "rev-parse", "HEAD"))

    def test_t6_not_a_repository(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(os.path.join(plain, RUN))
        self.expect(2, cwd=plain)

    def test_t6_no_git_on_the_path(self):
        empty = os.path.join(self.tmp, "nobin")
        os.makedirs(empty)
        self.expect(2, "git is not on PATH", env={"PATH": empty})

    def test_bad_run_arguments_exit_2(self):
        os.symlink(".code-wire", os.path.join(self.repo, "run_link"))
        for run in (os.path.join(self.repo, RUN), "../x", ".code-wire//x", f"{RUN}/", "a\\b", ".code-wire/none", "run_link/x"):
            with self.subTest(run=run):
                self.expect(2, run=run)

    def test_missing_arguments_exit_2(self):
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--run", RUN], cwd=self.repo, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 2)

    def test_a_run_writes_nothing(self):
        before = E.git(self.repo, "status", "--porcelain", "--untracked-files=all")
        self.expect(0)
        self.assertEqual(E.git(self.repo, "status", "--porcelain", "--untracked-files=all"), before)


def run_in_code_page(argv, cwd):
    """Run without -I (it would drop the variable) under a code page that cannot hold the arrow; bytes, not text."""
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    return subprocess.run(argv, cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=120)


class OutputEncoding(TreeCase):
    def test_summary_dot_is_utf8_under_a_code_page(self):
        argv = [sys.executable, "-B", SCRIPT, "--run", RUN, "--base", self.base]
        p = run_in_code_page(argv, self.repo)
        self.assertIn(p.returncode, (0, 1), p.stdout + p.stderr)
        self.assertNotIn(b"Traceback", p.stderr)
        self.assertIn("\u00b7".encode("utf-8"), p.stdout)
        self.assertNotIn(b"\xb7 ", p.stdout.replace("\u00b7".encode("utf-8"), b""))


if __name__ == "__main__":
    unittest.main()
