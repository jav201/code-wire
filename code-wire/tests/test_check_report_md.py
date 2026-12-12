"""test_check_report_md.py: the shared reader of report.md (the gauges toy; invented vocabulary)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import report_md  # noqa: E402

GOOD = """\
# Report

Prose is allowed here.

## Callers

| caller | callee | ruling |
|---|---|---|
| `gauges/report.py:5` | `classify` | fits |

## Extractor findings

none.

## Findings

| id | requirement | test |
|---|---|---|
| F-1 | R-1 | `tests.test_alarms.ClassifyTest.test_at_limit_is_alarm` |
"""


def read_text(text):
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "report.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return report_md.read(path)


class ReaderTest(unittest.TestCase):
    def test_good_report_gives_rows_keyed_by_header_and_no_gap(self):
        tables, gaps = read_text(GOOD)
        self.assertEqual(gaps, [])
        self.assertEqual(tables["Callers"], [{"caller": "gauges/report.py:5", "callee": "classify", "ruling": "fits"}])
        self.assertEqual(tables["Extractor findings"], [])
        self.assertEqual(tables["Findings"][0]["test"], "tests.test_alarms.ClassifyTest.test_at_limit_is_alarm")

    def test_none_in_every_section_is_three_empty_lists(self):
        tables, gaps = read_text(GOOD.split("## Callers")[0] + "## Callers\n\nnone.\n\n## Extractor findings\n\nnone.\n\n## Findings\n\nnone.\n")
        self.assertEqual((tables, gaps), ({"Callers": [], "Extractor findings": [], "Findings": []}, []))

    def test_missing_file_is_a_gap_not_a_traceback(self):
        tables, gaps = report_md.read(os.path.join(tempfile.gettempdir(), "no-such-dir-cw", "report.md"))
        self.assertEqual(tables["Callers"], [])
        self.assertTrue(gaps and "nothing to inspect" in gaps[0])


class RefusalTest(unittest.TestCase):
    def gaps(self, text):
        return read_text(text)[1]

    def test_missing_heading(self):
        self.assertTrue(any("missing the heading `## Findings`" in g for g in self.gaps(GOOD.split("## Findings")[0])))

    def test_heading_twice(self):
        self.assertTrue(any("appears twice" in g for g in self.gaps(GOOD + "\n## Findings\n\nnone.\n")))

    def test_section_empty_without_none(self):
        self.assertTrue(any("is empty" in g for g in self.gaps(GOOD.replace("none.", ""))))

    def test_none_with_a_table_beside_it(self):
        text = GOOD.replace("none.\n", "none.\n\n| where | kind | ruling |\n|---|---|---|\n| a:1 | k | fits |\n")
        self.assertTrue(any("`none.` with more lines" in g for g in self.gaps(text)))

    def test_result_column_is_refused(self):
        self.assertTrue(any("header must be exactly" in g for g in self.gaps(GOOD.replace("| ruling |", "| result |"))))

    def test_status_and_red_columns_are_refused(self):
        for column in ("status", "RED"):
            self.assertTrue(any("header must be exactly" in g for g in self.gaps(GOOD.replace("| test |", f"| {column} |"))), column)

    def test_extra_column_is_refused(self):
        self.assertTrue(self.gaps(GOOD.replace("| caller | callee | ruling |", "| caller | callee | ruling | note |")))

    def test_row_with_a_cell_missing(self):
        self.assertTrue(any("not a row" in g for g in self.gaps(GOOD.replace("| fits |", "|"))))

    def test_t7a_empty_or_repeated_finding_id(self):
        row = "| F-1 | R-1 | tests.test_alarms.ClassifyTest.test_x |\n"
        self.assertTrue(any("empty id" in g for g in self.gaps(GOOD.replace("| F-1 |", "|  |"))))
        self.assertTrue(any("F-1 is given twice" in g for g in self.gaps(GOOD + row)))
        self.assertEqual(self.gaps(GOOD + row.replace("F-1", "F-2")), [])

    def test_f13_empty_requirement_or_test_cell(self):
        row = "| F-1 | R-1 | `tests.test_alarms.ClassifyTest.test_at_limit_is_alarm` |"
        self.assertTrue(any("empty requirement cell" in g for g in self.gaps(GOOD.replace("| F-1 | R-1 |", "| F-1 |  |"))))
        self.assertTrue(any("empty test cell" in g for g in self.gaps(GOOD.replace(row, "| F-1 | R-1 |  |"))))
        self.assertEqual(self.gaps(GOOD), [])

    def test_header_only_table_is_refused(self):
        text = GOOD.replace("| `gauges/report.py:5` | `classify` | fits |\n", "")
        self.assertTrue(any("no separator line, or no row" in g for g in self.gaps(text)))

    def test_pipe_line_outside_the_three_tables(self):
        self.assertTrue(any("outside the three tables" in g for g in self.gaps(GOOD.replace("Prose is allowed here.", "| a | b |"))))

    def test_prose_between_heading_and_table_is_refused(self):
        self.assertTrue(self.gaps(GOOD.replace("## Callers\n", "## Callers\n\nall fine\n")))

    def test_other_heading_after_a_section_ends_it(self):
        tables, gaps = read_text(GOOD + "\n## Notes\n\nfree prose, no pipes\n")
        self.assertEqual(gaps, [])
        self.assertEqual(len(tables["Findings"]), 1)


if __name__ == "__main__":
    unittest.main()
