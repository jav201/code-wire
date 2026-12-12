"""R7 and the skill text's wiring: what may gate a code-wire stage, and what holds the stages together.

Why these tests exist:
- R7 (F1): in one batch the agents ran the graph lint and other cheap checks, all green, and never made the
  recording. Only the core (R3 to R6) gates a stage, so no check of checks.json may run the lint, a coverage
  tool or the example checker C16 (a tool to prove examples, not a stage). A known-bad copy that names one of
  them must make the same assertion fail, or the guard guards nothing.
- Every stage declares `inputs`: the runner seals a record over the files a stage judges; a stage without
  them would chain on a record that binds nothing.
- The runner modules are copies of the backbone runner: their bytes must equal the pins in checks.json, so a
  hand edit of a copy (a weaker runner) is caught.
- SKILL.md is what the agent reads: a stage it does not name is never run, a stage it names that checks.json
  lacks makes the runner refuse the line.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNNER_COPIES = ["scripts/run_checks.py", "scripts/stage_record.py", "scripts/stage_spec.py"]
FORBIDDEN_TOOLS = {"codewire_lint.py", "codewire_examples.py", "coverage", "coverage.py",
                   "pytest-cov", "pytest_cov"}


def load_spec(skill: str) -> dict:
    with open(os.path.join(skill, "checks.json"), encoding="utf-8") as f:
        return json.load(f)


def forbidden_args(spec: dict) -> list:
    """(check id, argument) for each argv entry that names the lint, a coverage tool or C16."""
    out = []
    for st in spec["stages"].values():
        for check in st["checks"]:
            for arg in check["argv"]:
                base = arg.replace("\\", "/").rsplit("/", 1)[-1]
                if base in FORBIDDEN_TOOLS or base.startswith("--cov"):
                    out.append((check["id"], arg))
    return out


def stages_without_inputs(spec: dict) -> list:
    return [sid for sid, st in spec["stages"].items()
            if not (isinstance(st.get("inputs"), list) and st["inputs"])]


def file_sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()


def pin_mismatches(skill: str) -> list:
    """Each runner copy whose sha256 (CRLF as LF) differs from its pin in checks.json."""
    pins = load_spec(skill)["runner"]["sha256"]
    return [rel for rel, digest in sorted(pins.items())
            if file_sha256(os.path.join(skill, *rel.split("/"))) != digest]


def stages_named(text: str) -> dict:
    """Stage ids SKILL.md names: from its stage lines (`--stage X`) and its stage headings (`**X — Title.**`)."""
    lines = set(re.findall(r"--stage (\S+)", text))
    heads = dict(re.findall(r"(?m)^\*\*(\S+) — ([^.*]+?)[.,*]", text))
    return {"lines": lines, "heads": heads}


class GateTest(unittest.TestCase):
    def setUp(self):
        self.spec = load_spec(SKILL)
        self.tmp = tempfile.mkdtemp(prefix="cw-gates-")
        self.addCleanup(shutil.rmtree, self.tmp)

    def bad_copy(self, mutate) -> str:
        """A copy of the skill's checks.json and runner copies in a temp folder, with `mutate(spec)` applied."""
        os.makedirs(os.path.join(self.tmp, "scripts"))
        for rel in RUNNER_COPIES:
            shutil.copyfile(os.path.join(SKILL, *rel.split("/")), os.path.join(self.tmp, *rel.split("/")))
        spec = json.loads(json.dumps(self.spec))
        mutate(spec)
        with open(os.path.join(self.tmp, "checks.json"), "w", encoding="utf-8") as f:
            json.dump(spec, f)
        return self.tmp

    def assert_no_forbidden(self, skill: str):
        self.assertEqual(forbidden_args(load_spec(skill)), [], "R7: only R3 to R6 gate a stage")

    def test_no_check_runs_lint_coverage_or_c16(self):
        """R7: checks.json names no codewire_lint.py, no coverage tool and no codewire_examples.py."""
        self.assert_no_forbidden(SKILL)

    def test_a_copy_naming_the_lint_fails_the_same_assertion(self):
        """R7 control: a checks.json that adds the lint as a P check must fail assert_no_forbidden."""
        lint = {"id": "P-lint", "proves": "the graph lint is green",
                "argv": ["{python}", "-I", "{codewire}/codewire_lint.py", "{run}/graph.md"]}
        bad = self.bad_copy(lambda s: s["stages"]["P"]["checks"].append(lint))
        with self.assertRaises(AssertionError):
            self.assert_no_forbidden(bad)

    def test_coverage_and_c16_are_caught_too(self):
        """R7 control: a coverage run and C16 as a check are both found, each by the argument that names it."""
        cases = {"coverage": ["{python}", "-m", "coverage", "run", "-m", "unittest"],
                 "pytest-cov": ["{python}", "-m", "pytest", "--cov=gauges", "{tests}"],
                 "c16": ["{python}", "-I", "{codewire}/codewire_examples.py", "--log", "{run}/events.log"]}
        for name, argv in cases.items():
            with self.subTest(case=name):
                spec = json.loads(json.dumps(self.spec))
                spec["stages"]["C"]["checks"].append({"id": "C-" + name, "proves": "x", "argv": argv})
                self.assertEqual([i for i, _ in forbidden_args(spec)], ["C-" + name])

    def test_every_stage_declares_inputs(self):
        """The runner seals each record over the stage's inputs; a stage without them binds nothing."""
        self.assertEqual(sorted(self.spec["stages"]), ["A", "C", "P", "S"])
        self.assertEqual(stages_without_inputs(self.spec), [])

    def test_a_stage_without_inputs_is_caught(self):
        """Control: removing C's inputs, or leaving them empty, is found."""
        spec = json.loads(json.dumps(self.spec))
        del spec["stages"]["C"]["inputs"]
        spec["stages"]["A"]["inputs"] = []
        self.assertEqual(stages_without_inputs(spec), ["C", "A"])

    def test_graph_after_is_a_c_input_and_extract_is_never_one(self):
        """D2: C judges graph-after.md (graph.md is frozen after P); extract/ is written by the stage, never an input."""
        self.assertIn("{run}/graph-after.md", self.spec["stages"]["C"]["inputs"])
        for sid, st in self.spec["stages"].items():
            with self.subTest(stage=sid):
                self.assertFalse([i for i in st["inputs"] if "extract" in i])

    def test_runner_pins_equal_the_copies(self):
        """The three runner copies equal their sha256 pins (CRLF as LF)."""
        pins = self.spec["runner"]["sha256"]
        self.assertEqual(sorted(pins), RUNNER_COPIES)
        for digest in pins.values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
        self.assertEqual(pin_mismatches(SKILL), [])

    def test_a_drifted_copy_is_caught(self):
        """Control: one byte changed in one copy, in a temp folder, is a mismatch of that file only."""
        bad = self.bad_copy(lambda s: None)
        self.assertEqual(pin_mismatches(bad), [])
        path = os.path.join(bad, "scripts", "stage_record.py")
        with open(path, "rb") as f:
            data = bytearray(f.read())
        data[0] = data[0] ^ 0x01
        with open(path, "wb") as f:
            f.write(bytes(data))
        self.assertEqual(pin_mismatches(bad), ["scripts/stage_record.py"])

    def test_crlf_copy_is_not_a_drift(self):
        """A checkout with CRLF line ends holds the same runner: the pin folds CRLF to LF."""
        bad = self.bad_copy(lambda s: None)
        path = os.path.join(bad, "scripts", "run_checks.py")
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))   # from either checkout form
        self.assertEqual(pin_mismatches(bad), [])

    def test_skill_md_names_exactly_the_stages(self):
        """SKILL.md has a stage line and a stage heading for each stage of checks.json, with its title, and no other."""
        with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as f:
            named = stages_named(f.read())
        stages = self.spec["stages"]
        self.assertEqual(named["lines"], set(stages))
        self.assertEqual(named["heads"], {sid: st["title"] for sid, st in stages.items()})

    def test_a_stage_named_only_in_skill_md_is_caught(self):
        """Control: a stage line for a stage checks.json lacks, and a missing heading, both differ."""
        text = "--stage S\n--stage P\n--stage C\n--stage A\n--stage Z\n**S — Scope.** x\n**P — Prototype.** x\n"
        named = stages_named(text)
        self.assertNotEqual(named["lines"], set(self.spec["stages"]))
        self.assertNotEqual(set(named["heads"]), set(self.spec["stages"]))

    def test_runner_lists_the_four_stages(self):
        """checks.json loads in the runner: S 1 check, P 2, C 4, A 4."""
        proc = subprocess.run([sys.executable, "-I", "-B", os.path.join(SKILL, "scripts", "run_checks.py"),
                               "--skill", SKILL, "--list"], capture_output=True, text=True, encoding="utf-8",
                              stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        got = re.findall(r"(?m)^(\S+)\t(\S+)\t(\d+) check\(s\)$", proc.stdout)
        self.assertEqual(got, [("S", "Scope", "1"), ("P", "Prototype", "2"),
                               ("C", "Change", "4"), ("A", "Audit", "4")])


CHECKOUT = os.path.dirname(SKILL)
READ_WHEN = ["docs/Metodologia.md", "docs/Notation-Grammar.md", "docs/Review-Method.md", "tools/review_briefs.md"]


def read_when_paths(text: str) -> list:
    """The first cell of each row of the "## Read when" table: one backticked checkout path, or ValueError."""
    lines = text.splitlines()
    if "## Read when" not in lines:
        raise ValueError("no '## Read when' section")
    at = lines.index("## Read when") + 1
    end = next((i for i in range(at, len(lines)) if lines[i].startswith("#")), len(lines))
    table = [ln for ln in lines[at:end] if ln.startswith("|")]
    if len(table) < 3 or not re.fullmatch(r"\|(-+\|)+", table[1]):
        raise ValueError("the '## Read when' section holds no table with rows")
    paths = []
    for row in table[2:]:
        m = re.match(r"\| `([^`\s]+)` \|", row)
        if not m or m.group(1).startswith("/") or ".." in m.group(1).split("/"):
            raise ValueError(f"first cell is not one backticked checkout path: {row}")
        paths.append(m.group(1))
    return paths


def missing_paths(root: str, paths: list) -> list:
    return [p for p in paths if not os.path.isfile(os.path.join(root, *p.split("/")))]


class ReadWhenPathsTest(unittest.TestCase):
    """PR-2: the "Read when" rows name files of the checkout as backticked paths, not links. A link resolves only
    in the checkout and fails the skill lint's L5 wherever the skill is installed; L5 does not read these paths,
    so this test is their place check: each named path must exist in this repository."""

    def test_the_real_table_names_existing_checkout_files(self):
        with open(os.path.join(SKILL, "SKILL.md"), encoding="utf-8") as f:
            paths = read_when_paths(f.read())
        self.assertEqual(paths, READ_WHEN)
        self.assertEqual(missing_paths(CHECKOUT, paths), [])

    def test_a_row_naming_a_missing_file_fails(self):
        """Control: a row naming docs/Missing.md is found, and only it."""
        text = ("## Read when\n\n| File | Read when |\n|---|---|\n"
                "| `docs/Metodologia.md` | the method |\n| `docs/Missing.md` | widgets |\n")
        self.assertEqual(missing_paths(CHECKOUT, read_when_paths(text)), ["docs/Missing.md"])

    def test_a_row_after_a_blank_line_is_read(self):
        """Control: rows after a blank line are read up to the next heading; a row past it is not."""
        text = ("## Read when\n\n| File | Read when |\n|---|---|\n| `docs/Metodologia.md` | the method |\n\n"
                "| `docs/Missing.md` | widgets |\n| `docs/Other.md` | gauges |\n\n## Next\n\n| `docs/Late.md` | x |\n")
        self.assertEqual(read_when_paths(text), ["docs/Metodologia.md", "docs/Missing.md", "docs/Other.md"])
        self.assertEqual(missing_paths(CHECKOUT, read_when_paths(text)), ["docs/Missing.md", "docs/Other.md"])

    def test_a_row_after_a_blank_line_leaving_the_checkout_is_refused(self):
        text = ("## Read when\n\n| File | Read when |\n|---|---|\n| `docs/Metodologia.md` | the method |\n\n"
                "| `docs/Missing.md` | widgets |\n| `../../outside.md` | x |\n")
        with self.assertRaises(ValueError):
            read_when_paths(text)

    def test_a_row_outside_the_closed_form_is_refused(self):
        """Control: a link row, a path leaving the checkout, an empty table or no section is refused, never passed."""
        head = "## Read when\n\n| File | Read when |\n|---|---|\n"
        cases = {"link": head + "| [Metodologia](../docs/Metodologia.md) | the method |\n",
                 "parent": head + "| `../docs/Metodologia.md` | the method |\n",
                 "empty": head,
                 "no section": "## Other\n\n| `docs/Metodologia.md` | x |\n"}
        for name, text in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(ValueError):
                    read_when_paths(text)


if __name__ == "__main__":
    unittest.main()
