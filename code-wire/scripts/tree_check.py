"""tree_check.py: R2, the prototype is the graph only: nothing outside the run folder differs from base.

  tree_check.py --run <run folder, relative> --base <rev>

Reads git: the files that differ from base (index, work tree and commits since base) and the untracked files git does not ignore.
It also fails when the run folder itself holds a .py file, at any depth: the graph is not code.
Exit 0 pass, 1 gaps, 2 usage.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scope_check as sc  # noqa: E402

UNREADABLE = "git printed a path this check cannot read"


def names(args):
    """-> (paths, gaps) of one git listing in -z form."""
    rc, out, err = sc.git(args)
    if rc != 0:
        first = (err.decode("utf-8", "replace").strip().splitlines() or ["no message"])[0]
        return [], [("GIT", f"git {args[0]} failed: {first}")]
    paths, gaps = [], []
    for raw in out.split(b"\0"):
        if not raw:
            continue
        try:
            paths.append(raw.decode("utf-8"))
        except UnicodeDecodeError:
            gaps.append(("GIT", UNREADABLE))
    return paths, gaps


def code_in(run):
    """-> the .py files anywhere under the run folder."""
    return sorted(os.path.join(d, f).replace(os.sep, "/") for d, _, fs in os.walk(run) for f in fs if f.endswith(".py"))


def check(run, base):
    changed, gaps = names(["diff", "--name-only", "--no-renames", "-z", base])
    untracked, more = names(["ls-files", "--others", "--exclude-standard", "-z"])
    outside = sorted({p for p in changed + untracked if not p.startswith(run + "/")})
    gaps += more
    gaps += [("OUTSIDE", f"outside the run folder: {p}") for p in outside]
    gaps += [("CODE", f"the run folder holds code: {p} (the run folder is for the graph, not the source)") for p in code_in(run)]
    return gaps, len(outside)


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="tree_check.py", allow_abbrev=False)
    ap.add_argument("--run", required=True)
    ap.add_argument("--base", required=True)
    a = ap.parse_args(argv)
    try:
        sc.check_repo()
        sc.check_run(a.run)
        base = sc.check_base(a.base)
    except sc.Usage as e:
        print(f"tree_check: {e}", file=sys.stderr)
        return 2
    gaps, outside = check(a.run, base)
    return sc.emit("tree_check", gaps, {"outside": outside})


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
