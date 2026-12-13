"""Controls of rule R1's caller predicate in scope_check.py: a counted file that imports the slice file's module is a caller.
Each case has a bad input (was `small` or over-counted before the import form) and a twin that behaves the same on both."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_check_scope as T  # noqa: E402

CLASS = "class Reader:\n    def read(self):\n        return 1\n"
LIMIT = "def default_limit():\n    return 50.0\n"


class CallerForm(T.ScopeCase):
    def called(self, entry, n, names=None):
        self.scope(entry)
        out = self.expect(0, f"callers {n} · 0 gap(s) · PASS")
        self.assertNotIn(T.MSG_SMALL, out)
        if names:
            self.assertIn("INFO callers outside the slice (read them in C or A): " + names + "\n", out)

    def small(self, entry):
        self.scope(entry)
        self.expect(1, T.MSG_SMALL)

    def test_a_class_used_from_three_files_is_not_small(self):
        self.put("pumps/reader.py", CLASS)
        self.put("pumps/a.py", "from pumps.reader import Reader\n\nR = Reader()\n")
        self.put("pumps/b.py", "import pumps.reader\n\nR = pumps.reader.Reader()\n")
        self.put("pumps/c.py", "from pumps import reader\n\nR = reader.Reader()\n")
        self.put("pumps/d.py", "READER = 'Reader'\n\n\ndef f():\n    return READER\n")
        self.called("pumps/reader.py", 3, "pumps/a.py, pumps/b.py, pumps/c.py")

    def test_a_decorator_a_value_an_alias_a_class_body_and_a_default_argument_are_callers(self):
        uses = {"deco": "from pumps.limits import default_limit\n\n\n@default_limit\ndef f():\n    pass\n",
                "value": "from pumps.limits import default_limit\n\nREG = {'x': default_limit}\n",
                "alias": "from pumps.limits import default_limit as dl\n\n\ndef f():\n    return dl()\n",
                "module alias": "import pumps.limits as lim\n\n\ndef f():\n    return lim.default_limit()\n",
                "class body": "from pumps.limits import default_limit\n\n\nclass C:\n    x = default_limit()\n",
                "default": "from pumps.limits import default_limit\n\n\ndef f(a=default_limit()):\n    return a\n"}
        for name, text in uses.items():
            with self.subTest(use=name):
                self.put("pumps/limits.py", LIMIT)
                self.put("pumps/user.py", text)
                self.called("pumps/limits.py", 1, "pumps/user.py")

    def test_an_import_inside_a_def_is_a_caller(self):
        self.put("pumps/limits.py", LIMIT)
        self.put("pumps/user.py", "def f():\n    from pumps.limits import default_limit\n    return default_limit()\n")
        self.called("pumps/limits.py", 1, "pumps/user.py")

    def test_a_relative_import_is_read_from_the_files_own_package(self):
        self.put("pumps/limits.py", LIMIT)
        for rel, text in (("pumps/a.py", "from .limits import default_limit\n"), ("pumps/b.py", "from . import limits\n"),
                          ("pumps/sub/c.py", "from .. import limits\n"), ("pumps/sub/d.py", "from ..limits import default_limit\n")):
            self.put(rel, text)
        self.called("pumps/limits.py", 4)

    def test_a_relative_import_above_the_top_folder_is_dropped(self):
        self.put("pumps/limits.py", LIMIT)
        self.put("pumps/user.py", "from ... import limits\n")
        self.small("pumps/limits.py")

    def test_a_package_init_is_imported_by_its_folder_name(self):
        self.put("pumps/__init__.py", LIMIT)
        self.put("user.py", "import pumps\n")
        self.called("pumps/__init__.py", 1, "user.py")

    def test_a_file_that_imports_another_module_does_not_count(self):
        self.put("pumps/limits.py", LIMIT)
        self.put("pumps/other.py", "def g():\n    return 1\n")
        self.put("pumps/user.py", "from pumps.other import g\n\nR = g()  # default_limit is named here, not imported\n")
        self.small("pumps/limits.py")

    def test_a_same_name_call_is_not_a_caller(self):
        self.put("tool.py", "def load(f):\n    return f\n\n\ndef save(f):\n    return f\n")
        self.put("pump.py", "import json\n\n\ndef read(f):\n    return json.load(f)\n")
        self.small("tool.py")
        self.put("pump.py", "from tool import load\n\n\ndef read(f):\n    return load(f)\n")
        self.called("tool.py", 1, "pump.py")

    def test_test_files_are_not_callers_wherever_they_sit(self):
        self.put("widget.py", "def load_widget(p):\n    return p\n")
        for rel in ("test_widget.py", "test/check.py", "widget_test.py", "conftest.py", "pkg/test_x.py", "tests/y.py"):
            with self.subTest(test_file=rel):
                self.put(rel, "import widget\n")
                self.small("widget.py")
                os.remove(os.path.join(self.repo, rel))
        self.put("testing_tools.py", "import widget\n")
        self.called("widget.py", 1, "testing_tools.py")

    def test_a_script_nothing_imports_is_small_even_when_its_defs_call_each_other(self):
        self.put("tool.py", "def helper(x):\n    return x\n\n\ndef main(x):\n    return helper(x)\n")
        self.small("tool.py")
        self.put("run.py", "import tool\n")
        self.called("tool.py", 1, "run.py")

    def test_a_dynamic_import_is_not_seen(self):
        self.put("tool.py", LIMIT)
        self.put("run.py", "import importlib\n\nM = importlib.import_module('tool')\n")
        self.small("tool.py")

    def test_an_unparsed_test_file_is_not_a_gap_and_an_unparsed_counted_file_is(self):
        self.put("tool.py", LIMIT)
        self.put("test_tool.py", "def (:\n")
        self.small("tool.py")
        self.put("broken.py", "def (:\n")
        self.scope("tool.py")
        self.expect(1, "CALLER  `broken.py` cannot be parsed")

    def test_a_src_layout_is_seen_by_every_import_root(self):
        self.put("src/pkg/mod.py", LIMIT)
        self.put("src/app.py", "from pkg.mod import default_limit\n")
        self.called("src/pkg/mod.py", 1, "src/app.py")
        self.put("src/other.py", "import src.pkg.mod\n")
        self.called("src/pkg/mod.py", 2, "src/app.py, src/other.py")

    def test_a_flat_script_folder_is_imported_by_its_bare_name(self):
        self.put("tools/mod.py", LIMIT)
        self.put("tools/use.py", "import mod\n")
        self.called("tools/mod.py", 1, "tools/use.py")

    def test_a_bare_name_does_not_reach_a_module_inside_a_package(self):
        self.put("pkg/__init__.py", "")
        self.put("pkg/mod.py", LIMIT)
        self.put("elsewhere.py", "import mod\n")
        self.small("pkg/mod.py")
        self.put("src/pkg/__init__.py", "")
        self.put("src/pkg/inner.py", LIMIT)
        self.put("src/app.py", "import inner\n")
        self.small("src/pkg/inner.py")

    def test_a_sibling_in_a_package_folder_imports_the_slice_by_its_bare_name(self):
        self.put("app/__init__.py", "")
        self.put("app/utils.py", "def clamp(x):\n    return x\n")
        self.put("app/main.py", "from utils import clamp\n\n\ndef run():\n    return clamp(3)\n")
        self.called("app/utils.py", 1, "app/main.py")

    def test_a_sibling_in_a_package_folder_that_imports_another_module_does_not_count(self):
        self.put("app/__init__.py", "")
        self.put("app/utils.py", "def clamp(x):\n    return x\n")
        self.put("app/helpers.py", "def clamp(x):\n    return x\n")
        self.put("app/main.py", "from helpers import clamp\n\n\ndef run():\n    return clamp(3)\n")
        self.small("app/utils.py")

    def test_a_bare_name_from_another_folder_does_not_reach_a_module_of_a_package_folder(self):
        self.put("app/__init__.py", "")
        self.put("app/utils.py", "def clamp(x):\n    return x\n")
        for rel in ("tools/run.py", "app/sub/run.py"):
            self.put(rel, "import utils\n")
        self.small("app/utils.py")

    def test_an_extractor_without_the_by_name_call_reader_is_accepted(self):
        old = os.path.join(self.tmp, "old-tools")
        os.makedirs(old)
        with open(os.path.join(old, "codewire_extract.py"), "w", encoding="utf-8") as f:
            f.write("SKIP_DIRS = set()\n\n\ndef defs_with_qualnames(tree):\n    return [('f', tree, None)]\n")
        self.put("tool.py", LIMIT)
        self.put("run.py", "import tool\n")
        self.scope("tool.py")
        self.expect(0, "callers 1", codewire=old)


if __name__ == "__main__":
    unittest.main()
