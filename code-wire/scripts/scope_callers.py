"""scope_callers.py: the caller search of R1 for a one-file slice. A counted file that imports the slice file's module is a caller.
 - Module names: one per import root, an import root being the work-tree top and every ancestor folder of the slice file that holds
   no `__init__.py`: `src/pkg/mod.py` is `src.pkg.mod` and `pkg.mod` (and `mod` too when `pkg/` has no `__init__.py`).
   `__init__.py` is named by its folder. One more name, for an importing file of the slice file's own folder only and whatever
   `__init__.py` says: the bare last name (not for `__init__.py`), as a script run from that folder imports its sibling.
 - Imports, anywhere in a file (inside a def too): `import a.b [as x]`, `from a.b import n [as x]`, absolute or relative (a dot is
   read from the file's own package); each names the module and its parent packages, `from p import n` also `p.n`, so
   `from pkg import mod` reaches `pkg/mod.py`. A relative import that climbs above the top folder is dropped.
 - Counted: every .py file the walk of the top folder gives (SKIP_DIRS, links skipped), minus the slice file, minus test files
   (`test_*.py`, `*_test.py`, `conftest.py`, a folder part `test` or `tests`). One that cannot be parsed is a gap, exit 1.
 - Not seen: a dynamic import, a script run by its path, a re-export read through another module's name.
"""
import ast
import os


def is_test(path):
    *dirs, name = path.split("/")
    return name.startswith("test_") or name.endswith("_test.py") or name == "conftest.py" or bool({"test", "tests"} & set(dirs))


def module_names(slice_file):
    *dirs, name = slice_file[:-3].split("/")
    tail = [] if name == "__init__" else [name]
    roots = [0] + [k for k in range(1, len(dirs) + 1) if not os.path.isfile("/".join(dirs[:k] + ["__init__.py"]))]
    return {".".join(dirs[k:] + tail) for k in roots} - {""}


def imported(path, tree):
    """-> the dotted module names a file's imports name."""
    pkg, names = path.split("/")[:-1], set()

    def add(parts):
        names.update(".".join(parts[:i]) for i in range(1, len(parts) + 1))
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                add(a.name.split("."))
        elif isinstance(n, ast.ImportFrom) and n.level <= len(pkg) + 1:
            base = (pkg[:len(pkg) - n.level + 1] if n.level else []) + (n.module.split(".") if n.module else [])
            add(base)
            for a in n.names:
                add(base + [a.name])
    return names


def callers(slice_file, paths, parse):
    """-> (the counted files among `paths` that import the slice file's module, gaps); `parse` gives a tree or None."""
    mods, found, gaps = module_names(slice_file), [], []
    folder, name = os.path.split(slice_file[:-3])
    for rel in paths:
        if rel == slice_file or is_test(rel):
            continue
        tree = parse(rel)
        sibling = {name} if name != "__init__" and os.path.dirname(rel) == folder else set()
        if tree is None:
            gaps.append(("CALLER", f"`{rel}` cannot be parsed: whether it imports the slice is unknown"))
        elif (mods | sibling) & imported(rel, tree):
            found.append(rel)
    return sorted(found), gaps
