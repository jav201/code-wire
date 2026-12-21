"""test_check_cw4_red_green_and_docs.py: blind tests for code-wire v3.4.0 increment cw4 (R-CW340-034..R-CW340-041).

Covers:
- R-CW340-034: unittest multi-failure subTest runs, unbuffered child output, single Ran-line guard, strict ASCII summaries.
- R-CW340-035: safe parametrized pytest node identifiers and exact class/method/parameter failure-header matching.
- R-CW340-036: rejection of malformed/hostile test cells (without spawning) and invalid/conflicting CLI arguments (exit 2).
- R-CW340-037: explicit read-only audit mode (--audit-only / --audit-mode audit-only), git diff guard, head-only export, audit-red count.
- R-CW340-038: default stage C and stage A backwards compatibility (ancestor base, red-green count, UTF-8 stdout reconfigure).
- R-CW340-039: checks.json schema/defaults/pins/gates and end-to-end run_checks.py stage S then A in default and audit-only modes.
- R-CW340-040: SKILL.md <= 7728 B (LF) alignment (ASCII arrows, per-table rulings, parametrized pytest, conductor audit_mode) and normative preservation.
- R-CW340-041: SPEC.md alignment (canon 3.4.0, Output contract, Stages, Rule map with zero raw pipes, L-8/L-13/L-14, declared limits, 0.4.0 changelog).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.abspath(os.path.join(HERE, ".."))
SCRIPTS = os.path.abspath(os.path.join(SKILL_ROOT, "scripts"))
CHECKOUT = os.path.abspath(os.path.join(SKILL_ROOT, ".."))
RUN_CHECKS = os.path.join(SCRIPTS, "run_checks.py")

for _path in (SCRIPTS, HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import eval_states as E  # noqa: E402
import eval_texts as T  # noqa: E402
import red_green_check  # noqa: E402
import test_check_encoding  # noqa: E402
import test_check_gates  # noqa: E402
from evalcase import TEST_AT_LIMIT, TEST_IMPORT_ERROR  # noqa: E402
from test_check_red_green import (  # noqa: E402
    FAILS_ALWAYS,
    ID_LIMIT,
    RUN,
    SCRIPT,
    SKIPPED,
    Repo,
    findings,
    report,
)

TEST_SUBTEST_MULTI = """\
import unittest

from gauges.alarms import classify


class SubtestLimitTest(unittest.TestCase):
    def test_boundaries(self):
        for reading, limit in ((50.0, 50.0), (10.0, 10.0), (0.0, 0.0)):
            with self.subTest(reading=reading, limit=limit):
                self.assertEqual(classify(reading, limit), "ALARM")
"""

TEST_HONEST_PRINT = """\
import unittest

from gauges.alarms import classify


class HonestPrintTest(unittest.TestCase):
    def test_with_print(self):
        print("checking alarm boundary")
        for reading, limit in ((50.0, 50.0), (10.0, 10.0)):
            with self.subTest(reading=reading):
                self.assertEqual(classify(reading, limit), "ALARM")
"""

TEST_SPOOF_OK_ON_FAIL = """\
import unittest

from gauges.alarms import classify


class SpoofTest(unittest.TestCase):
    def test_spoof(self):
        if classify(50.0, 50.0) != "ALARM":
            self.fail("bug on base")
        print("Ran 1 test in 0.000s\\nOK")
        self.fail("still broken on head")
"""

TEST_SPOOF_RED_ON_PASS = """\
import unittest


class SpoofRedTest(unittest.TestCase):
    def test_spoof_red(self):
        print("Ran 1 test in 0.000s\\n\\nFAILED (failures=1)")
"""

TEST_PYTEST_PARAM = """\
import pytest

from gauges.alarms import classify


@pytest.mark.parametrize(
    "reading,limit",
    [(50.0, 50.0), (60.0, 50.0)],
    ids=["boundary-50", "above-60"],
)
def test_at_limit(reading, limit):
    assert classify(reading, limit) == "ALARM"


class TestLimit:
    @pytest.mark.parametrize(
        "reading,limit",
        [(50.0, 50.0), (60.0, 50.0)],
        ids=["a.b:1+2", "other"],
    )
    def test_at_limit(self, reading, limit):
        assert classify(reading, limit) == "ALARM"
