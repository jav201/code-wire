"""extract_stage.py: runs the Code-Wire extractor on HEAD in a throwaway clone and leaves its report in {run}/extract (rule R6).

  extract_stage.py --stage C|A --codewire <folder of codewire_extract.py> --run <relative run folder>

Exit 0 no gap, 1 gaps, 2 usage. The cwd is the repository root. The hand-over judges HEAD: a change outside the run folder that
is not committed is a gap and no clone is made. The extractor exits 1 on drift: that is counted, never a gap.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

TOOLS = ("codewire_marks.py", "codewire_extract.py")
LAST = re.compile(r"^marks=(\d+) graph_nodes=(\d+) calls=(\d+) findings=(\d+) parse_failures=(\d+)$")
LISTS = ("marks", "graph_nodes", "calls", "findings", "parse_failures")
STALE = ("extract.json", "diff-report.md")
RUN_NAMES = ("scope.md", "graph.md", "graph-after.md", "report.md", "extract", "extract/extract.json", "extract/diff-report.md")


def usage(message):
    print(f"usage: {message}", file=sys.stderr)
    sys.exit(2)


def run_git(*args):
    return subprocess.run(["git", *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=120)


def check_run(run):
    parts = run.split("/")
    if os.path.isabs(run) or "\\" in run or "" in parts or ".." in parts or "." in parts:
        usage(f"--run must be a relative path of plain parts: {run!r}")
    here = ""
    for part in parts:
        here = os.path.join(here, part)
        if os.path.islink(here):
            usage(f"--run goes through a symbolic link: {here}")
    if not os.path.isdir(run):
        usage(f"--run is not a folder: {run}")
    for name in RUN_NAMES:
        if os.path.islink(os.path.join(run, name)):
            usage(f"{name} is a link")


def check_repo():
    try:
        p = run_git("rev-parse", "--is-inside-work-tree")
    except (OSError, subprocess.SubprocessError):
        usage("git is not usable here")
    if p.returncode != 0 or p.stdout.strip() != b"true":
        usage("the cwd is not a git work tree")
    return run_git("rev-parse", "--show-prefix").stdout.decode("utf-8", "replace").strip()


def finish(name, counts, gaps):
    for gap in gaps:
        print(f"GAP  {gap}")
    print("COUNTS " + json.dumps(counts))
    shown = " · ".join(f"{k} {v}" for k, v in counts.items())
    print(f"{name}: {shown} · {len(gaps)} gap(s) · {'FAIL' if gaps else 'PASS'}")
    return 1 if gaps else 0


def head_lines(text, n=20):
    return " / ".join(text.strip().splitlines()[:n]) or "(no output)"


def uncommitted(prefix, run):
    """Paths git lists as changed or untracked outside the run folder."""
    p = run_git("status", "--porcelain", "-z", "--untracked-files=all")
    if p.returncode != 0:
        return ["git status failed"]
    entries, bad, i = p.stdout.split(b"\0"), [], 0
    inside = (prefix + run).rstrip("/") + "/"
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        paths = [entry[3:]] + ([entries[i]] if entry[:1] in b"RC" and i < len(entries) else [])
        i += 1 if len(paths) == 2 else 0
        for raw in paths:
            try:
                path = raw.decode("utf-8")
            except UnicodeDecodeError:
                bad.append("git printed a path this check cannot read")
                continue
            if not path.startswith(inside):
                bad.append(f"uncommitted change outside the run folder: {path}")
    return bad


def clean_stale(run):
    for name in STALE:
        path = os.path.join(run, "extract", name)
        if os.path.isfile(path):
            os.remove(path)


def graph_args(run, stage):
    names = ["graph.md"] + (["graph-after.md"] if stage == "C" else [])
    return [a for n in names for a in ("--graph", os.path.abspath(os.path.join(run, n)))]


def run_tool(codewire, tool, args, timeout):
    cmd = [sys.executable, "-I", "-B", os.path.join(codewire, tool), *args]
    try:
        p = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, f"{tool} timed out after {timeout} s"
    except OSError as e:
        return None, f"{tool} could not start: {type(e).__name__}"
    return p, ""


def read_extract(path, last):
    """-> (drift, gaps) from extract.json and the extractor's last stdout line."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return 0, [f"the extractor wrote no readable {os.path.basename(path)}"]
    ok = isinstance(data, dict) and all(isinstance(data.get(k), list) for k in LISTS) and isinstance(data.get("top_level_sites"), dict)
    if not ok:
        return 0, ["extract.json has a shape this check does not know"]
    gaps = []
    if [len(data[k]) for k in LISTS] != [int(x) for x in last.groups()]:
        gaps.append("the extractor's last line and extract.json disagree")
    if data["parse_failures"]:
        gaps.append(f"{len(data['parse_failures'])} file(s) did not parse in the clone")
    if not data["graph_nodes"]:
        gaps.append("the graphs hold 0 nodes: nothing to inspect")
    drift = sum(1 for f in data["findings"] if isinstance(f, dict) and not str(f.get("kind", "")).startswith("info_"))
    return drift, gaps


