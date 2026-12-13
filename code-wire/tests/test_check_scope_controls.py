"""Controls added by the independent tester for scope_check.py and tree_check.py: each test kills a mutant of the script that the
builders' tests let live, or pins a behaviour found by probing and since ruled. The toy is the gauges repository of eval_states.base; invented vocabulary only."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import eval_states as E  # noqa: E402
import eval_texts as T  # noqa: E402

SCRIPTS = os.path.join(HERE, "..", "scripts")
CHECKOUT = os.path.abspath(os.path.join(HERE, "..", ".."))
RUN = ".code-wire/alarms"
TOOLS = "vendor/codewire/tools"
TWO = "## Slice\n\n- `gauges/alarms.py`\n- `gauges/report.py`\n"
TEMPLATE = {}


def setUpModule():
    TEMPLATE["tmp"] = tempfile.TemporaryDirectory()
    root = os.path.join(TEMPLATE["tmp"].name, "toy")
    os.makedirs(root)
    E.base(root, CHECKOUT)
    E.write(root, RUN + "/graph.md", E.graph(T.EX_FROM_CODE))
    E.write(root, RUN + "/scope.md", TWO)
    E.commit(root, "graph and scope")
    TEMPLATE["root"] = root
    TEMPLATE["base"] = E.git(root, "rev-parse", "HEAD~1")


def tearDownModule():
    TEMPLATE["tmp"].cleanup()


class Toy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "toy")
        shutil.copytree(TEMPLATE["root"], self.root, symlinks=True)
        self.base = TEMPLATE["base"]

    def call(self, script, args, env=None):
        p = subprocess.run([sys.executable, "-I", "-B", os.path.join(SCRIPTS, script), *args], cwd=self.root, capture_output=True,
                           text=True, encoding="utf-8", stdin=subprocess.DEVNULL, env=env)
        self.assertNotIn("Traceback", p.stderr + p.stdout, "a traceback is a defect")
        return p.returncode, p.stdout, p.stderr

    def scope(self, text=TWO, run=RUN):
        E.write(self.root, RUN + "/scope.md", text)
        return self.call("scope_check.py", ["--codewire", TOOLS, "--run", run])

    def tree(self, base=None):
        return self.call("tree_check.py", ["--run", RUN, "--base", base or self.base])

    def git(self, *args):
        return E.git(self.root, *args)


class ScopeControls(Toy):
    def test_run_with_a_dotdot_part_is_usage_not_read(self):
        code, out, err = self.scope(run=".code-wire/../.code-wire/alarms")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--run", err)
        self.assertEqual(self.scope()[0], 0)  # the twin: the plain spelling passes

    def test_a_real_file_with_a_glob_character_is_refused_by_name(self):
        E.write(self.root, "gauges/m[1].py", "def m():\n    return 1\n")
        code, out, _ = self.scope("## Slice\n\n- `gauges/alarms.py`\n- `gauges/m[1].py`\n")
        self.assertEqual(code, 1, out)
        self.assertIn("holds a glob character", out)

    def test_any_heading_after_the_slice_ends_it(self):
        code, out, _ = self.scope(TWO + "\n# Notes\n\nfree prose that is not an entry\n")
        self.assertEqual(code, 0, out)
        code, out, _ = self.scope(TWO + "\nfree prose under the slice\n")  # the twin: prose under the heading is refused
        self.assertEqual(code, 1, out)
        self.assertIn("not a slice entry", out)

    def test_a_folder_and_a_file_inside_it_count_the_file_once(self):
        code, out, _ = self.scope("## Slice\n\n- `gauges/alarms.py`\n- `gauges`\n")
        self.assertEqual(code, 0, out)  # pins what is: no gap, no double count
        self.assertIn('COUNTS {"files": 3, "defs": 3}', out)

    def test_T_source_with_a_byte_order_mark_is_python_and_is_counted(self):
        # defect: valid Python written with a UTF-8 BOM is refused "cannot be parsed" (the text is parsed as a str, not as bytes)
        E.write(self.root, "gauges/bom.py", "﻿def bom():\n    return 1\n")
        code, out, _ = self.scope("## Slice\n\n- `gauges/alarms.py`\n- `gauges/bom.py`\n")
        self.assertEqual(code, 0, out)

    def test_a_run_leaves_nothing_behind_in_the_repository(self):
        before = self.git("status", "--porcelain", "--untracked-files=all")
        self.scope()
        self.assertEqual(self.git("status", "--porcelain", "--untracked-files=all"), before)


class TreeControls(Toy):
    def test_a_file_moved_into_the_run_folder_still_counts_as_outside(self):
        # the rename hides the deleted path unless renames are switched off: `git diff --name-only` prints only the new name
        self.git("mv", "gauges/store.py", RUN + "/store.py")
        code, out, _ = self.tree()
        self.assertEqual(code, 1, out)
        self.assertIn("outside the run folder: gauges/store.py", out)

    def test_an_index_git_cannot_read_is_a_gap_not_a_pass(self):
        bad = os.path.join(self.tmp.name, "bad-index")
        with open(bad, "wb") as f:
            f.write(b"\x00\x01garbage")
        code, out, _ = self.call("tree_check.py", ["--run", RUN, "--base", self.base], env=dict(os.environ, GIT_INDEX_FILE=bad))
        self.assertEqual(code, 1, out)
        self.assertIn("git ls-files failed", out)
        self.assertIn("git diff failed", out)

    @unittest.skipUnless(os.name == "posix", "the stand-in git is a #!/bin/sh program")
    def test_a_git_listing_that_fails_is_a_gap_not_a_pass(self):
        fake = os.path.join(self.tmp.name, "bin")
        os.makedirs(fake)
        real = shutil.which("git")
        path = os.path.join(fake, "git")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nfor a in "$@"; do [ "$a" = ls-files ] && echo "fatal: broken index" >&2 && exit 128; done\nexec "{real}" "$@"\n')
        os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
        code, out, _ = self.call("tree_check.py", ["--run", RUN, "--base", self.base], env=dict(os.environ, PATH=fake + os.pathsep + os.environ["PATH"]))
        self.assertEqual(code, 1, out)
        self.assertIn("git ls-files failed", out)

    def test_a_base_that_is_not_an_ancestor_is_a_usage_error(self):
        self.git("checkout", "-q", "-b", "side", self.base)
        E.write(self.root, "gauges/side.py", "def side():\n    return 1\n")
        E.commit(self.root, "side")
        side = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "main")
        code, out, err = self.tree(base=side)  # ruled: a base that is not an ancestor of HEAD is a usage error
        self.assertEqual((code, out), (2, ""))
        self.assertIn("base is not an ancestor of HEAD", err)

    def test_a_branch_name_with_a_slash_is_a_base(self):
        self.git("branch", "feature/alarms-1", self.base)
        self.assertEqual(self.tree(base="feature/alarms-1")[0], 0)

    def test_option_like_bases_are_usage_errors(self):
        for value in ("--help", "-x", "--all", "HEAD~1^{tree}"):
            code, out, err = self.call("tree_check.py", ["--run", RUN, f"--base={value}"])
            self.assertEqual((code, out), (2, ""), value)

    def test_no_worktree_or_temp_folder_is_left(self):
        scratch = os.path.join(self.tmp.name, "scratch")
        os.makedirs(scratch)
        self.call("tree_check.py", ["--run", RUN, "--base", self.base], env=dict(os.environ, TMPDIR=scratch))
        self.assertEqual(os.listdir(scratch), [])
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        self.assertEqual(self.git("status", "--porcelain"), "")


if __name__ == "__main__":
    unittest.main()
