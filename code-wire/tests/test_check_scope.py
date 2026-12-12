"""Controls of scope_check.py (R1). Each refusal has its known-bad input and a twin that passes; S1 to S7 are the contract's rows."""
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
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "scope_check.py")
TOOLS = "vendor/codewire/tools"
RUN = ".code-wire/alarms"
MSG_SMALL = "small: one file holds code and no other file calls into it; the method is not used (R1)"


def slice_text(*paths):
    return "# Scope\n\n## Slice\n\n" + "".join(f"- `{p}`\n" for p in paths)


class ScopeCase(unittest.TestCase):
    template = None

    @classmethod
    def setUpClass(cls):
        cls.tmp_template = tempfile.mkdtemp(prefix="cw-scope-template-")
        cls.template = os.path.join(cls.tmp_template, "repo")
        os.makedirs(cls.template)
        E.base(cls.template, CHECKOUT)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp_template, ignore_errors=True)

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cw-scope-")
        self.repo = os.path.join(self.tmp, "repo")
        shutil.copytree(self.template, self.repo, symlinks=True)
        os.makedirs(os.path.join(self.repo, RUN))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, rel, text):
        E.write(self.repo, rel, text)

    def scope(self, *paths):
        self.put(f"{RUN}/scope.md", slice_text(*paths))

    def run_check(self, run=RUN, codewire=TOOLS, cwd=None, env=None, extra=()):
        argv = [sys.executable, "-I", "-B", SCRIPT, "--codewire", codewire, "--run", run, *extra]
        p = subprocess.run(argv, cwd=cwd or self.repo, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env, timeout=120)
        return p.returncode, p.stdout, p.stderr

    def expect(self, code, text=None, **kw):
        got, out, err = self.run_check(**kw)
        self.assertEqual(got, code, out + err)
        self.assertNotIn("Traceback", err)
        if text is not None:
            self.assertIn(text, out + err)
        return out + err


