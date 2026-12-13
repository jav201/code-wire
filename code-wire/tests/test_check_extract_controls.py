"""Controls added by the independent tester for extract_stage.py: one kills a mutant the builders' tests let live (the shape of
`top_level_sites`), the others pin behaviours found by probing and since ruled. The toy is the gauges repository of eval_states.base with both graphs committed."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import eval_states as E  # noqa: E402
import eval_texts as T  # noqa: E402

SCRIPT = os.path.join(HERE, "..", "scripts", "extract_stage.py")
CHECKOUT = os.path.abspath(os.path.join(HERE, "..", ".."))
RUN = ".code-wire/alarms"
TOOLS = "vendor/codewire/tools"
TEMPLATE = {}
LAST = "print('marks=0 graph_nodes=1 calls=0 findings=0 parse_failures=0')"


def setUpModule():
    TEMPLATE["tmp"] = tempfile.TemporaryDirectory()
    root = os.path.join(TEMPLATE["tmp"].name, "toy")
    os.makedirs(root)
    E.base(root, CHECKOUT)
    for name in ("graph.md", "graph-after.md"):
        E.write(root, f"{RUN}/{name}", E.graph(T.EX_FROM_CODE))
    E.commit(root, "graphs")
    TEMPLATE["root"] = root


def tearDownModule():
    TEMPLATE["tmp"].cleanup()


class Toy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "toy")
        shutil.copytree(TEMPLATE["root"], self.root, symlinks=True)
        self.scratch = os.path.join(self.tmp.name, "scratch")
        os.makedirs(self.scratch)

    def stage(self, codewire=TOOLS):
        env = dict(os.environ, TMPDIR=self.scratch)
        p = subprocess.run([sys.executable, "-I", "-B", SCRIPT, "--stage", "C", "--codewire", codewire, "--run", RUN], cwd=self.root,
                           capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL, env=env)
        return p.returncode, p.stdout, p.stderr

    def stand_in(self, body):
        folder = os.path.join(self.tmp.name, "tools")
        os.makedirs(folder)
        for name, text in (("codewire_marks.py", "raise SystemExit(0)"), ("codewire_extract.py", body)):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                f.write(text + "\n")
        return folder

    def writer(self, json_text):
        """An extractor that writes `json_text` as extract.json and prints a last line that agrees with a 1-node graph."""
        return ("import sys, os\nout = sys.argv[sys.argv.index('--out') + 1]\nos.makedirs(out)\n"
                f"open(os.path.join(out, 'extract.json'), 'w').write({json_text!r})\n{LAST}")


class Shape(Toy):
    def valid(self, **over):
        data = dict(marks=[], graph_nodes=[{"name": "a"}], calls=[], findings=[], parse_failures=[], top_level_sites={})
        data.update(over)
        return json.dumps(data)

    def test_the_twin_of_the_shape_probes_passes(self):
        code, out, err = self.stage(self.stand_in(self.writer(self.valid())))
        self.assertEqual(code, 0, out + err)

    def test_top_level_sites_that_is_a_list_is_a_shape_gap(self):
        code, out, _ = self.stage(self.stand_in(self.writer(self.valid(top_level_sites=[]))))
        self.assertEqual(code, 1, out)
        self.assertIn("a shape this check does not know", out)
        self.assertEqual(os.listdir(self.scratch), [])

    def test_a_missing_list_is_a_shape_gap(self):
        data = json.loads(self.valid())
        del data["calls"]
        code, out, _ = self.stage(self.stand_in(self.writer(json.dumps(data))))
        self.assertEqual(code, 1, out)

    def test_T_an_extract_json_nested_too_deep_is_a_gap_not_a_traceback(self):
        # defect: json.load raises RecursionError, which is not the ValueError the reader catches: a traceback
        code, out, err = self.stage(self.stand_in(self.writer("[" * 5000)))
        self.assertNotIn("Traceback", err)
        self.assertEqual(code, 1, out)


class Containment(Toy):
    def test_T_a_symlinked_extract_folder_does_not_reach_outside_the_run_folder(self):
        # defect: `--run` is checked for links, `{run}/extract` is not; the stale-file removal
        # and the extractor's output then act on the link's target
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        for name in ("extract.json", "diff-report.md"):
            with open(os.path.join(outside, name), "w", encoding="utf-8") as f:
                f.write("precious")
        os.symlink(outside, os.path.join(self.root, RUN, "extract"))
        self.stage()
        kept = {name: open(os.path.join(outside, name), encoding="utf-8").read() for name in os.listdir(outside)}
        self.assertEqual(kept, {"extract.json": "precious", "diff-report.md": "precious"})

    def test_a_symlinked_extract_json_file_is_exit_2_and_untouched(self):
        # ruled: a link at any name the script uses is refused before anything is removed or written
        target = os.path.join(self.tmp.name, "target.json")
        with open(target, "w", encoding="utf-8") as f:
            f.write("precious")
        os.makedirs(os.path.join(self.root, RUN, "extract"))
        os.symlink(target, os.path.join(self.root, RUN, "extract", "extract.json"))
        self.assertEqual(self.stage()[0], 2)
        with open(target, encoding="utf-8") as f:
            self.assertEqual(f.read(), "precious")

    def test_no_clone_worktree_or_temp_folder_is_left_after_any_outcome(self):
        outcomes = [self.stage(), self.stage(self.stand_in("import sys\nprint('ok')"))]
        self.assertEqual([c for c, _, _ in outcomes], [0, 1])
        self.assertEqual(os.listdir(self.scratch), [])
        self.assertEqual(len(E.git(self.root, "worktree", "list").splitlines()), 1)
        lines = E.git(self.root, "status", "--porcelain", "--untracked-files=all").splitlines()
        self.assertEqual([ln for ln in lines if not ln[3:].startswith(RUN + "/")], [])  # nothing outside the run folder


if __name__ == "__main__":
    unittest.main()
