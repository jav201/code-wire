"""scope_check.py: R1, the slice in `<run>/scope.md` plus the files that call into its defs span more than one file with code.

  scope_check.py --codewire <folder of codewire_extract.py> --run <run folder, relative>

Input: exactly one line `## Slice`; under it only blank lines and `- `path`` lines (a .py file or a folder).
Exit 0 pass, 1 gaps, 2 usage. This module also holds what the sibling checks share: Usage, git, check_*, emit.
"""
import argparse
import ast
import importlib
import json
import os
import re
import subprocess
import sys

ENTRY = re.compile(r"^- `([^`]+)`$")
cw = None
RUN_NAMES = ("scope.md", "graph.md", "graph-after.md", "report.md", "extract", "extract/extract.json", "extract/diff-report.md")


class Usage(Exception):
    pass


class NoSlice(Exception):
    pass


def git(args, timeout=120):
    """-> (returncode, stdout bytes, stderr bytes); returncode -1 on a timeout; no git on PATH is a usage error."""
    try:
        p = subprocess.run(["git", *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except FileNotFoundError:
        raise Usage("git is not on PATH")
    except subprocess.TimeoutExpired:
        return -1, b"", f"git {args[0]} timed out after {timeout} s".encode()
    except OSError as e:
        raise Usage(f"git cannot start: {e.strerror}")
    return p.returncode, p.stdout, p.stderr


def check_repo():
    rc, out, _ = git(["rev-parse", "--is-inside-work-tree", "--show-cdup"])
    lines = out.decode("utf-8", "replace").split("\n")
    if rc != 0 or lines[0] != "true" or lines[1:2] != [""]:
        raise Usage("run from the top folder of a git work tree")


def check_run(run):
    parts = run.split("/")
    if os.path.isabs(run) or "\\" in run or any(p in ("", ".", "..") for p in parts):
        raise Usage("--run must be a relative folder: no .., empty part, backslash or absolute path")
    here = ""
    for p in parts:
        here = os.path.join(here, p)
        if os.path.islink(here):
            raise Usage("--run goes through a symbolic link")
    if not os.path.isdir(here):
        raise Usage("--run is not a folder")
    for name in RUN_NAMES:
        if os.path.islink(os.path.join(run, name)):
            raise Usage(f"{name} is a link")


def check_base(base):
    if base.startswith("-"):
        raise Usage("--base is not a commit")
    rc, out, _ = git(["rev-parse", "--verify", "--quiet", base + "^{commit}"])
    if rc != 0:
        raise Usage("--base is not a commit")
    sha = out.decode("ascii", "replace").strip()
    if git(["merge-base", "--is-ancestor", sha, "HEAD"])[0] != 0:
        raise Usage("base is not an ancestor of HEAD")
    return sha


def load_tools(folder, names):
    """Put the Code-Wire tool folder on sys.path and import `names`; a missing file is a usage error."""
    folder = os.path.abspath(folder)
    for n in names:
        if not os.path.isfile(os.path.join(folder, n + ".py")):
            raise Usage(f"--codewire has no {n}.py")
    sys.dont_write_bytecode = True
    sys.path.insert(0, folder)
    try:
        mods = {n: importlib.import_module(n) for n in names}
    except Exception as e:  # a tool of another version may fail in any way
        raise Usage(f"--codewire: cannot import a tool ({type(e).__name__})")
    global cw
    cw = mods.get("codewire_extract", cw)
    return mods


def emit(script, gaps, counts):
    """gaps: [(TAG, message)]. Prints the gap lines, COUNTS and the summary line; returns the exit code."""
    for tag, msg in gaps:
        print(f"{tag}  {' '.join(str(msg).split())[:300]}")
    print("COUNTS " + json.dumps(counts))
    shown = " · ".join(f"{k} {v}" for k, v in counts.items())
    print(f"{script}: {shown} · {len(gaps)} gap(s) · {'FAIL' if gaps else 'PASS'}")
    return 1 if gaps else 0


def read_slice(run):
    """-> ([(line number, path)], gaps). Raises NoSlice when no slice is declared."""
    path = os.path.join(run, "scope.md")
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        raise NoSlice(f"no slice declared in {path}")
    heads = [i for i, line in enumerate(lines) if line.rstrip() == "## Slice"]
    if not heads:
        raise NoSlice(f"no slice declared in {path}")
    entries, gaps = [], []
    if len(heads) > 1:
        gaps.append(("SLICE", f"line {heads[1] + 1}: `## Slice` a second time"))
    for i in range(heads[0] + 1, len(lines)):
        line = lines[i].rstrip()
        if line.startswith("#"):
            break
        m = ENTRY.match(line)
        if m:
            entries.append((i + 1, m.group(1)))
        elif line.strip():
            gaps.append(("SLICE", f"line {i + 1}: not a slice entry"))
    if not entries and not gaps:
        raise NoSlice(f"no slice declared in {path}")
    return entries, gaps


def entry_fault(entry):
    """The reason an entry cannot be used as a path, or None."""
    parts = entry.split("/")
    if entry.startswith("/") or "\\" in entry or any(p in ("", ".", "..") for p in parts):
        return "is not a relative path without .., empty parts or backslash"
    if any(c in entry for c in "*?["):
        return "holds a glob character"
    here = ""
    for p in parts:
        here = os.path.join(here, p)
        if os.path.islink(here):
            return "goes through a symbolic link"
    if not os.path.exists(entry):
        return "does not exist"
    if os.path.isfile(entry) and not entry.endswith(".py"):
        return "is not a .py file or a folder"
    if not os.path.isfile(entry) and not os.path.isdir(entry):
        return "is not a .py file or a folder"
    return None


def folder_files(folder):
    out = []
    for root, dirs, names in os.walk(folder, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in cw.SKIP_DIRS and not os.path.islink(os.path.join(root, d)))
        for n in sorted(names):
            p = os.path.join(root, n)
            if n.endswith(".py") and not os.path.islink(p):
                out.append(p.replace(os.sep, "/"))
    return out


def counted(path):
    return "tests" not in path.split("/")


def entry_files(entry):
    """-> (files to count, fault or None)."""
    if os.path.isfile(entry):
        return ([entry], None) if counted(entry) else ([], "is a test file: tests are not counted")
    files = [p for p in folder_files(entry) if counted(p)]
    return (files, None) if files else ([], "holds no counted file")


def file_defs(path):
    """-> (qualnames of the defs, fault or None); a def inside another def is not counted."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            tree = ast.parse(f.read())
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
        return [], "cannot be parsed"
    return [q for q, _, _ in cw.defs_with_qualnames(tree) if "<locals>" not in q], None


def gather(entries):
    """-> ({file: [qualnames]} for the files that hold a def, gaps)."""
    found, gaps, seen = {}, [], set()
    for number, entry in entries:
        fault = "is listed twice" if entry in seen else entry_fault(entry)
        seen.add(entry)
        files, fault = ([], fault) if fault else entry_files(entry)
        if fault:
            gaps.append(("SLICE", f"line {number}: `{entry}` {fault}"))
        for p in files:
            qualnames, fault = file_defs(p)
            if fault:
                gaps.append(("SLICE", f"line {number}: `{p}` {fault}"))
            elif qualnames:
                found[p] = qualnames
    return found, gaps


def scan(run):
    entries, gaps = read_slice(run)
    found, more = gather(entries)
    gaps += more
    if not gaps and not found:
        gaps.append(("SLICE", "the slice holds no function: nothing to inspect"))
    return found, gaps


def slice_defs(run):
    """-> ([(file, qualname)] of every def of the slice, gaps). Needs load_tools to have run. For A of example_check."""
    try:
        found, gaps = scan(run)
    except NoSlice as e:
        return [], [("SLICE", str(e))]
    return [(p, q) for p, qs in found.items() for q in qs], gaps


def repo_files():
    """-> ({file: (lines, tree)}, gaps). The closed set searched for callers: every .py file under the top folder of the work
    tree, walked as a slice folder is (the extractor's SKIP_DIRS and links skipped, no `tests` part). Unparsed is a gap."""
    parsed, gaps = {}, []
    for p in folder_files("."):
        rel = os.path.normpath(p).replace(os.sep, "/")
        if not counted(rel):
            continue
        try:
            with open(rel, encoding="utf-8-sig") as f:
                parsed[rel] = ([], ast.parse(f.read()))
        except (OSError, UnicodeDecodeError, SyntaxError, ValueError):
            gaps.append(("CALLER", f"`{rel}` cannot be parsed: whether it calls into the slice is unknown"))
    return parsed, gaps


def outside_callers(slice_file):
    """-> (files other than `slice_file` whose def or module body calls a def of it, gaps), by the extractor's by-name
    `resolve`; a def read as a value counts as a call, as the extractor counts it."""
    parsed, gaps = repo_files()
    defs, top_funcs, classes = cw.index_defs(parsed)
    scopes = list(defs.values()) + [{"file": f, "qual": "<module>", "fn": t, "cls": None} for f, (_, t) in parsed.items()]
    callers = set()
    for info in scopes:
        if info["file"] == slice_file:
            continue
        calls = list(cw.own_calls(info["fn"]))
        targets = [t for c in calls for t in cw.resolve(c, info, top_funcs, classes, {}, defs)]
        if not isinstance(info["fn"], ast.Module):
            targets += [t for r in cw.own_refs(info["fn"], calls) for t in top_funcs.get(r.id, [])]
        if any(t.startswith(slice_file + "::") for t in targets):
            callers.add(info["file"])
    return sorted(callers), gaps


def rule_r1(found, counts):
    """R1: small = one file holds code and no other file calls into its defs. -> gaps; adds `callers` to counts when searched."""
    if len(found) != 1:
        return []
    callers, gaps = outside_callers(next(iter(found)))
    counts["callers"] = len(callers)
    if callers:
        print("INFO callers outside the slice (read them in C or A): " + ", ".join(callers))
    elif not gaps:
        gaps.append(("SMALL", "small: one file holds code and no other file calls into it; the method is not used (R1)"))
    return gaps


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="scope_check.py", allow_abbrev=False)
    ap.add_argument("--codewire", required=True)
    ap.add_argument("--run", required=True)
    a = ap.parse_args(argv)
    try:
        check_repo()
        check_run(a.run)
        load_tools(a.codewire, ["codewire_extract"])
        if not all(hasattr(cw, n) for n in ("index_defs", "own_calls", "own_refs", "resolve")):
            raise Usage("--codewire: the extractor has no by-name call reader (index_defs, own_calls, own_refs, resolve)")
        found, gaps = scan(a.run)
    except (Usage, NoSlice) as e:
        print(f"scope_check: {e}", file=sys.stderr)
        return 2
    counts = {"files": len(found), "defs": sum(len(v) for v in found.values())}
    if not gaps:
        gaps = rule_r1(found, counts)
    return emit("scope_check", gaps, counts)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
