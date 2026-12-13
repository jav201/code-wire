"""test_check_extract.py: extract_stage.py, tables X1-X7 of the contract (the gauges toy; invented vocabulary).

Test names carry the table row: test_x1_..., test_x2_... The toy is built once per module and copied for each test; a stand-in
tool folder replaces the real extractor where a test needs a tool that misbehaves."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import eval_states as S  # noqa: E402
import eval_texts as T  # noqa: E402

SCRIPT = os.path.join(HERE, "..", "scripts", "extract_stage.py")
CHECKOUT = os.path.abspath(os.path.join(HERE, "..", ".."))
RUN = ".code-wire/alarms"
TOOLS = "vendor/codewire/tools"
TEMPLATE = {}


def setUpModule():
    TEMPLATE["tmp"] = tempfile.TemporaryDirectory()
    root = os.path.join(TEMPLATE["tmp"].name, "toy")
    os.makedirs(root)
    S.base(root, CHECKOUT)
    graph = S.graph(T.EX_FROM_CODE)
    S.write(root, RUN + "/graph.md", graph)
    S.write(root, RUN + "/graph-after.md", graph)
    S.commit(root, "graphs")
    TEMPLATE["root"] = root


def tearDownModule():
    TEMPLATE["tmp"].cleanup()


def stand_in(folder, extract_body, marks_body="raise SystemExit(0)"):
    os.makedirs(folder)
    for name, body in (("codewire_marks.py", marks_body), ("codewire_extract.py", extract_body)):
        with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
            f.write(body + "\n")


def extractor_that(lines):
    return "import sys\n" + lines


class Toy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "toy")
        shutil.copytree(TEMPLATE["root"], self.root)
        self.scratch = os.path.join(self.tmp.name, "scratch")
        os.makedirs(self.scratch)

    def run_stage(self, stage="C", codewire=TOOLS, run=RUN, extra=()):
        env = dict(os.environ, TMPDIR=self.scratch)
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--stage", stage, "--codewire", codewire, "--run", run, *extra],
                           cwd=self.root, capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, env=env)
        return p.returncode, p.stdout, p.stderr

    def commit(self, message="change"):
        S.commit(self.root, message)

    def out_file(self, name):
        return os.path.join(self.root, RUN, "extract", name)

    def assertGap(self, expect_code, *needles, **kw):
        code, out, err = self.run_stage(**kw)
        self.assertEqual(code, expect_code, out + err)
        self.assertNotIn("Traceback", err)
        for needle in needles:
            self.assertIn(needle, out)
        return out

    def assertNoTemp(self):
        self.assertEqual(os.listdir(self.scratch), [])


class PassTest(Toy):
    def test_x1_change_committed_graphs_current(self):
        code, out, err = self.run_stage()
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.splitlines()[-1], "extract_stage: drift 0 · 0 gap(s) · PASS")
        self.assertIn('COUNTS {"drift": 0}', out)
        self.assertTrue(os.path.isfile(self.out_file("extract.json")) and os.path.isfile(self.out_file("diff-report.md")))
        self.assertNoTemp()

    def test_x1_git_status_lists_nothing_outside_the_run_folder(self):
        self.run_stage()
        status = subprocess.run(["git", "status", "-s"], cwd=self.root, capture_output=True, text=True, encoding="utf-8").stdout
        self.assertEqual([l[3:] for l in status.splitlines()], [RUN + "/extract/"])

    def test_x1_at_stage_a_graph_after_is_not_needed(self):
        os.remove(os.path.join(self.root, RUN, "graph-after.md"))
        self.commit()
        self.assertEqual(self.run_stage(stage="A")[0], 0)

    def test_x2_a_parameter_type_differs_from_the_graph(self):
        path = os.path.join(self.root, RUN, "graph-after.md")
        with open(path, encoding="utf-8") as f:
            text = f.read().replace("in: float reading; float limit", "in: int reading; float limit")
        S.write(self.root, RUN + "/graph-after.md", text)
        self.commit()
        out = self.assertGap(0)
        self.assertEqual(out.splitlines()[-1], "extract_stage: drift 1 · 0 gap(s) · PASS")

    def test_a_second_run_leaves_the_same_result(self):
        self.run_stage()
        self.assertEqual(self.run_stage()[0], 0)


class UncommittedTest(Toy):
    def test_x3_uncommitted_edit_outside_the_run_folder(self):
        S.write(self.root, "gauges/report.py", T.REPORT + "\n# edited\n")
        self.assertGap(1, "GAP  uncommitted change outside the run folder: gauges/report.py")
        self.assertFalse(os.path.exists(self.out_file("extract.json")))
        self.assertNoTemp()

    def test_x3_untracked_and_staged_files_count_too(self):
        S.write(self.root, "gauges/export.py", "def export_alarms():\n    pass\n")
        self.assertGap(1, "outside the run folder: gauges/export.py")
        subprocess.run(["git", "add", "gauges/export.py"], cwd=self.root, check=True)
        self.assertGap(1, "outside the run folder: gauges/export.py")

    def test_x3_a_rename_out_of_the_run_folder_counts(self):
        subprocess.run(["git", "mv", RUN + "/graph.md", "graph-moved.md"], cwd=self.root, check=True)
        self.assertGap(1, "outside the run folder: graph-moved.md")

    def test_a_change_inside_the_run_folder_is_allowed(self):
        S.write(self.root, RUN + "/report.md", "## Callers\n\nnone.\n")
        self.assertEqual(self.run_stage()[0], 0)


class ToolsTest(Toy):
    def test_x4_marks_tool_missing_is_usage(self):
        stand_in(os.path.join(self.tmp.name, "tools"), "raise SystemExit(0)")
        os.remove(os.path.join(self.tmp.name, "tools", "codewire_marks.py"))
        code, out, err = self.run_stage(codewire=os.path.join(self.tmp.name, "tools"))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("codewire_marks.py", err)
        self.assertFalse(os.path.exists(self.out_file("extract.json")))

    def test_x4_extract_tool_missing_is_usage(self):
        self.assertEqual(self.run_stage(codewire="gauges")[0], 2)

    def test_x5_extractor_prints_ok(self):
        stand_in(os.path.join(self.tmp.name, "tools"), extractor_that('print("ok")'))
        self.assertGap(1, "the extractor printed a line this check cannot read", codewire=os.path.join(self.tmp.name, "tools"))
        self.assertNoTemp()

    def test_x5_extractor_exits_3(self):
        stand_in(os.path.join(self.tmp.name, "tools"), extractor_that("print('boom')\nsys.exit(3)"))
        self.assertGap(1, "the extractor exited 3", codewire=os.path.join(self.tmp.name, "tools"))

    def test_x5_extractor_writes_no_file(self):
        line = "marks=1 graph_nodes=1 calls=0 findings=0 parse_failures=0"
        stand_in(os.path.join(self.tmp.name, "tools"), extractor_that(f"print('{line}')"))
        self.assertGap(1, "wrote no readable extract.json", codewire=os.path.join(self.tmp.name, "tools"))

    def test_x5_last_line_and_file_disagree(self):
        body = ("import json, sys\nout = sys.argv[sys.argv.index('--out') + 1]\nimport os\nos.makedirs(out)\n"
                "d = dict(marks=[], graph_nodes=[{'name': 'a'}], calls=[], findings=[], parse_failures=[], top_level_sites={})\n"
                "json.dump(d, open(os.path.join(out, 'extract.json'), 'w'))\n"
                "print('marks=1 graph_nodes=1 calls=0 findings=0 parse_failures=0')")
        stand_in(os.path.join(self.tmp.name, "tools"), body)
        self.assertGap(1, "disagree", codewire=os.path.join(self.tmp.name, "tools"))

    def test_x5_marks_failing_is_a_gap_with_its_output(self):
        stand_in(os.path.join(self.tmp.name, "tools"), "raise SystemExit(0)", "print('marks broke')\nraise SystemExit(4)")
        self.assertGap(1, "codewire_marks.py failed: marks broke", codewire=os.path.join(self.tmp.name, "tools"))

    def test_drift_is_counted_from_findings_and_info_is_not_drift(self):
        body = ("import json, sys, os\nout = sys.argv[sys.argv.index('--out') + 1]\nos.makedirs(out)\n"
                "f = [dict(kind='default_mismatch', where='a:1', msg=''), dict(kind='info_type_loose', where='a:1', msg='')]\n"
                "d = dict(marks=[1], graph_nodes=[{'name': 'a'}], calls=[], findings=f, parse_failures=[], top_level_sites={})\n"
                "json.dump(d, open(os.path.join(out, 'extract.json'), 'w'))\n"
                "print('marks=1 graph_nodes=1 calls=0 findings=2 parse_failures=0')\nsys.exit(1)")
        stand_in(os.path.join(self.tmp.name, "tools"), body)
        out = self.assertGap(0, "drift 1", codewire=os.path.join(self.tmp.name, "tools"))
        self.assertIn("PASS", out.splitlines()[-1])


class CloneTest(Toy):
    def test_x6_a_file_that_does_not_parse_in_the_clone(self):
        S.write(self.root, "gauges/broken.py", "def broken(:\n")
        self.commit()
        self.assertGap(1, "did not parse in the clone")

    def test_x6_graphs_with_zero_nodes(self):
        S.write(self.root, RUN + "/graph.md", T.GRAPH_HEAD)
        S.write(self.root, RUN + "/graph-after.md", T.GRAPH_HEAD)
        self.commit()
        self.assertGap(1, "the graphs hold 0 nodes: nothing to inspect")

    def test_a_graph_file_missing_is_nothing_to_inspect(self):
        os.remove(os.path.join(self.root, RUN, "graph-after.md"))
        self.commit()
        self.assertGap(1, "graph-after.md is missing (nothing to inspect)")

    def test_x7_stale_extract_is_removed_first_and_a_failing_extractor_leaves_none(self):
        os.makedirs(os.path.dirname(self.out_file("extract.json")))
        for name in ("extract.json", "diff-report.md"):
            with open(self.out_file(name), "w", encoding="utf-8") as f:
                f.write('{"hand": "written"}')
        stand_in(os.path.join(self.tmp.name, "tools"), extractor_that("sys.exit(3)"))
        self.assertGap(1, "the extractor exited 3", codewire=os.path.join(self.tmp.name, "tools"))
        self.assertFalse(os.path.exists(self.out_file("extract.json")) or os.path.exists(self.out_file("diff-report.md")))

    def test_the_stale_file_is_removed_even_when_the_tree_is_dirty(self):
        os.makedirs(os.path.dirname(self.out_file("extract.json")))
        with open(self.out_file("extract.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        S.write(self.root, "gauges/report.py", "x = 1\n")
        self.assertGap(1, "uncommitted change")
        self.assertFalse(os.path.exists(self.out_file("extract.json")))


class UsageTest(Toy):
    def test_exit_2_on_bad_run_and_nothing_written(self):
        link = os.path.join(self.root, "linked")
        os.symlink(os.path.join(self.root, ".code-wire"), link)
        for run in ("/abs/run", ".code-wire/../.code-wire/alarms", ".code-wire\\alarms", ".code-wire//alarms", ".code-wire/nope",
                    "linked/alarms", "./.code-wire/alarms"):
            code, out, err = self.run_stage(run=run)
            self.assertEqual((code, out), (2, ""), run)
        self.assertFalse(os.path.exists(self.out_file("extract.json")))

    def test_t1_a_link_at_a_name_the_script_uses_is_exit_2_before_anything_is_touched(self):
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        with open(os.path.join(outside, "keep.txt"), "w", encoding="utf-8") as f:
            f.write("x")
        for name in ("graph.md", "graph-after.md", "extract"):
            path = os.path.join(self.root, RUN, name)
            saved = os.path.join(self.tmp.name, "saved-" + name)
            if name != "extract":
                os.rename(path, saved)
            os.symlink(outside if name == "extract" else saved, path)
            code, out, err = self.run_stage()
            self.assertEqual((code, out), (2, ""), name)
            self.assertIn(f"{name} is a link", err)
            os.remove(path)
            if name != "extract":
                os.rename(saved, path)
        self.assertEqual(os.listdir(outside), ["keep.txt"])
        self.assertEqual(self.run_stage()[0], 0)

    def test_t6a_extract_json_nested_too_deep_is_a_gap(self):
        body = ("import sys, os\nout = sys.argv[sys.argv.index('--out') + 1]\nos.makedirs(out)\n"
                "open(os.path.join(out, 'extract.json'), 'w').write('[' * 5000)\n"
                "print('marks=0 graph_nodes=0 calls=0 findings=0 parse_failures=0')")
        stand_in(os.path.join(self.tmp.name, "tools"), body)
        self.assertGap(1, "wrote no readable extract.json", codewire=os.path.join(self.tmp.name, "tools"))

    def test_exit_2_on_bad_arguments(self):
        self.assertEqual(self.run_stage(stage="P")[0], 2)
        self.assertEqual(self.run_stage(extra=("--base", "x"))[0], 2)

    def test_exit_2_when_the_cwd_is_not_a_work_tree(self):
        plain = os.path.join(self.tmp.name, "plain")
        shutil.copytree(os.path.join(self.root, ".code-wire"), os.path.join(plain, ".code-wire"))
        shutil.copytree(os.path.join(self.root, "vendor"), os.path.join(plain, "vendor"))
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--stage", "C", "--codewire", TOOLS, "--run", RUN], cwd=plain,
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(plain, RUN, "extract")))

    def test_a_run_folder_below_a_subfolder_cwd_is_judged_from_the_cwd(self):
        sub = os.path.join(self.root, "sub")
        os.makedirs(sub)
        shutil.copytree(os.path.join(self.root, ".code-wire"), os.path.join(sub, ".code-wire"))
        self.commit()
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--stage", "C", "--codewire", os.path.join("..", TOOLS), "--run", RUN],
                           cwd=sub, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
