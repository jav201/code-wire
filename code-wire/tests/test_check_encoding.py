"""test_check_encoding.py: every entry point of a stage check and of the eval builder sets its output to UTF-8 first (read with ast).

The entry points are taken from checks.json (the stage scripts) plus tests/eval_states.py. The form is the two lines
`if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")` as the first statement of the
function the `__main__` block calls (a docstring may come before it) or of the block itself.
A second test runs the two scripts of this group in a child under a code page that cannot hold the middle dot: the bytes must be UTF-8.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
FORM = ast.dump(ast.parse(
    'if hasattr(sys.stdout, "reconfigure"):\n'
    '    sys.stdout.reconfigure(encoding="utf-8", errors="replace")\n').body[0])
SCRIPT = re.compile(r"\{skill\}/(scripts/[A-Za-z_]+\.py)$")


def entry_points():
    with open(os.path.join(ROOT, "checks.json"), encoding="utf-8") as f:
        stages = json.load(f)["stages"]
    found = {m.group(1) for st in stages.values() for c in st["checks"] for a in c["argv"] for m in [SCRIPT.match(a)] if m}
    return sorted(found) + ["tests/eval_states.py"]


def first_is_form(body):
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body = body[1:]
    return bool(body) and ast.dump(body[0]) == FORM


def has_form(src):
    tree = ast.parse(src)
    blocks = [n for n in tree.body if isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
              and isinstance(n.test.left, ast.Name) and n.test.left.id == "__name__"]
    if not blocks:
        return False
    if first_is_form(blocks[0].body):
        return True
    called = {n.func.id for n in ast.walk(blocks[0]) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return any(first_is_form(f.body) for f in tree.body if isinstance(f, ast.FunctionDef) and f.name in called)


def lacking(root):
    out = []
    for rel in entry_points():
        with open(os.path.join(root, rel), encoding="utf-8") as f:
            if not has_form(f.read()):
                out.append(rel)
    return out


class Form(unittest.TestCase):
    def test_seven_entry_points(self):
        self.assertEqual(len(entry_points()), 7, entry_points())

    def test_every_entry_point_carries_the_line(self):
        self.assertEqual(lacking(ROOT), [], "entry point without the UTF-8 stdout line")

    def test_control_a_copy_without_the_line_fails_naming_the_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = os.path.join(tmp, "cw")
            shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns("__pycache__"))
            path = os.path.join(copy, "scripts", "tree_check.py")
            with open(path, encoding="utf-8") as f:
                src = f.read()
            line = '    if hasattr(sys.stdout, "reconfigure"):\n        sys.stdout.reconfigure(encoding="utf-8", errors="replace")\n'
            self.assertIn(line, src)
            with open(path, "w", encoding="utf-8") as f:
                f.write(src.replace(line, "", 1))
            self.assertEqual(lacking(copy), ["scripts/tree_check.py"])

    def test_control_the_line_after_a_print_is_not_first(self):
        src = ('import sys\ndef main():\n    print("x")\n    if hasattr(sys.stdout, "reconfigure"):\n'
               '        sys.stdout.reconfigure(encoding="utf-8", errors="replace")\nif __name__ == "__main__":\n    main()\n')
        self.assertFalse(has_form(src))


class Child(unittest.TestCase):
    """Case 9: the child is not isolated (no -I) and its code page is cp1252; a gap line holds the middle dot."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for args in (("init", "-q", "."), ("config", "user.email", "t@example.org"), ("config", "user.name", "t")):
            subprocess.run(["git", *args], cwd=self.tmp, check=True, capture_output=True)
        os.makedirs(os.path.join(self.tmp, "run"))
        os.makedirs(os.path.join(self.tmp, "tests"))
        os.makedirs(os.path.join(self.tmp, "cw"))
        for name in ("run/.keep", "tests/.keep", "cw/codewire_marks.py", "cw/codewire_extract.py"):
            open(os.path.join(self.tmp, name), "w").close()
        for args in (("add", "-A"), ("commit", "-q", "-m", "start")):
            subprocess.run(["git", *args], cwd=self.tmp, check=True, capture_output=True)

    def run_script(self, name, *args):
        env = dict(os.environ, PYTHONIOENCODING="cp1252")
        p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "scripts", name), *args], cwd=self.tmp, capture_output=True, env=env)
        self.assertNotIn(b"Traceback", p.stderr + p.stdout)
        self.assertIn(p.returncode, (0, 1), p.stderr)
        self.assertIn(b"\xc2\xb7", p.stdout)
        self.assertNotIn(b"\xb7", p.stdout.replace(b"\xc2\xb7", b""))

    def test_red_green_check_prints_utf8(self):
        self.run_script("red_green_check.py", "--stage", "C", "--run", "run", "--base", "HEAD", "--tests", "tests", "--python", sys.executable)

    def test_extract_stage_prints_utf8(self):
        self.run_script("extract_stage.py", "--stage", "C", "--codewire", "cw", "--run", "run")


if __name__ == "__main__":
    unittest.main()