class Rows(ScopeCase):
    def test_s1_two_files_pass(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        out = self.expect(0, "files 2 · defs 2")
        self.assertIn("COUNTS {\"files\": 2, \"defs\": 2}", out)
        self.assertTrue(out.rstrip().endswith("· 0 gap(s) · PASS"))

    def test_s1_a_folder_counts_its_files(self):
        self.scope("gauges")
        self.expect(0, "files 3 · defs 3")

    def test_s2_one_file_with_code_is_small(self):
        # store.py: its only caller is tests/test_store.py, and tests are not searched for callers
        self.scope("gauges/store.py", "gauges/__init__.py")
        out = self.expect(1, MSG_SMALL)
        self.assertIn("files 1 · defs 1 · callers 0", out)

    def test_s2_one_file_with_a_caller_outside_the_slice_is_not_small(self):
        # the measured defect: the hand-over slice `gauges/alarms.py`, called by gauges/report.py, was `small`
        self.scope("gauges/alarms.py")
        out = self.expect(0, "files 1 · defs 1 · callers 1 · 0 gap(s) · PASS")
        self.assertNotIn(MSG_SMALL, out)
        self.assertIn("INFO callers outside the slice (read them in C or A): gauges/report.py\n", out)

    def test_s2_a_call_at_module_level_or_a_def_read_as_a_value_is_a_caller(self):
        for text in ("from gauges.store import write_alarms\n\nwrite_alarms([], 'out.txt')\n",
                     "from gauges.store import write_alarms\n\n\ndef keep():\n    return [write_alarms]\n"):
            with self.subTest(text=text):
                self.put("pkg/use.py", text)
                self.scope("gauges/store.py")
                self.expect(0, "callers 1 · 0 gap(s) · PASS")

    def test_s2_a_caller_file_that_cannot_be_parsed_is_a_gap_not_a_pass(self):
        self.put("gauges/broken.py", "def (:\n")
        for entry in ("gauges/store.py", "gauges/alarms.py"):
            with self.subTest(entry=entry):
                self.scope(entry)
                out = self.expect(1, "CALLER  `gauges/broken.py` cannot be parsed")
                self.assertNotIn(MSG_SMALL, out)

    def test_s2_a_caller_in_a_skipped_folder_or_a_test_is_not_searched(self):
        for folder in ("pkg/node_modules", "tests"):
            self.put(f"{folder}/dep.py", "from gauges.store import write_alarms\n\nwrite_alarms([], 'x')\n")
            self.put(f"{folder}/bad.py", "def (:\n")
        self.scope("gauges/store.py")
        self.expect(1, MSG_SMALL)

    def test_s2_two_files_are_not_searched_for_callers(self):
        self.put("gauges/broken.py", "def (:\n")
        self.scope("gauges/store.py", "gauges/report.py")
        out = self.expect(0, 'COUNTS {"files": 2, "defs": 2}\n')
        self.assertNotIn("INFO", out)

    def test_s7_an_extractor_without_the_call_reader_is_usage(self):
        old = os.path.join(self.tmp, "old-tools")
        os.makedirs(old)
        with open(os.path.join(old, "codewire_extract.py"), "w", encoding="utf-8") as f:
            f.write("SKIP_DIRS = set()\n\n\ndef defs_with_qualnames(tree):\n    return []\n")
        self.scope("gauges/alarms.py")
        self.expect(2, "no by-name call reader", codewire=old)

    def test_s2_a_slice_with_no_function_has_nothing_to_inspect(self):
        self.scope("gauges/__init__.py")
        self.expect(1, "nothing to inspect")

    def test_s3_no_scope_md(self):
        self.expect(2, f"no slice declared in {RUN}/scope.md")

    def test_s3_no_slice_heading(self):
        self.put(f"{RUN}/scope.md", "# Scope\n\n- `gauges/alarms.py`\n- `gauges/report.py`\n")
        self.expect(2, "no slice declared")

    def test_s3_heading_with_no_entry(self):
        self.put(f"{RUN}/scope.md", "# Scope\n\n## Slice\n\n\n## Notes\n\n- `gauges/alarms.py`\n")
        self.expect(2, "no slice declared")

    def test_s3_only_the_lines_up_to_the_next_heading_count(self):
        self.put(f"{RUN}/scope.md", slice_text("gauges/alarms.py", "gauges/report.py") + "\n## Notes\n\nfiles: 9\n")
        self.expect(0, "files 2 · defs 2")

    def test_s4_each_bad_entry_names_its_fault(self):
        self.put("notes.txt", "x\n")
        cases = (("gauges/*.py", "holds a glob character"), ("../x.py", "not a relative path"), ("gauges/gone.py", "does not exist"),
                 ("notes.txt", "not a .py file or a folder"), ("/etc/hosts", "not a relative path"), ("gauges\\alarms.py", "not a relative path"))
        for entry, fault in cases:
            with self.subTest(entry=entry):
                self.scope(entry, "gauges/alarms.py", "gauges/report.py")
                out = self.expect(1, fault)
                self.assertIn("line 5:", out)

    def test_s4_the_same_file_twice(self):
        self.scope("gauges/alarms.py", "gauges/report.py", "gauges/alarms.py")
        self.expect(1, "line 7: `gauges/alarms.py` is listed twice")

    def test_s4_a_path_through_a_link_is_refused(self):
        os.symlink("gauges", os.path.join(self.repo, "gauges_link"))
        self.scope("gauges_link/alarms.py", "gauges/report.py")
        self.expect(1, "goes through a symbolic link")

    def test_s4_a_link_inside_a_folder_is_not_followed(self):
        self.put("pkg/real.py", "def one():\n    return 1\n")
        os.symlink(os.path.join(self.repo, "gauges", "alarms.py"), os.path.join(self.repo, "pkg", "link.py"))
        self.scope("pkg", "gauges/report.py")
        self.expect(0, "files 2 · defs 2")

    def test_s5_a_typed_result_is_not_a_slice_entry(self):
        self.put(f"{RUN}/scope.md", "## Slice\n\nfiles: 3\nsmall: no\n")
        out = self.expect(1, "line 3: not a slice entry")
        self.assertIn("line 4: not a slice entry", out)

    def test_s5_an_entry_without_backticks_is_not_an_entry(self):
        self.put(f"{RUN}/scope.md", "## Slice\n\n- gauges/alarms.py\n- `gauges/report.py`\n")
        self.expect(1, "line 3: not a slice entry")

    def test_s5_the_heading_twice(self):
        self.put(f"{RUN}/scope.md", slice_text("gauges/alarms.py", "gauges/report.py") + "\n## Slice\n\n- `gauges/store.py`\n")
        self.expect(1, "`## Slice` a second time")

    def test_s6_a_folder_of_tests_holds_no_counted_file(self):
        self.scope("tests", "gauges/alarms.py", "gauges/report.py")
        self.expect(1, "`tests` holds no counted file")

    def test_s6_a_test_file_is_not_counted(self):
        self.scope("tests/test_alarms.py", "gauges/alarms.py", "gauges/report.py")
        self.expect(1, "is a test file")

    def test_s6_a_file_that_does_not_parse(self):
        self.put("gauges/broken.py", "def (:\n")
        self.scope("gauges/broken.py", "gauges/alarms.py", "gauges/report.py")
        self.expect(1, "`gauges/broken.py` cannot be parsed")

    def test_s6_skipped_folders_and_inner_defs_are_not_counted(self):
        self.put("pkg/node_modules/dep.py", "def dep():\n    pass\n")
        self.put("pkg/outer.py", "def outer():\n    def inner():\n        pass\n    return inner\n")
        self.scope("pkg", "gauges/report.py")
        self.expect(0, "files 2 · defs 2")

    def test_s7_codewire_folder_without_the_extractor(self):
        empty = os.path.join(self.tmp, "empty-tools")
        os.makedirs(empty)
        self.scope("gauges/alarms.py", "gauges/report.py")
        self.expect(2, "codewire_extract.py", codewire=empty)


class RunLinks(ScopeCase):
    def test_t1_a_link_at_a_name_the_scripts_use_is_exit_2(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        self.put("elsewhere.md", "TOKEN=abc123\n")
        self.expect(0)  # the twin: no link
        for name in ("graph.md", "graph-after.md", "report.md", "extract"):
            with self.subTest(name=name):
                link = os.path.join(self.repo, RUN, name)
                os.symlink(os.path.join(self.repo, "elsewhere.md"), link)
                out = self.expect(2, f"{name} is a link")
                self.assertNotIn("abc123", out)
                os.remove(link)

    def test_t1_a_linked_scope_md_is_exit_2(self):
        self.put("elsewhere.md", slice_text("gauges/alarms.py", "gauges/report.py"))
        os.symlink(os.path.join(self.repo, "elsewhere.md"), os.path.join(self.repo, RUN, "scope.md"))
        self.expect(2, "scope.md is a link")

    def test_t1_a_link_inside_extract_is_exit_2(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        os.makedirs(os.path.join(self.repo, RUN, "extract"))
        os.symlink(os.path.join(self.repo, "x.json"), os.path.join(self.repo, RUN, "extract", "extract.json"))
        self.expect(2, "extract/extract.json is a link")


class Usage(ScopeCase):
    def test_bad_run_arguments_exit_2(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        os.symlink(RUN.split("/")[0], os.path.join(self.repo, "run_link"))
        self.put("afile", "x\n")
        for run in (os.path.join(self.repo, RUN), "../x", ".code-wire//alarms", ".code-wire/alarms/", "a\\b", "afile", "run_link/alarms",
                    ".code-wire/nothing", "."):
            with self.subTest(run=run):
                self.expect(2, run=run)

    def test_missing_and_extra_arguments_exit_2(self):
        self.expect(2, extra=("--base", "HEAD"))
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--run", RUN], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)

    def test_a_folder_that_is_not_a_work_tree_exits_2(self):
        bare = os.path.join(self.tmp, "plain")
        os.makedirs(os.path.join(bare, RUN))
        self.expect(2, cwd=bare, codewire=os.path.join(self.repo, TOOLS))

    def test_a_subfolder_of_the_work_tree_exits_2(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        self.expect(2, cwd=os.path.join(self.repo, ".code-wire"), run="alarms", codewire=os.path.join(self.repo, TOOLS))

    def test_a_run_leaves_the_tree_as_it_found_it(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        before = E.git(self.repo, "status", "--porcelain", "--untracked-files=all")
        self.expect(0)
        self.assertEqual(E.git(self.repo, "status", "--porcelain", "--untracked-files=all"), before)


def run_in_code_page(argv, cwd):
    """Run without -I (it would drop the variable) under a code page that cannot hold the arrow; bytes, not text."""
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    return subprocess.run(argv, cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL, env=env, timeout=120)


class OutputEncoding(ScopeCase):
    def test_summary_dot_is_utf8_under_a_code_page(self):
        self.put(f"{RUN}/scope.md", slice_text("gauges/alarms.py"))
        p = run_in_code_page([sys.executable, "-B", SCRIPT, "--codewire", TOOLS, "--run", RUN], self.repo)
        self.assertIn(p.returncode, (0, 1), p.stdout + p.stderr)
        self.assertNotIn(b"Traceback", p.stderr)
        self.assertIn("\u00b7".encode("utf-8"), p.stdout)
        self.assertNotIn(b"\xb7 ", p.stdout.replace("\u00b7".encode("utf-8"), b""))


if __name__ == "__main__":
    unittest.main()
