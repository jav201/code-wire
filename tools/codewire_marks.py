"""Code-Wire generated marks (decision D3): write the `# node:` marks from the graph text into a
throwaway worktree, so the text stays the only source (C14) and nothing has to be rebased when the
code moves.

For every node, the def named by the node (qualname, or the qualname after a module prefix: `home.draw`
in `views/home.py`) in its `module:` file gets
`# node: <name>  [<req>, ...]` on the line above it (above its decorators, same indentation),
exactly what `codewire_extract.extract_marks` reads. A node whose file or def is gone is reported,
not guessed: in a snapshot that is "node without code"; so is a second node on a def that has a
mark (a renamed node that an earlier graph still has). Before writing, the marks of the previous
run are removed with `git checkout` on the touched files; if the worktree has any change that is not
an added mark line, nothing is touched (DirtyWorktree).

    python codewire_marks.py --repo <worktree> --graph G1.md [--graph G2.md] [--layered] [--out marks.json]
"""
import argparse
import ast
import json
import os
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path, PurePosixPath, PureWindowsPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import codewire_extract as cw  # noqa: E402


class DirtyWorktree(RuntimeError):
    pass


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout


def clear_previous_marks(repo):
    """Revert the files changed by an earlier run; refuse if anything else changed."""
    changed = [l for l in git(repo, "diff", "--name-only").splitlines() if l.strip()]
    if not changed:
        return
    for line in git(repo, "diff", "-U0").splitlines():
        if line.startswith(("+++", "---")):
            continue
        if line.startswith("-") or (line.startswith("+") and not cw.MARK_RE.match(line[1:])):
            raise DirtyWorktree(f"worktree has changes other than marks: {line[:80]!r}")
    git(repo, "checkout", "--", *changed)


def mark_line(node, indent):
    reqs = node["reqs"]
    return " " * indent + f"# node: {node['name']}" + ("" if reqs is None else f"  [{', '.join(reqs)}]")


def _resolve_repo_path(root, rel):
    """Resolve rel inside root before touching the filesystem, or return None if outside root."""
    if not rel or "\\" in rel or "\x00" in rel:
        return None
    posix = PurePosixPath(rel)
    win = PureWindowsPath(rel)
    if posix.is_absolute() or ".." in posix.parts or win.is_absolute() or bool(win.drive):
        return None
    try:
        target = (root / posix).resolve()
    except (OSError, ValueError, RuntimeError):
        return None
    if not target.is_relative_to(root):
        return None
    return target


def _write_bytes_atomic(path, data):
    """Write data to a sibling temp file and atomically replace path so hard links stay intact."""
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".cwmark-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def emit(repo, nodes, check_clean=True):
    """Write the marks into repo; return (placed, missing)."""
    repo = Path(repo)
    if check_clean:
        clear_previous_marks(repo)
    root = repo.resolve()
    by_target, missing = defaultdict(list), []
    for idx, n in enumerate(nodes):
        rel = n["module"]
        if not rel:
            missing.append({"name": n["name"], "module": rel, "why": "no file"})
            continue
        target = _resolve_repo_path(root, rel)
        if target is None:
            missing.append({"name": n["name"], "module": rel, "why": "path outside repo"})
            continue
        if not target.is_file():
            missing.append({"name": n["name"], "module": rel, "why": "no file"})
            continue
        by_target[target].append((idx, n))
    placed = []
    for path, indexed_nodes in by_target.items():
        canon_rel = path.relative_to(root).as_posix()
        try:
            raw = path.read_bytes().decode("utf-8")
            tree = ast.parse(raw)
        except (SyntaxError, UnicodeDecodeError, ValueError, OSError):
            for _, n in indexed_nodes:
                missing.append({"name": n["name"], "module": n["module"], "why": "parse error"})
            continue
        nl = "\r\n" if "\r\n" in raw else "\n"
        lines = cw._split_py_lines(raw, keepends=True)
        defs = {q: fn for q, fn, _ in cw.defs_with_qualnames(tree)}
        inserts, bound = [], {}
        for idx, n in indexed_nodes:
            fn = defs.get(n["name"])
            if fn is None and (short := cw.drop_module_prefix(n["name"], n["module"])):
                fn = defs.get(short)
            if fn is None:
                missing.append({"name": n["name"], "module": n["module"], "why": "no def"})
                continue
            if id(fn) in bound:
                missing.append({"name": n["name"], "module": n["module"], "why": f"same def as `{bound[id(fn)]}`"})
                continue
            bound[id(fn)] = n["name"]
            first = min([fn.lineno] + [d.lineno for d in fn.decorator_list])
            inserts.append((first, mark_line(n, fn.col_offset) + nl, n["name"], idx))
        if inserts:
            for first, text, _, _ in sorted(inserts, key=lambda item: item[0], reverse=True):
                lines.insert(first - 1, text)
            _write_bytes_atomic(path, "".join(lines).encode("utf-8"))
        for i, (first, _, name, idx) in enumerate(sorted(inserts, key=lambda item: item[0])):
            placed.append((idx, {"name": name, "file": canon_rel, "line": first + i}))
    placed.sort(key=lambda item: item[0])
    return [entry for _, entry in placed], missing


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--graph", required=True, type=Path, action="append")
    ap.add_argument("--layered", action="store_true",
                    help="the graphs are successive increments: a node replaces the one of its module and name from an earlier graph")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    replaced = []
    nodes, _, _, conflicts = cw.load_graphs([g.read_text(encoding="utf-8") for g in a.graph], a.layered, replaced)
    placed, missing = emit(a.repo, nodes)
    if a.out:
        a.out.write_text(json.dumps({"placed": placed, "missing": missing, "conflicts": conflicts, "replaced": replaced}, indent=1), encoding="utf-8")
    print(f"{len(placed)} marks written, {len(missing)} nodes without code" + (f", conflicts {conflicts}" if conflicts else "")
          + (f", {len(replaced)} nodes replaced by a later graph: {', '.join(replaced)}" if replaced else ""))
    for m in missing:
        print(f"  missing: {m['name']} ({m['module']}): {m['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