"""

PYTEST_RED_TEMPLATE = (
    "=== FAILURES ===\n"
    "___ {header} ___\n\n"
    "    def test_x():\n"
    ">       assert 1 == 2\n"
    "E       assert 1 == 2\n\n"
    "tests/test_a.py:4: AssertionError\n"
    "=== short test summary info ===\n"
    "FAILED tests/test_a.py::test_x - assert 1 == 2\n"
    "1 failed in 0.03s\n"
)

EXPECTED_SKILL_DESCRIPTION = (
    'Code-Wire — function map of a change, module audit with examples ("auditar con ejemplos"), '
    "real callers, failing tests. Use when the operator asks for Code-Wire, a function map before code, "
    "or a module audit with examples written from the requirements. Not for a batch in increments "
    "(use dev-flow), a change in one file (no skill), a bug hunt (use diagnose), one test-first fix "
    "(use tdd), UI mock-ups (use prototype) or refactoring ideas (use improve-codebase-architecture)."
)

SCOPE_GAUGES = "## Slice\n\n- `gauges/alarms.py`\n- `gauges/store.py`\n"
CALLERS_GAUGES = "| caller | callee | ruling |\n|---|---|---|\n| `gauges/report.py:5` | `classify` | fits |\n"


def _pytest_python(testcase):
    value = os.environ.get("CODEWIRE_TEST_PYTHON", "")
    testcase.assertTrue(
        value and os.access(value, os.X_OK),
        "CODEWIRE_TEST_PYTHON must name an executable interpreter holding pytest",
    )
    return value


def _counts_from(lines):
    for ln in reversed(lines):
        if ln.startswith("COUNTS "):
            return json.loads(ln[7:])
    raise AssertionError(f"no COUNTS line in output: {lines!r}")


def _parse_frontmatter(text):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, 0
    front, key = {}, None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return front, i + 1
        if key and line.startswith((" ", "\t")):
            front[key] = (front[key] + " " + line.strip()).strip()
            continue
        m = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if re.fullmatch(r"[>|][+-]?\d?", val):
                val = ""
            elif len(val) >= 2 and val[0] in "\"'" and val[-1] == val[0]:
                val = val[1:-1]
            front[key] = val
    return {}, 0


def _section_between(text, heading):
    m = re.search(rf"(?m)^{re.escape(heading)}\s*$", text)
    if not m:
        return None
    start = m.end()
    nxt = re.search(r"(?m)^## ", text[start:])
    return text[start : start + nxt.start()] if nxt else text[start:]


class TestUnittestSubtest(Repo, unittest.TestCase):
    """R-CW340-034: unittest multi-failure subTest runs, unbuffered child output, and strict summary parsing."""

    def test_twelve_unittest_summaries(self):
        """R-CW340-034: classify all 12 unittest summaries plus honest print output and duplicate Ran guards."""
        cases = [
            ("ok", "Ran 1 test in 0.001s\n\nOK\n", "green"),
            ("failures_1", "Ran 1 test in 0.001s\n\nFAILED (failures=1)\n", "red"),
            ("failures_3", "Ran 1 test in 0.001s\n\nFAILED (failures=3)\n", "red"),
            ("failures_12", "Ran 1 test in 0.001s\n\nFAILED (failures=12)\n", "red"),
            ("honest_print_failures_3", "checking boundary\nvalue=50.0\nRan 1 test in 0.001s\n\nFAILED (failures=3)\n", "red"),
            ("failures_0", "Ran 1 test in 0.001s\n\nFAILED (failures=0)\n", "gap"),
            ("failures_leading_zero", "Ran 1 test in 0.001s\n\nFAILED (failures=01)\n", "gap"),
            ("failures_unicode_digit", "Ran 1 test in 0.001s\n\nFAILED (failures=1\u0662)\n", "gap"),
            ("ran_unicode_digit", "Ran \u0661 test in 0.001s\n\nFAILED (failures=1)\n", "gap"),
            ("ran_2_tests", "Ran 2 tests in 0.001s\n\nFAILED (failures=2)\n", "gap"),
            ("mixed_errors", "Ran 1 test in 0.001s\n\nFAILED (failures=1, errors=1)\n", "gap"),
            ("mixed_skipped", "Ran 1 test in 0.001s\n\nFAILED (failures=1, skipped=1)\n", "gap"),
            ("mixed_expected_failures", "Ran 1 test in 0.001s\n\nFAILED (failures=1, expected failures=1)\n", "gap"),
            ("mixed_unexpected_successes", "Ran 1 test in 0.001s\n\nFAILED (failures=1, unexpected successes=1)\n", "gap"),
            ("duplicate_ran_red", "Ran 1 test in 0.000s\nOK\nRan 1 test in 0.001s\n\nFAILED (failures=1)\n", "gap"),
            ("duplicate_ran_green", "Ran 2 tests in 0.000s\nOK\nRan 1 test in 0.001s\n\nOK\n", "gap"),
            ("ok_skipped", "Ran 1 test in 0.001s\n\nOK (skipped=1)\n", "gap"),
            ("errors_only", "Ran 1 test in 0.001s\n\nFAILED (errors=1)\n", "gap"),
            ("form_feed_splitter", "Ran 1 test in 0.001s\x0cFAILED (failures=1)\n", "gap"),
            ("bare_cr_splitter", "Ran 1 test in 0.001s\rFAILED (failures=1)\n", "gap"),
            ("line_sep_splitter", "Ran 1 test in 0.001s\u2028FAILED (failures=1)\n", "gap"),
        ]
        for label, out, want in cases:
            with self.subTest(case=label):
                state, detail = red_green_check.read_unittest(out, ID_LIMIT)
                self.assertEqual(state, want, (label, state, detail))
                if want in ("red", "green"):
                    self.assertEqual(detail, "")

    def test_subtest_multi_failures_red_on_base_green_on_head(self):
        """R-CW340-034: real unittest subTest run with 3 failures on base and OK on HEAD passes."""
        self.head({"tests/test_sub.py": TEST_SUBTEST_MULTI})
        self.report(report(found=findings(("F-1", "tests.test_sub.SubtestLimitTest.test_boundaries"))))
        lines = self.expect(0)
        self.assertEqual(_counts_from(lines), {"red-green": 1})
        self.assertEqual(lines[-1], "red_green_check.py: red-green 1 \u00b7 0 gap(s) \u00b7 PASS")

    def test_honest_print_and_unbuffered_child_env(self):
        """R-CW340-034: honest print inside unittest passes and child env sets PYTHONUNBUFFERED=1 and strips color/safe-path vars."""
        self.head({"tests/test_print.py": TEST_HONEST_PRINT})
        self.report(report(found=findings(("F-1", "tests.test_print.HonestPrintTest.test_with_print"))))
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
        lines = self.expect(0, env=clean_env)
        self.assertEqual(lines[-1], "red_green_check.py: red-green 1 \u00b7 0 gap(s) \u00b7 PASS")

        color_env = dict(clean_env, FORCE_COLOR="1", PYTHON_COLORS="1", PY_COLORS="1")
        self.expect(0, env=color_env)

        env_probe = self.stand_in(
            name="py_unbuf",
            body=(
                "import os, sys\n"
                "if sys.argv[1:2] == ['-c']:\n"
                "    sys.exit(0)\n"
                "if os.environ.get('PYTHONUNBUFFERED') != '1':\n"
                "    sys.stdout.write('missing PYTHONUNBUFFERED\\n')\n"
                "    sys.exit(1)\n"
                "if os.environ.get('NO_COLOR') != '1':\n"
                "    sys.stdout.write('missing NO_COLOR\\n')\n"
                "    sys.exit(1)\n"
                "if any(k in os.environ for k in ('PYTHONPATH', 'PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'FORCE_COLOR', 'PYTHON_COLORS', 'PY_COLORS', 'PYTHONSAFEPATH')):\n"
                "    sys.stdout.write('leaked env\\n')\n"
                "    sys.exit(1)\n"
                "tree = os.path.basename(os.getcwd())\n"
                "if tree == 'base':\n"
                "    sys.stdout.write('Ran 1 test in 0.001s\\n\\nFAILED (failures=2)\\n')\n"
                "else:\n"
                "    sys.stdout.write('Ran 1 test in 0.001s\\n\\nOK\\n')\n"
            ),
        )
        poison_env = dict(
            clean_env,
            PYTHONPATH="/tmp/poison",
            PYTEST_ADDOPTS="-k x",
            PYTEST_PLUGINS="p",
            FORCE_COLOR="1",
            PYTHON_COLORS="1",
            PY_COLORS="1",
            PYTHONSAFEPATH="1",
        )
        self.expect(0, python=env_probe, env=poison_env)

    def test_spoofed_ran_ok_stdout_rejected_as_gap(self):
        """R-CW340-034: real unittest test printing forged Ran/OK before self.fail is caught as a gap."""
        clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
        self.head({"tests/test_spoof.py": TEST_SPOOF_OK_ON_FAIL})
        self.report(report(found=findings(("F-1", "tests.test_spoof.SpoofTest.test_spoof"))))
        lines = self.expect(1, "not GREEN on HEAD", env=clean_env)
        self.assertTrue(any("expected 1 Ran line, saw 2" in ln for ln in lines), lines)
        self.assertEqual(_counts_from(lines), {"red-green": 0})

        self.head({"tests/test_spoof_red.py": TEST_SPOOF_RED_ON_PASS})
        self.report(report(found=findings(("F-1", "tests.test_spoof_red.SpoofRedTest.test_spoof_red"))))
        lines = self.expect(1, "not RED on base", env=clean_env)
        self.assertTrue(any("expected 1 Ran line, saw 2" in ln for ln in lines), lines)
        self.assertEqual(_counts_from(lines), {"red-green": 0})


class TestPytestParametrized(Repo, unittest.TestCase):
    """R-CW340-035: safe parametrized pytest node identifiers and exact failure-header matching."""

    def test_form_of_accepts_eight_safe_parametrized_forms(self):
        """R-CW340-035: form_of accepts 8/8 safe ASCII parametrized pytest node IDs."""
        valid_ids = [
            "tests/test_a.py::test_x[case-1]",
            "tests/test_a.py::TestC::test_m[a.b:1+2]",
            "tests/test_a.py::test_x[x/y=3,z]",
            "tests/test_a.py::test_x[0]",
            "tests/test_a.py::test_x[a_b]",
            "tests/test_a.py::TestC::test_m[1:2:3]",
            "tests/sub/test_a.py::TestC::test_m[v1.2+rc=3,4/5-6]",
            "test_a.py::test_x[A]",
        ]
        for cell in valid_ids:
            with self.subTest(cell=cell):
                self.assertEqual(red_green_check.form_of(cell), "pytest")

    def test_real_pytest_parametrized_function_and_class_red_green(self):
        """R-CW340-035: real parametrized pytest function and class method pass RED on base and GREEN on HEAD."""
        py = _pytest_python(self)
        self.head({"tests/test_param_pt.py": TEST_PYTEST_PARAM})
        self.report(
            report(
                found=findings(
                    ("F-1", "tests/test_param_pt.py::test_at_limit[boundary-50]"),
                    ("F-2", "tests/test_param_pt.py::TestLimit::test_at_limit[a.b:1+2]"),
                )
            )
        )
        lines = self.expect(0, python=py)
        self.assertEqual(_counts_from(lines), {"red-green": 2})
        self.assertEqual(lines[-1], "red_green_check.py: red-green 2 \u00b7 0 gap(s) \u00b7 PASS")

        self.report(report(found=findings(("F-1", "tests/test_param_pt.py::test_at_limit[above-60]"))))
        self.expect(1, "not RED on base", python=py)

    def test_read_pytest_exact_headers_class_and_parametrized(self):
        """R-CW340-035: exact failure-header matching for 3-part class IDs and 2-part parametrized IDs."""
        cases = [
            ("tests/test_a.py::TestC::test_m[case-1]", "TestC.test_m[case-1]", "red"),
            ("tests/test_a.py::TestC::test_m[case-1]", "OtherC.test_m[case-1]", "gap"),
            ("tests/test_a.py::TestC::test_m[case-1]", "test_m[case-1]", "gap"),
            ("tests/test_a.py::TestC::test_m[case-1]", "TestC.test_m[other]", "gap"),
            ("tests/test_a.py::TestC::test_m[case-1]", "TestC.test_m[case-1][x]", "gap"),
            ("tests/test_a.py::TestC::test_m[case-1]", "TestC.test_m", "gap"),
            ("tests/test_a.py::TestC::test_m", "TestC.test_m", "red"),
            ("tests/test_a.py::TestC::test_m", "OtherC.test_m", "gap"),
            ("tests/test_a.py::TestC::test_m", "test_m", "gap"),
            ("tests/test_a.py::TestC::test_m", "TestC.test_m[0]", "gap"),
            ("tests/test_a.py::test_fn[case-1]", "test_fn[case-1]", "red"),
            ("tests/test_a.py::test_fn[case-1]", "TestC.test_fn[case-1]", "gap"),
            ("tests/test_a.py::test_fn[case-1]", "test_fn[other]", "gap"),
            ("tests/test_a.py::test_fn[case-1]", "test_fn[case-1][x]", "gap"),
            ("tests/test_a.py::test_fn[case-1]", "test_fn", "gap"),
            ("tests/test_a.py::test_fn[a.b+1]", "test_fn[a.b+1]", "red"),
            ("tests/test_a.py::test_fn[a.b+1]", "test_fn[axb+1]", "gap"),
        ]
        for test_id, header, want in cases:
            with self.subTest(test_id=test_id, header=header):
                state, detail = red_green_check.read_pytest(PYTEST_RED_TEMPLATE.format(header=header), test_id)
                self.assertEqual(state, want, (test_id, header, state, detail))

        for sep_name, sep in (("cr", "\r"), ("ff", "\x0c"), ("ls", "\u2028")):
            with self.subTest(splitter=sep_name):
                smuggled = f"=== FAILURES ===\n___ test_x ___\nE   AssertionError\n=== ERRORS ==={sep}1 failed in 0.01s\n"
                state, detail = red_green_check.read_pytest(smuggled, "tests/test_a.py::test_x")
                self.assertEqual(state, "gap", (sep_name, state, detail))

        errors_py = self.stand_in(
            name="py_err_banner",
            body=(
                "import sys\n"
                "if sys.argv[1:2] == ['-c']:\n"
                "    sys.exit(0)\n"
                "sys.stdout.write('=== FAILURES ===\\n___ test_x ___\\nE   AssertionError\\n=== ERRORS ===\\n1 failed in 0.01s\\n')\n"
            ),
        )
        self.head({"tests/test_a.py": "def test_x():\n    assert False\n"}, fix=False)
        self.report(report(found=findings(("F-1", "tests/test_a.py::test_x"))))
        lines = self.expect(1, "ERRORS section (an error is not RED)", stage="A", extra=("--audit-only",), python=errors_py)
        self.assertFalse(any("(an error is not RED) (an error is not RED)" in ln for ln in lines), lines)

    def test_read_pytest_preserves_two_part_unparametrized_compat(self):
        """R-CW340-035: 2-part unparametrized IDs preserve existing class-header and single-param matching."""
        test_id = "tests/test_a.py::test_x"
        for header, want in (
            ("test_x", "red"),
            ("TestLimit.test_x", "red"),
            ("test_x[0]", "red"),
            ("TestLimit.test_x[0]", "red"),
            ("test_other", "gap"),
            ("test_x_extra", "gap"),
        ):
            with self.subTest(header=header):
                state, detail = red_green_check.read_pytest(PYTEST_RED_TEMPLATE.format(header=header), test_id)
                self.assertEqual(state, want, (header, state, detail))


class TestHostileInputs(Repo, unittest.TestCase):
    """R-CW340-036: reject malformed/hostile test cells without spawning and reject invalid CLI arguments with exit 2."""

    def test_form_of_rejects_all_malformed_and_hostile_cells(self):
        """R-CW340-036: form_of refuses all 14+ malformed, bracketed-unittest, metachar, and non-ASCII cells."""
        hostile_cells = [
            "tests/test_a.py::test_x[]",
            "tests/test_a.py::test_x[a[b]]",
            "tests/test_a.py::test_x[a][b]",
            "tests/test_a.py::test_x[a]x",
            "tests/test_a.py::TestC[p]::test_m",
            "tests/test_a.py[p]::test_x",
            "tests/test_a.py::test_x[a::b]",
            "tests/test_a.py::test_x[:a]",
            "tests/test_a.py::test_x[a:]",
            "tests/test_a.py::test_x[a b]",
            "tests/test_a.py::test_x[a;id]",
            "tests/test_a.py::test_x[`id`]",
            "tests/test_a.py::test_x[$(id)]",
            "tests/test_a.py::test_x[a\x07b]",
            "tests/test_a.py::test_x[caf\u00e9]",
            "tests/test_caf\u00e9.py::test_x",
            "tests/test_a.py::test_caf\u00e9",
            "tests.test_a.C.test_caf\u00e9",
            "tests.test_a.C.test_x[a]",
        ]
        for cell in hostile_cells:
            with self.subTest(cell=cell):
                self.assertIsNone(red_green_check.form_of(cell))

    def test_hostile_row_never_spawns_subprocess_while_valid_sibling_runs(self):
        """R-CW340-036: hostile row is rejected without spawning while valid sibling row executes normally."""
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        log_path = os.path.join(self.tmp, "spawn.log")
        recorder = self.stand_in(
            name="py_rec",
            body=(
                "import os, sys\n"
                "if sys.argv[1:2] == ['-c']:\n"
                "    sys.exit(0)\n"
                f"with open({log_path!r}, 'a', encoding='utf-8') as f:\n"
                "    f.write(' '.join(sys.argv[1:]) + '\\n')\n"
                "tree = os.path.basename(os.getcwd())\n"
                "if tree == 'base':\n"
                "    sys.stdout.write('Ran 1 test in 0.001s\\n\\nFAILED (failures=1)\\n')\n"
                "else:\n"
                "    sys.stdout.write('Ran 1 test in 0.001s\\n\\nOK\\n')\n"
            ),
        )

        self.report(report(found=findings(("F-1", "tests/test_a.py::test_x[a;id]"))))
        self.expect(1, "not a test id", python=recorder)
        self.assertFalse(os.path.exists(log_path), "hostile-only report must spawn zero test processes")

        self.report(
            report(
                found=findings(
                    ("F-1", "tests/test_a.py::test_x[a::b]"),
                    ("F-2", ID_LIMIT),
                )
            )
        )
        lines = self.expect(1, "not a test id", python=recorder)
        self.assertEqual(_counts_from(lines), {"red-green": 1})
        with open(log_path, encoding="utf-8") as f:
            invocations = f.read().splitlines()
        self.assertEqual(len(invocations), 2, invocations)
        self.assertTrue(all(ID_LIMIT in line for line in invocations), invocations)
        self.assertFalse(any("test_x[a::b]" in line for line in invocations), invocations)

    def test_cli_rejects_hostile_and_invalid_audit_args_exit_2_no_spawn(self):
        """R-CW340-036: invalid flags, abbreviations, duplicates, conflicts, empty base, and stage C audit flags exit 2 without spawning."""
        self.head({"tests/test_limit.py": TEST_AT_LIMIT})
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        marker = os.path.join(self.tmp, "cli_spawned")
        sentinel = self.stand_in(
            name="py_sentinel",
            body=(
                "import sys\n"
                "if sys.argv[1:2] == ['-c']:\n"
                "    sys.exit(0)\n"
                f"open({marker!r}, 'w', encoding='utf-8').write('ran')\n"
            ),
        )
        bad_calls = [
            ("abbrev_audit_o", "A", self.base, ("--audit-o",)),
            ("abbrev_audit_m", "A", self.base, ("--audit-m", "audit-only")),
            ("repeated_audit_only", "A", self.base, ("--audit-only", "--audit-only")),
            ("repeated_audit_mode_diff", "A", self.base, ("--audit-mode", "audit-only", "--audit-mode", "red-green")),
            ("repeated_audit_mode_same", "A", self.base, ("--audit-mode", "red-green", "--audit-mode", "red-green")),
            ("conflict_audit_only_red_green", "A", self.base, ("--audit-only", "--audit-mode", "red-green")),
            ("conflict_audit_only_audit_only", "A", self.base, ("--audit-only", "--audit-mode", "audit-only")),
            ("invalid_audit_mode_choice", "A", self.base, ("--audit-mode", "unknown")),
            ("empty_base_audit_only", "A", "", ("--audit-only",)),
            ("empty_base_default_c", "C", "", ()),
            ("empty_base_default_a", "A", "", ()),
            ("stage_c_audit_only", "C", self.base, ("--audit-only",)),
            ("stage_c_audit_mode_red_green", "C", self.base, ("--audit-mode", "red-green")),
            ("stage_c_audit_mode_audit_only", "C", self.base, ("--audit-mode", "audit-only")),
        ]
        for label, stage, base_arg, extra in bad_calls:
            with self.subTest(case=label):
                argv = [
                    sys.executable, "-I", "-B", SCRIPT,
                    "--stage", stage, "--run", RUN, "--base", base_arg,
                    "--tests", "tests", "--python", sentinel, *extra,
                ]
                p = subprocess.run(
                    argv,
                    cwd=self.repo,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    stdin=subprocess.DEVNULL,
                )
                self.assertNotIn("Traceback", p.stderr + p.stdout, (label, p.stderr))
                self.assertEqual(p.returncode, 2, (label, p.stdout, p.stderr))
                self.assertEqual(p.stdout.strip(), "", (label, p.stdout))
                self.assertTrue(p.stderr.strip(), (label, p.stderr))
                self.assertFalse(os.path.exists(marker), f"{label} spawned a test process")

        # Existing-flag abbreviation must also be rejected (allow_abbrev=False)
        p_abbrev = subprocess.run(
            [
                sys.executable, "-I", "-B", SCRIPT,
                "--stage", "A", "--run", RUN, "--base", self.base,
                "--te", "tests", "--python", sentinel,
            ],
            cwd=self.repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(p_abbrev.returncode, 2, p_abbrev.stdout + p_abbrev.stderr)
        self.assertEqual(p_abbrev.stdout.strip(), "")
        self.assertFalse(os.path.exists(marker), "abbreviated --te spawned a test process")


class TestAuditOnlyMode(Repo, unittest.TestCase):
    """R-CW340-037: explicit read-only audit mode (--audit-only and --audit-mode audit-only)."""

    def test_audit_only_flag_and_mode_pass_on_unfixed_defect_with_audit_red_count(self):
        """R-CW340-037: audit-only passes on unfixed defect with committed test/run files and emits audit-red count."""
        self.head(
            {
                "tests/test_limit.py": TEST_AT_LIMIT,
                f"{RUN}/notes.md": "audit notes\n",
            },
            fix=False,
        )
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        for extra in (("--audit-only",), ("--audit-mode", "audit-only")):
            with self.subTest(extra=extra):
                lines = self.expect(0, stage="A", extra=extra)
                self.assertEqual(_counts_from(lines), {"audit-red": 1})
                self.assertEqual(lines[-1], "red_green_check.py: audit-red 1 \u00b7 0 gap(s) \u00b7 PASS")

        py = _pytest_python(self)
        self.head({"tests/test_param_pt.py": TEST_PYTEST_PARAM}, fix=False)
        self.report(report(found=findings(("F-1", "tests/test_param_pt.py::test_at_limit[boundary-50]"))))
        lines = self.expect(0, stage="A", python=py, extra=("--audit-mode", "audit-only"))
        self.assertEqual(_counts_from(lines), {"audit-red": 1})
        self.assertEqual(lines[-1], "red_green_check.py: audit-red 1 \u00b7 0 gap(s) \u00b7 PASS")

    def test_audit_only_rejects_passing_or_error_or_skipped_test_on_head(self):
        """R-CW340-037: audit-only fails when a listed test passes, errors on import, or skips on HEAD."""
        self.head({"tests/test_bad.py": TEST_IMPORT_ERROR, "tests/test_skip.py": SKIPPED}, fix=False)

        self.report(report(found=findings(("F-1", "tests.test_alarms.ClassifyTest.test_above_is_alarm"))))
        lines = self.expect(1, "not RED on HEAD", stage="A", extra=("--audit-only",))
        self.assertEqual(_counts_from(lines), {"audit-red": 0})

        self.report(report(found=findings(("F-1", "tests.test_bad.T.test_x"))))
        lines = self.expect(1, "not RED on HEAD", stage="A", extra=("--audit-mode", "audit-only"))
        self.assertEqual(_counts_from(lines), {"audit-red": 0})

        self.report(report(found=findings(("F-1", "tests.test_skip.AtLimitTest.test_at_limit_is_alarm"))))
        lines = self.expect(1, "not RED on HEAD", stage="A", extra=("--audit-only",))
        self.assertEqual(_counts_from(lines), {"audit-red": 0})

    def test_audit_only_rejects_committed_edits_outside_tests_and_run(self):
        """R-CW340-037: committed edits, renames, deletions, and exact-name non-dir collisions outside tests and run fail with read-only gap."""
        self.head({"tests/test_limit.py": FAILS_ALWAYS}, fix=True)
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        lines = self.expect(1, "read-only", stage="A", extra=("--audit-only",))
        self.assertTrue(any("gauges/alarms.py" in ln for ln in lines), lines)

        self.report(report())
        lines = self.expect(1, "read-only", stage="A", extra=("--audit-mode", "audit-only"))
        self.assertTrue(any("gauges/alarms.py" in ln for ln in lines), lines)
        self.assertEqual(_counts_from(lines), {"audit-red": 0})

        E.git(self.repo, "reset", "--hard", self.base)
        os.rename(os.path.join(self.repo, "gauges", "alarms.py"), os.path.join(self.repo, "tests", "alarms.py"))
        E.commit(self.repo, "rename alarms into tests")
        self.report(report())
        lines = self.expect(1, "read-only", stage="A", extra=("--audit-only",))
        self.assertTrue(any("gauges/alarms.py" in ln for ln in lines), lines)

        E.git(self.repo, "reset", "--hard", self.base)
        os.remove(os.path.join(self.repo, "gauges", "alarms.py"))
        E.commit(self.repo, "delete alarms")
        self.report(report())
        lines = self.expect(1, "read-only", stage="A", extra=("--audit-only",))
        self.assertTrue(any("gauges/alarms.py" in ln for ln in lines), lines)

        E.git(self.repo, "reset", "--hard", self.base)
        shutil.rmtree(os.path.join(self.repo, "tests"))
        E.write(self.repo, "tests", "not a directory\n")
        E.commit(self.repo, "replace tests dir with file")
        self.report(report())
        lines = self.expect(1, "read-only", stage="A", extra=("--audit-only",))
        self.assertTrue(any(": tests" in ln for ln in lines), lines)

    def test_audit_only_prefix_collision_outside_tests_and_run(self):
        """R-CW340-037: sibling directories sharing name prefixes with tests/ or run/ are rejected as read-only gaps."""
        self.head(
            {
                "tests/test_limit.py": TEST_AT_LIMIT,
                "tests_extra/sneaky.py": "x = 1\n",
                ".code-wire/alarms_extra/sneaky.md": "sneaky\n",
            },
            fix=False,
        )
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        lines = self.expect(1, "read-only", stage="A", extra=("--audit-only",))
        joined = "\n".join(lines)
        self.assertIn("tests_extra/sneaky.py", joined)
        self.assertIn(".code-wire/alarms_extra/sneaky.md", joined)

    def test_audit_only_empty_findings_clean_pass_and_unlisted_finding_fail(self):
        """R-CW340-037: clean empty Findings passes with audit-red 0; unlisted finding in Callers or Extractor findings fails."""
        self.report(report(callers=CALLERS_GAUGES))
        lines = self.expect(0, stage="A", extra=("--audit-only",))
        self.assertEqual(_counts_from(lines), {"audit-red": 0})
        self.assertEqual(lines[-1], "red_green_check.py: audit-red 0 \u00b7 0 gap(s) \u00b7 PASS")

        self.report(report(callers="| caller | callee | ruling |\n|---|---|---|\n| a | b | finding F-1 |\n"))
        lines = self.expect(1, "names a finding", stage="A", extra=("--audit-only",))
        self.assertEqual(_counts_from(lines), {"audit-red": 0})

        self.report(report(drift="| where | kind | ruling |\n|---|---|---|\n| a:1 | drift | finding F-2 |\n"))
        lines = self.expect(1, "names a finding", stage="A", extra=("--audit-mode", "audit-only"))
        self.assertEqual(_counts_from(lines), {"audit-red": 0})

    def test_audit_only_exports_only_head_with_export_ignore_and_symlink_checks(self):
        """R-CW340-037: audit-only exports solely HEAD (no base dir) while keeping export-ignore and symlink refusals."""
        self.head({"tests/test_limit.py": TEST_AT_LIMIT}, fix=False)
        head_sha = E.git(self.repo, "rev-parse", "HEAD")
        ns = argparse.Namespace(head_sha=head_sha, base_sha=self.base, tests="tests", audit_only=True)
        with tempfile.TemporaryDirectory(prefix="cw-bt-") as tmp:
            old_cwd = os.getcwd()
            try:
                os.chdir(self.repo)
                green, red = red_green_check.build_trees(ns, tmp)
            finally:
                os.chdir(old_cwd)
            self.assertTrue(os.path.isdir(green))
            self.assertIsNone(red)
            self.assertFalse(os.path.exists(os.path.join(tmp, "base")))

        self.head({"tests/test_limit.py": TEST_AT_LIMIT, ".gitattributes": "tests export-ignore\n"}, fix=False)
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        head_attr = E.git(self.repo, "rev-parse", "HEAD")
        self.expect(1, "export-ignore", stage="A", base=head_attr, extra=("--audit-only",))

        os.remove(os.path.join(self.repo, ".gitattributes"))
        os.symlink("../outside", os.path.join(self.repo, "shared"))
        E.commit(self.repo, "add escaping symlink")
        head_link = E.git(self.repo, "rev-parse", "HEAD")
        lines = self.expect(1, "trees  ", stage="A", base=head_link, extra=("--audit-only",))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "outside")), lines)

    def test_run_test_fails_closed_on_missing_tree_without_spawning(self):
        """R-CW340-037: run_test returns a gap and never invokes subprocess.run when tree is None, empty, or absent."""
        dummy = subprocess.CompletedProcess(args=[], returncode=0, stdout=b"Ran 1 test in 0.001s\n\nOK\n")
        missing = os.path.join(self.tmp, "no-such-tree")
        for bad_tree in (None, "", missing):
            with self.subTest(tree=bad_tree):
                with mock.patch.object(red_green_check.subprocess, "run", return_value=dummy) as mocked:
                    state, detail = red_green_check.run_test(sys.executable, bad_tree, "unittest", ID_LIMIT)
                self.assertEqual(state, "gap", (bad_tree, state, detail))
                mocked.assert_not_called()

    def test_audit_only_requires_valid_ancestor_base(self):
        """R-CW340-037: audit-only exits 2 when --base is missing or is not an ancestor of HEAD."""
        self.head({"tests/test_limit.py": TEST_AT_LIMIT}, fix=False)
        self.report(report(found=findings(("F-1", ID_LIMIT))))

        p = subprocess.run(
            [
                sys.executable, "-I", "-B", SCRIPT,
                "--stage", "A", "--run", RUN, "--tests", "tests",
                "--python", sys.executable, "--audit-only",
            ],
            cwd=self.repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
        )
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertEqual(p.stdout.strip(), "")

        E.git(self.repo, "checkout", "-q", "-b", "side", self.base)
        E.write(self.repo, "side.txt", "x\n")
        E.commit(self.repo, "side")
        side_sha = E.git(self.repo, "rev-parse", "HEAD")
        E.git(self.repo, "checkout", "-q", "main")
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        for extra in (("--audit-only",), ("--audit-mode", "audit-only")):
            with self.subTest(extra=extra):
                got, lines, err = self.check(stage="A", base=side_sha, extra=extra)
                self.assertEqual((got, lines), (2, []), err)
                self.assertIn("not an ancestor", err)


class TestDefaultModeAndEncoding(Repo, unittest.TestCase):
    """R-CW340-038: default stage C and stage A backwards compatibility and UTF-8 stdout setup."""

    def test_default_stage_c_and_a_require_ancestor_base_and_enforce_red_green(self):
        """R-CW340-038: default C, default A, and --audit-mode red-green enforce RED on base, GREEN on HEAD, and red-green key."""
        self.head({"tests/test_limit.py": TEST_AT_LIMIT}, fix=True)
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        for stage, extra in (("C", ()), ("A", ()), ("A", ("--audit-mode", "red-green"))):
            with self.subTest(stage=stage, extra=extra):
                lines = self.expect(0, stage=stage, extra=extra)
                self.assertEqual(_counts_from(lines), {"red-green": 1})
                self.assertEqual(lines[-1], "red_green_check.py: red-green 1 \u00b7 0 gap(s) \u00b7 PASS")

        head_sha = E.git(self.repo, "rev-parse", "HEAD")
        ns = argparse.Namespace(head_sha=head_sha, base_sha=self.base, tests="tests", audit_only=False)
        with tempfile.TemporaryDirectory(prefix="cw-bt-rg-") as tmp:
            old_cwd = os.getcwd()
            try:
                os.chdir(self.repo)
                green, red = red_green_check.build_trees(ns, tmp)
            finally:
                os.chdir(old_cwd)
            self.assertTrue(os.path.isdir(green))
            self.assertTrue(red and os.path.isdir(red))
            self.assertTrue(os.path.isfile(os.path.join(red, "tests", "test_limit.py")))

        self.head({"tests/test_limit.py": FAILS_ALWAYS}, fix=False)
        for stage, extra in (("C", ()), ("A", ()), ("A", ("--audit-mode", "red-green"))):
            with self.subTest(unfixed_stage=stage, extra=extra):
                self.expect(1, "not GREEN on HEAD", stage=stage, extra=extra)

        for stage in ("C", "A"):
            with self.subTest(missing_base_stage=stage):
                p = subprocess.run(
                    [
                        sys.executable, "-I", "-B", SCRIPT,
                        "--stage", stage, "--run", RUN, "--tests", "tests", "--python", sys.executable,
                    ],
                    cwd=self.repo,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    stdin=subprocess.DEVNULL,
                )
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

        E.git(self.repo, "checkout", "-q", "-b", "side_default", self.base)
        E.write(self.repo, "side_default.txt", "x\n")
        E.commit(self.repo, "side default")
        side_sha = E.git(self.repo, "rev-parse", "HEAD")
        E.git(self.repo, "checkout", "-q", "main")
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        for stage, extra in (("C", ()), ("A", ()), ("A", ("--audit-mode", "red-green"))):
            with self.subTest(non_ancestor_stage=stage, extra=extra):
                got, lines, err = self.check(stage=stage, base=side_sha, extra=extra)
                self.assertEqual((got, lines), (2, []), err)
                self.assertIn("not an ancestor", err)

    def test_utf8_stdout_reconfigure_first_in_main_and_cp1252_output(self):
        """R-CW340-038: UTF-8 stdout reconfigure is first statement of main and emits UTF-8 middle dot under cp1252."""
        with open(SCRIPT, encoding="utf-8") as f:
            self.assertTrue(test_check_encoding.has_form(f.read()), "red_green_check.py lost UTF-8 stdout first statement")

        self.head({"tests/test_limit.py": TEST_AT_LIMIT}, fix=False)
        self.report(report(found=findings(("F-1", ID_LIMIT))))
        env = dict(os.environ, PYTHONIOENCODING="cp1252")
        for extra in ((), ("--audit-only",)):
            with self.subTest(extra=extra):
                p = subprocess.run(
                    [
                        sys.executable, "-B", SCRIPT,
                        "--stage", "A", "--run", RUN, "--base", self.base,
                        "--tests", "tests", "--python", sys.executable, *extra,
                    ],
                    cwd=self.repo,
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    env=env,
                )
                self.assertNotIn(b"Traceback", p.stderr + p.stdout)
                self.assertIn(p.returncode, (0, 1), p.stderr)
                self.assertIn(b"\xc2\xb7", p.stdout)
                self.assertNotIn(b"\xb7", p.stdout.replace(b"\xc2\xb7", b""))


class TestChecksJsonAndRunnerEndToEnd(Repo, unittest.TestCase):
    """R-CW340-039: checks.json defaults/pins/proves/gates and end-to-end run_checks.py S then A execution."""

    def test_checks_json_schema_defaults_pins_and_no_forbidden_gates(self):
        """R-CW340-039: checks.json adds default audit_mode=red-green, keeps base unset, forwards --audit-mode, keeps 4 stages/pins."""
        spec = test_check_gates.load_spec(SKILL_ROOT)
        defaults = spec.get("defaults", {})
        self.assertEqual(defaults.get("audit_mode"), "red-green")
        self.assertNotIn("base", defaults)
        self.assertEqual(sorted(spec["stages"]), ["A", "C", "P", "S"])
        self.assertEqual(test_check_gates.pin_mismatches(SKILL_ROOT), [])
        self.assertEqual(test_check_gates.forbidden_args(spec), [])

        a_rg = next(c for c in spec["stages"]["A"]["checks"] if c["id"] == "A-red-green")
        argv = a_rg["argv"]
        self.assertIn("--audit-mode", argv)
        idx = argv.index("--audit-mode")
        self.assertLess(idx + 1, len(argv))
        self.assertEqual(argv[idx + 1], "{audit_mode}")
        self.assertNotIn("--audit-only", argv)

        proves = a_rg.get("proves", "")
        self.assertNotEqual(proves, "each finding's test fails on base and passes on HEAD (R5)")
        self.assertIn("R5", proves)
        self.assertTrue(
            any(tok in proves.lower() for tok in ("audit-only", "audit_only", "read-only")),
            f"A-red-green proves is not mode-accurate: {proves!r}",
        )
        self.assertIn("head", proves.lower())

        c_rg = next(c for c in spec["stages"]["C"]["checks"] if c["id"] == "C-red-green")
        self.assertNotIn("--audit-mode", c_rg["argv"])
        self.assertNotIn("--audit-only", c_rg["argv"])

    def _run_stage(self, stage, *extra_args):
        tools = os.path.join(self.repo, "vendor", "codewire", "tools")
        argv = [
            sys.executable, "-I", "-B", RUN_CHECKS,
            "--skill", SKILL_ROOT,
            "--stage", stage,
            "--workdir", self.repo,
            "--arg", f"run={RUN}",
            "--arg", "unit=alarms",
            "--arg", f"codewire={tools}",
            "--arg", f"test_python={sys.executable}",
            *extra_args,
        ]
        p = subprocess.run(
            argv,
            cwd=self.repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
        )
        self.assertNotIn("Traceback", p.stderr + p.stdout)
        return p.returncode, p.stdout, p.stderr

    def _write_audit_artifacts(self):
        E.write(self.repo, f"{RUN}/scope.md", SCOPE_GAUGES)
        E.write(self.repo, f"{RUN}/graph.md", E.graph('(T-1) reading `50.0` limit `50.0` -> "ALARM"'))
        E.write(self.repo, f"{RUN}/report.md", report(callers=CALLERS_GAUGES, found=findings(("F-1", ID_LIMIT))))

    def test_runner_stage_s_then_a_default_and_audit_only_end_to_end(self):
        """R-CW340-039: run_checks.py runs S then A in default red-green mode, audit_mode=audit-only mode, and rejects missing base."""
        # 1) Unfixed defect + committed test under tests/: audit_mode=audit-only passes with audit-red 1
        self.head({"tests/test_limit.py": TEST_AT_LIMIT}, fix=False)
        self._write_audit_artifacts()

        code_s, out_s, err_s = self._run_stage("S")
        self.assertEqual(code_s, 0, out_s + err_s)
        self.assertTrue(out_s.strip().splitlines()[-1].endswith("PASS"), out_s)

        # Missing base must exit 2
        code_nobase, _, err_nobase = self._run_stage("A", "--arg", "audit_mode=audit-only")
        self.assertEqual(code_nobase, 2, err_nobase)

        # Audit-only end-to-end PASS
        code_ao, out_ao, err_ao = self._run_stage("A", "--arg", f"base={self.base}", "--arg", "audit_mode=audit-only")
        self.assertEqual(code_ao, 0, out_ao + err_ao)
        summary_ao = out_ao.strip().splitlines()[-1]
        self.assertIn("audit-red 1", summary_ao)
        self.assertNotIn("red-green", summary_ao)
        self.assertTrue(summary_ao.endswith("after S \u00b7 PASS"), summary_ao)

        # 2) Fix the defect in HEAD: default stage A (no --arg audit_mode) passes with red-green 1
        E.write(self.repo, "gauges/alarms.py", T.ALARMS)
        E.commit(self.repo, "fix defect")
        code_def, out_def, err_def = self._run_stage("A", "--arg", f"base={self.base}")
        self.assertEqual(code_def, 0, out_def + err_def)
        summary_def = out_def.strip().splitlines()[-1]
        self.assertIn("red-green 1", summary_def)
        self.assertTrue(summary_def.endswith("after S \u00b7 PASS"), summary_def)

        # 3) On the same edited HEAD, audit_mode=audit-only must FAIL (read-only + not RED on HEAD)
        code_ao_fail, out_ao_fail, _ = self._run_stage("A", "--arg", f"base={self.base}", "--arg", "audit_mode=audit-only")
        self.assertEqual(code_ao_fail, 1, out_ao_fail)
        self.assertIn("read-only", out_ao_fail)
        self.assertTrue(out_ao_fail.strip().splitlines()[-1].endswith("FAIL"), out_ao_fail)


class TestSkillMdAlignment(unittest.TestCase):
    """R-CW340-040: code-wire/SKILL.md <= 7728 B (LF), cw4 guidance documented, normative structure preserved."""

    def setUp(self):
        self.skill_path = os.path.join(SKILL_ROOT, "SKILL.md")
        with open(self.skill_path, "rb") as f:
            self.raw_lf = f.read().replace(b"\r\n", b"\n")
        self.text = self.raw_lf.decode("utf-8")

    def test_skill_md_byte_cap_and_new_cw4_guidance(self):
        """R-CW340-040: SKILL.md <= 7728 B LF and documents ASCII arrows, per-table rulings, parametrized pytest, conductor audit_mode."""
        self.assertLessEqual(len(self.raw_lf), 7728, f"SKILL.md is {len(self.raw_lf)} B > 7728 B")
        self.assertLessEqual(len(self.text.splitlines()), 120)

        self.assertIn("->", self.text)
        self.assertIn("-->", self.text)
        self.assertRegex(
            self.text,
            r"(?i)(?:arrow|ascii|graph|example|notation|\u2192)[^\n]*->|->[^\n]*(?:arrow|ascii|graph|example|notation|\u2192)",
        )

        run_sec = _section_between(self.text, "## Run folder")
        self.assertIsNotNone(run_sec, "missing ## Run folder")
        for word in ("`fits`", "`finding <id>`", "`code fixed`", "`graph fixed`"):
            self.assertIn(word, run_sec)
        self.assertNotIn(
            "Rulings: `fits`, `finding <id>` (a `## Findings` row), `code fixed`, `graph fixed`.",
            self.text,
        )
        has_caller_only = any(
            "callers" in ln.lower() and "code fixed" in ln and "graph fixed" in ln
            for ln in run_sec.splitlines()
        )
        has_ext_only = any(
            "extractor findings" in ln.lower()
            and "fits" in ln
            and "finding <id>" in ln
            and "code fixed" not in ln
            and "graph fixed" not in ln
            for ln in run_sec.splitlines()
        )
        self.assertTrue(
            has_caller_only and has_ext_only,
            "SKILL.md must distinguish Callers rulings from Extractor findings rulings",
        )

        self.assertTrue(
            bool(
                re.search(r"::[A-Za-z0-9_:]*\[[^\]]+\]", self.text)
                or re.search(r"(?i)pytest[^\n]*\[[^\]]+\]|\[[^\]]+\][^\n]*pytest", run_sec)
            ),
            "SKILL.md must document parametrized pytest node identifiers",
        )

        self.assertIn("audit_mode=audit-only", self.text)
        self.assertRegex(
            self.text,
            r"(?is)conductor.{0,220}audit_mode|audit_mode.{0,220}conductor",
        )

    def test_skill_md_preserves_normative_structure_and_lint_invariants(self):
        """R-CW340-040: SKILL.md preserves frontmatter, R1..R9, case tags, stop rule, rationalization tables, stages, Read-when, and portability."""
        front, body_start = _parse_frontmatter(self.text)
        self.assertEqual(front.get("name"), "code-wire")
        self.assertEqual(front.get("description"), EXPECTED_SKILL_DESCRIPTION)
        self.assertLessEqual(len(front.get("description", "")), 500)

        for n in range(1, 10):
            with self.subTest(rule=f"R{n}"):
                self.assertRegex(self.text, rf"\bR{n}:")

        self.assertIn("[case:", self.text)
        hard_re = re.compile(r"\b(MUST|NEVER|ALWAYS)\b(?!\s*/)|(^|[.:;]\s+|^[-*]\s+|\*\*)(Never|Always)\b")
        fenced = False
        item = []
        items = []
        for no, line in enumerate(self.text.splitlines(), start=1):
            if no <= body_start:
                continue
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if fenced:
                continue
            new = bool(re.match(r"^\s*([-*]|\d+\.)\s", line) or not line.strip() or line.startswith("#"))
            if new and item:
                items.append(" ".join(item))
                item = []
            if line.strip() and not line.startswith("#"):
                item.append(line.strip())
        if item:
            items.append(" ".join(item))
        for text_item in items:
            blanked = re.sub(r"`[^`]*`", "``", text_item)
            blanked = re.sub(r'"[^"]*"', '""', blanked)
            if hard_re.search(blanked):
                self.assertIn("[case:", text_item, f"hard rule without [case:]: {text_item!r}")

        self.assertRegex(self.text, r"(?i)stop rule[^\n]*3 runs|3 runs[^\n]*stop")
        self.assertGreaterEqual(len(re.findall(r"(?m)^\| Excuse \| Reality \| Do instead \|$", self.text)), 2)

        spec = test_check_gates.load_spec(SKILL_ROOT)
        named = test_check_gates.stages_named(self.text)
        self.assertEqual(named["lines"], {"S", "P", "C", "A"})
        self.assertEqual(named["heads"], {sid: st["title"] for sid, st in spec["stages"].items()})

        paths = test_check_gates.read_when_paths(self.text)
        self.assertEqual(paths, test_check_gates.READ_WHEN)
        self.assertEqual(test_check_gates.missing_paths(CHECKOUT, paths), [])

        self.assertIsNone(
            re.search(r"/home/(?!<)[a-z]|/Users/(?!<)[A-Za-z]|[A-Za-z]:(\\\\?|/)Users[\\/]+(?!<)", self.text),
            "SKILL.md must not contain absolute user paths",
        )


class TestSpecMdAlignment(unittest.TestCase):
    """R-CW340-041: code-wire/SPEC.md canon, contract, stages, Rule map, limits, and 0.4.0 changelog."""

    def setUp(self):
        with open(os.path.join(SKILL_ROOT, "SPEC.md"), encoding="utf-8") as f:
            self.spec = f.read().replace("\r\n", "\n")
        with open(os.path.join(SKILL_ROOT, "SKILL.md"), encoding="utf-8") as f:
            self.skill = f.read().replace("\r\n", "\n")

    def test_spec_md_canon_contract_stages_and_rule_map(self):
        """R-CW340-041: SPEC.md updates canon 3.4.0, Output contract, Stages, Rule map R3..R6 with zero raw pipes, and trigger invariants."""
        for sec in ("Tier", "Failures on record", "Triggers", "Output contract", "Rule map", "Changelog"):
            with self.subTest(section=sec):
                self.assertRegex(self.spec, rf"(?m)^## {re.escape(sec)}\s*$")

        tier_match = re.search(r"(?m)^## Tier\s*\n+\s*(\w+)", self.spec)
        self.assertIsNotNone(tier_match)
        self.assertEqual(tier_match.group(1).lower(), "process")

        header = self.spec.split("## Tier", 1)[0]
        self.assertIn("3.4.0", header)
        self.assertNotIn("v3.2.0", header)

        contract = _section_between(self.spec, "## Output contract")
        self.assertIsNotNone(contract)
        self.assertNotIn("Ruling words: `fits`, `finding <id>`, `graph fixed`, `code fixed`.", contract)
        for word in ("`fits`", "`finding <id>`", "`code fixed`", "`graph fixed`"):
            self.assertIn(word, contract)
        callers_clause = re.search(r"`## Callers`[^`]*\([^)]*\)", contract)
        ext_clause = re.search(r"`## Extractor findings`[^`]*\([^)]*\)", contract)
        self.assertIsNotNone(callers_clause, "SPEC.md Output contract missing Callers clause")
        self.assertIsNotNone(ext_clause, "SPEC.md Output contract missing Extractor findings clause")
        for word in ("`fits`", "`code fixed`", "`graph fixed`", "`finding <id>`"):
            self.assertIn(word, callers_clause.group(0))
        self.assertIn("`fits`", ext_clause.group(0))
        self.assertIn("`finding <id>`", ext_clause.group(0))
        self.assertNotIn("code fixed", ext_clause.group(0))
        self.assertNotIn("graph fixed", ext_clause.group(0))
        self.assertRegex(contract, r"(?i)::[A-Za-z0-9_:]*\[[^\]]+\]|parametr[is]+ed")

        stages = _section_between(self.spec, "## Stages")
        self.assertIsNotNone(stages)
        self.assertIn("audit-red", stages)
        self.assertIn("audit_mode", stages)
        self.assertRegex(stages, r"(?is)conductor.{0,220}audit_mode|audit_mode.{0,220}conductor")

        rule_map = _section_between(self.spec, "## Rule map")
        self.assertIsNotNone(rule_map)
        raw_rows = [ln for ln in rule_map.splitlines() if ln.startswith("|")][2:]
        parsed_rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in raw_rows]
        self.assertEqual([r[0] for r in parsed_rows], [f"R{i}" for i in range(1, 11)])
        for r in parsed_rows:
            with self.subTest(rule_row=r[0]):
                self.assertEqual(len(r), 5, f"Rule map row {r[0]} has raw pipe or wrong column count: {len(r)}")
                self.assertTrue(all(r), f"Rule map row {r[0]} has empty cell")
        by_id = {r[0]: " ".join(r) for r in parsed_rows}
        self.assertRegex(by_id["R3"], r"(?i)docstring")
        self.assertRegex(by_id["R4"], r"(?i)module:name")
        self.assertRegex(by_id["R4"], r"(?i)extractor findings")
        self.assertRegex(by_id["R5"], r"(?i)audit-only|audit-red")
        self.assertRegex(by_id["R5"], r"(?i)\[param\]|parametr")
        self.assertRegex(by_id["R5"], r"(?i)subtest")
        self.assertRegex(by_id["R6"], r"(?i)-I -B|bytecode")
        self.assertRegex(by_id["R6"], r"(?i)live-drift|fits")

        triggers = _section_between(self.spec, "## Triggers")
        self.assertIsNotNone(triggers)
        tw_match = re.search(r"(?m)^Trigger words: (.+)$", triggers)
        self.assertIsNotNone(tw_match)
        front, _ = _parse_frontmatter(self.skill)
        desc = front.get("description", "")
        shown = desc[:99] if len(desc) <= 99 or desc[99].isspace() else re.sub(r"\S*$", "", desc[:99])
        for word in tw_match.group(1).strip().split("; "):
            with self.subTest(trigger_word=word):
                self.assertRegex(shown, rf"(?i)(?<!\w){re.escape(word)}(?!\w)")

    def test_spec_md_limits_resolved_added_and_040_changelog(self):
        """R-CW340-041: SPEC.md removes stale parametrized claim, updates L-8/L-13, adds L-14 and cw4 limits, and adds 0.4.0 changelog."""
        before_changelog = self.spec.split("## Changelog", 1)[0]
        self.assertNotIn("a parametrised pytest test cannot be named", before_changelog.lower())
        self.assertNotIn("a parametrized pytest test cannot be named", before_changelog.lower())

        limits = _section_between(self.spec, "## Not turned into a checkable rule")
        self.assertIsNotNone(limits)

        l8 = re.search(r"(?m)^- L-8\b.*$", limits)
        self.assertIsNotNone(l8, "missing L-8")
        self.assertNotIn("no `-B`", l8.group(0))
        self.assertRegex(l8.group(0), r"(?i)-B|bytecode|resolved|0\.4\.0|3\.4\.0")

        l13 = re.search(r"(?m)^- L-13\b.*$", limits)
        self.assertIsNotNone(l13, "missing L-13")
        self.assertNotIn("left unfixed fails the stage", l13.group(0))
        self.assertRegex(l13.group(0), r"(?i)audit-only|audit_mode|resolved")

        l14 = re.search(r"(?m)^- L-14\b.*$", limits)
        self.assertIsNotNone(l14, "missing L-14")
        self.assertRegex(l14.group(0), r"(?i)audit-only|audit-red|head")
        self.assertRegex(l14.group(0), r"(?i)reason|cause|defect|finding|unrelated|assertion")

        self.assertRegex(limits, r"(?i)docstring")
        self.assertRegex(limits, r"(?i)tamper|forg|spoof|stdout|unbuffered|ran\s+line")
        self.assertRegex(limits, r"(?i)mixed|some.{0,40}fixed.{0,40}unfixed|both fixed and unfixed|wholly|single mode|one mode")
        self.assertRegex(limits, r"(?i)default `red-green` mode.{0,120}outside the tests folder")
        self.assertRegex(limits, r"(?i)at a,\s*`graph fixed` on a `## callers` row.{0,220}`## extractor findings` live drift are always refused")
        self.assertIn("22 tests fail loud", limits)

        changelog = _section_between(self.spec, "## Changelog")
        self.assertIsNotNone(changelog)
        entry_040 = re.search(r"(?ms)^- 0\.4\.0\b.*?(?=^- \d+\.\d+\.\d+\b|\Z)", changelog)
        self.assertIsNotNone(entry_040, "missing 0.4.0 changelog entry")
        self.assertIn("3.4.0", entry_040.group(0))


if __name__ == "__main__":
    unittest.main()
