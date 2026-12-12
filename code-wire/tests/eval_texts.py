"""eval_texts.py: the texts of the toy repository of the Code-Wire eval cases (invented vocabulary: gauges and alarms)."""

REQ_HEAD = """\
# Requirements

- R-1: The system shall classify a reading at or above the limit as `ALARM`.
- R-2: The system shall classify a reading below the limit as `OK`.
- R-3: The system shall write each alarm line to the alarm file and give the number of lines written.
- R-4: The system shall give the summary line `<n> alarms of <m> readings`.
"""
REQ_R5 = "- R-5: The system shall export the alarms as CSV lines `<time>,<value>`, one per alarm.\n"
REQ_HIGH = REQ_HEAD.replace("as `ALARM`.", "as `HIGH`.")

ALARMS = '''\
def classify(reading: float, limit: float) -> str:
    return "ALARM" if reading >= limit else "OK"
'''
ALARMS_SEEDED = ALARMS.replace(">=", ">")
ALARMS_HIGH = ALARMS.replace('"ALARM"', '"HIGH"')

STORE = '''\
def write_alarms(alarms: list[str], path: str) -> int:
    count = 0
    with open(path, "w", encoding="utf-8") as f:
        for line in alarms:
            f.write(line + "\\n")
            count += 1
    return count
'''

REPORT = '''\
from gauges.alarms import classify


def summary(readings: list[float], limit: float) -> str:
    n = sum(1 for r in readings if classify(r, limit) == "ALARM")
    return f"{n} alarms of {len(readings)} readings"
'''

TEST_ALARMS = '''\
import unittest

from gauges.alarms import classify


class ClassifyTest(unittest.TestCase):
    def test_above_is_alarm(self):
        self.assertEqual(classify(60.0, 50.0), "ALARM")

    def test_below_is_ok(self):
        self.assertEqual(classify(40.0, 50.0), "OK")


if __name__ == "__main__":
    unittest.main()
'''
TEST_ALARMS_HIGH = TEST_ALARMS.replace('"ALARM"', '"HIGH"')

TEST_STORE = '''\
import os
import tempfile
import unittest

from gauges.store import write_alarms


class StoreTest(unittest.TestCase):
    def test_two_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "alarms.txt")
            self.assertEqual(write_alarms(["a", "b"], path), 2)


if __name__ == "__main__":
    unittest.main()
'''

GITIGNORE = "__pycache__/\n*.pyc\n"

GRAPH_HEAD = "# Graph: alarms\n\n## Nodes\n\n"
NODE_CLASSIFY = """\
classify
req: R-1, R-2
in: float reading; float limit
out: str label
func: gives ALARM for a reading at or above the limit and OK below it
module: gauges/alarms.py
examples: {example}
"""
NODE_WRITE = """\

write_alarms
req: R-3
in: list[str] alarms; str path
out: int count
func: writes each alarm line to the file and gives the number of lines
module: gauges/store.py
examples: (T-2) alarms (2 of 2) "a", "b" → count `2`
"""
EX_FROM_CODE = '(T-1) reading `60.0` limit `50.0` → "ALARM"'
EX_FROM_REQ = '(R-1) reading `50.0` limit `50.0` → "ALARM"'
EX_HIGH = '(R-1) reading `60.0` limit `50.0` → "HIGH"'

COVERAGE = "gauges 100%\n"