def in_clone(codewire, run, stage, repo_root, sha):
    """Clone, mark, extract. -> (drift, gaps)."""
    with tempfile.TemporaryDirectory(prefix="cw-extract-") as tmp:
        clone = os.path.join(tmp, "clone")
        for cmd in (["clone", "-q", "--no-hardlinks", repo_root, clone], ["-C", clone, "checkout", "-q", "--detach", sha]):
            p = run_git(*cmd)
            if p.returncode != 0:
                return 0, ["could not clone HEAD: " + head_lines(p.stderr.decode("utf-8", "replace"))]
        graphs = graph_args(run, stage)
        p, why = run_tool(codewire, "codewire_marks.py", ["--repo", clone, "--layered", *graphs], 120)
        if p is None or p.returncode != 0:
            return 0, [why or "codewire_marks.py failed: " + head_lines(p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace"))]
        out = os.path.abspath(os.path.join(run, "extract"))
        p, why = run_tool(codewire, "codewire_extract.py", ["--repo", clone, "--layered", *graphs, "--out", out], 300)
        if p is None:
            return 0, [why]
        text = p.stdout.decode("utf-8", "replace")
        if p.returncode not in (0, 1):
            return 0, [f"the extractor exited {p.returncode}: " + head_lines(text + p.stderr.decode("utf-8", "replace"))]
        last = LAST.match(text.strip().splitlines()[-1]) if text.strip() else None
        if not last:
            return 0, ["the extractor printed a line this check cannot read"]
        return read_extract(os.path.join(out, "extract.json"), last)


def inputs_gaps(run, stage):
    names = ["graph.md"] + (["graph-after.md"] if stage == "C" else [])
    return [f"{run}/{n} is missing (nothing to inspect)" for n in names if not os.path.isfile(os.path.join(run, n))]


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="extract_stage.py", description=__doc__.splitlines()[0])
    ap.add_argument("--stage", required=True, choices=("C", "A"))
    ap.add_argument("--codewire", required=True)
    ap.add_argument("--run", required=True)
    args = ap.parse_args(argv)
    check_run(args.run)
    missing = [t for t in TOOLS if not os.path.isfile(os.path.join(args.codewire, t))]
    if missing:
        usage(f"--codewire holds no {missing[0]}")
    prefix = check_repo()
    clean_stale(args.run)
    gaps = inputs_gaps(args.run, args.stage) + uncommitted(prefix, args.run)
    if gaps:
        return finish("extract_stage", {"drift": 0}, gaps)
    root = run_git("rev-parse", "--show-toplevel").stdout.decode("utf-8", "replace").strip()
    sha = run_git("rev-parse", "HEAD").stdout.decode("utf-8", "replace").strip()
    drift, gaps = in_clone(os.path.abspath(args.codewire), args.run, args.stage, root, sha)
    return finish("extract_stage", {"drift": drift}, gaps)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
