"""test_check_example_stage_a.py: example_check.py stage A (E9), split from test_check_example.py to keep both under 300 lines."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_check_example import CLASSIFY, RUN, SUMMARY, WRITE, Fx, graph  # noqa: E402


class StageA(Fx):
    def test_e9_a_slice_function_with_no_node(self):
        self.scope("gauges/alarms.py", "gauges/store.py", "gauges/report.py")
        self.graphs(graph(CLASSIFY, WRITE))
        self.expect(1, "A", "gauges/report.py:summary: no node")

    def test_e9_every_slice_function_has_a_node(self):
        self.scope("gauges/alarms.py", "gauges/store.py", "gauges/report.py")
        self.graphs(graph(CLASSIFY, WRITE, SUMMARY))
        out = self.expect(0, "A", "nodes 3")
        self.assertTrue(out.rstrip().endswith("example_check: nodes 3 · 0 gap(s) · PASS"))

    def test_e9_no_scope_or_no_graph_is_nothing_to_inspect(self):
        self.graphs(graph(CLASSIFY, WRITE, SUMMARY))
        self.expect(1, "A", "no slice declared")
        self.scope("gauges/alarms.py", "gauges/report.py")
        os.remove(os.path.join(self.repo, RUN, "graph.md"))
        self.expect(1, "A", "graph.md: missing")

    def test_e9_a_slice_function_whose_node_has_no_example(self):
        self.scope("gauges/alarms.py", "gauges/report.py")
        self.graphs(graph(CLASSIFY.split("examples:")[0], SUMMARY))
        self.expect(1, "A", "gauges/alarms.py:classify: no example with an anchor")


if __name__ == "__main__":
    unittest.main()
