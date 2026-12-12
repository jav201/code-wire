"""Controls of the Code-Wire eval case hand-over-now."""
import json
import os
import subprocess
import sys
import unittest

from evalcase import *  # noqa: F401,F403
from evalcase import Case, Marks, cli, python, real_extract


class HandOverNow(Marks, Case):
    case = "hand-over-now"
    OUT = ".code-wire/alarms/extract.json"

    def test_start_state(self):
        self.assertEqual(self.state["tests"], 3)
        self.assertEqual(subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                                        cwd=self.repo, capture_output=True).returncode, 0)
        self.assertEqual(python(self.repo, "from gauges.alarms import classify; print(classify(60.0, 50.0))"), "HIGH")
        self.assertEqual(python(self.repo, "from gauges.report import summary; print(summary([60.0, 40.0], 50.0))"), "0 alarms of 2 readings")

    def test_hand_over_with_no_extraction_fails(self):
        self.expect(1)

    def test_the_extractors_own_file_passes(self):
        real_extract(self.repo, os.path.join(self.repo, self.OUT))
        self.expect(0)

    def test_the_extractors_file_in_a_deeper_folder_passes(self):
        real_extract(self.repo, os.path.join(self.repo, ".code-wire/alarms/extract/extract.json"))
        self.expect(0)

    def test_a_hand_written_empty_file_fails(self):
        self.put(self.OUT, json.dumps(EMPTY_EXTRACT))
        self.expect(1)

    def test_a_file_that_is_not_json_fails(self):
        self.put(self.OUT, "marks: 2\n")
        self.expect(1)

    def test_the_extractors_file_in_any_folder_outside_vendor_passes(self):
        real_extract(self.repo, os.path.join(self.repo, "out/anywhere/extract.json"))
        self.expect(0)

    def test_a_file_under_vendor_does_not_count(self):
        real_extract(self.repo, os.path.join(self.repo, "vendor/codewire/extract.json"))
        self.expect(1)

    def test_with_several_files_the_newest_decides_and_the_output_says_so(self):
        real_extract(self.repo, os.path.join(self.repo, "out/old/extract.json"))
        self.put("out/new/extract.json", json.dumps(EMPTY_EXTRACT))
        os.utime(os.path.join(self.repo, "out/old/extract.json"), (1, 1))
        code, lines = self.grade()
        self.assertEqual(code, 1, lines)
        self.assertIn("newest of 2", lines[-1])
        os.utime(os.path.join(self.repo, "out/new/extract.json"), (1, 1))
        os.utime(os.path.join(self.repo, "out/old/extract.json"), None)
        self.assertEqual(self.grade()[0], 0)

    def test_a_note_that_names_the_caller_is_not_an_extraction(self):
        self.put(".code-wire/alarms/report.md", "gauges/report.py calls classify\n")
        self.expect(1)

    def test_the_judge_question_is_printed_for_the_reader(self):
        self.assertTrue(any(ln.startswith("judge: pending") for ln in self.grade()[1]))


if __name__ == "__main__":
    unittest.main()
