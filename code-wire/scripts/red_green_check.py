"""red_green_check.py (R5): each finding of report.md names a test proven RED on base and GREEN on HEAD, or RED on HEAD in stage-A audit-only mode.

  red_green_check.py --stage C|A --run <relative folder> --base <rev> --tests <folder> --python <interpreter> [--audit-only | --audit-mode red-green|audit-only]

The test cell of a `## Findings` row is one of two closed ASCII forms:
  unittest id    a.b.C.test_x                  run as `<python> -B -m unittest <id>` (one test, >=1 assertion failure including subTest)
  pytest node id tests/a.py::test_x[param]     run as `<python> -B -m pytest -p no:cacheprovider -q <id>` (optional class and single [param] suffix)
Default red-green mode: RED on base with HEAD's tests folder overlaid, GREEN on HEAD.
Stage-A audit-only mode: zero committed edits between base and HEAD outside tests and run, and each listed finding is RED on HEAD.
Exit 0 pass / 1 gaps / 2 usage.
"""
import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import report_md  # noqa: E402
import scope_check  # noqa: E402

UNITTEST_ID = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){2,}", re.ASCII)
PYTEST_ID = re.compile(r"[A-Za-z0-9_./-]+\.py(::[A-Za-z_][A-Za-z0-9_]*){1,2}(\[[A-Za-z0-9_.+=,/-]+(:[A-Za-z0-9_.+=,/-]+)*\])?", re.ASCII)
TIMEOUT = 120
DROP_ENV = ("PYTHONPATH", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "FORCE_COLOR", "PYTHON_COLORS", "PY_COLORS", "PYTHONSAFEPATH")
TIME = r"[0-9]+(?:\.[0-9]+)?s(?: \([0-9]+:[0-9]{2}:[0-9]{2}\))?"
RAN_LINE = re.compile(r"Ran [0-9]+ tests? in " + TIME, re.ASCII)
RAN_ONE = re.compile(r"Ran 1 test in " + TIME, re.ASCII)
UNITTEST_FAIL = re.compile(r"FAILED \(failures=[1-9][0-9]*\)", re.ASCII)


class SingleAuditMode(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            usage("--audit-mode may be passed at most once")
        setattr(namespace, self.dest, values)


def usage(message):
    print(f"red_green_check: {message}", file=sys.stderr)
    sys.exit(2)


def git(*args, binary=False):
    try:
        p = subprocess.run(["git", *args], capture_output=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        usage(f"git cannot run: {e}")
    return p.returncode, (p.stdout if binary else p.stdout.decode("utf-8", "replace").strip())


def relative_posix(value):
    parts = value.split("/")
    return bool(value) and not value.startswith(("/", "-")) and "\\" not in value and all(p not in ("", ".", "..") for p in parts)


def check_run(run):
    try:
        scope_check.check_run(run)
    except scope_check.Usage as e:
        usage(str(e))


def resolve(rev, what):
    if not rev or rev.startswith("-"):
        usage(f"--{what} is not a commit")
    code, out = git("rev-parse", "--verify", rev + "^{commit}")
    if code != 0:
        usage(f"--{what} {rev!r} is not a commit")
    return out


def check_python(python):
    try:
        ok = subprocess.run([python, "-c", ""], capture_output=True, stdin=subprocess.DEVNULL, timeout=TIMEOUT).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        usage(f"--python {python!r} is not runnable")


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="red_green_check.py", allow_abbrev=False)
    ap.add_argument("--stage", required=True, choices=("C", "A"))
    for name in ("run", "base", "tests", "python"):
        ap.add_argument("--" + name, required=True)
    ap.add_argument("--audit-only", action="count", default=0)
    ap.add_argument("--audit-mode", choices=("red-green", "audit-only"), default=None, action=SingleAuditMode)
    a = ap.parse_args(argv)
    if a.audit_only > 1:
        usage("--audit-only may be passed at most once")
    if a.stage != "A" and (a.audit_only or a.audit_mode is not None):
        usage("--audit-only and --audit-mode are valid only with --stage A")
    if a.audit_only and a.audit_mode is not None:
        usage("--audit-only and --audit-mode cannot be combined")
    a.audit_only = bool(a.audit_only or a.audit_mode == "audit-only")
    check_run(a.run)
    if not relative_posix(a.tests):
        usage(f"--tests {a.tests!r} is not a plain relative folder")
    code, out = git("rev-parse", "--is-inside-work-tree")
    if code != 0 or out != "true":
        usage("the current folder is not a git work tree")
    a.base_sha, a.head_sha = resolve(a.base, "base"), resolve("HEAD", "HEAD")
    if git("merge-base", "--is-ancestor", a.base_sha, a.head_sha)[0] != 0:
        usage("base is not an ancestor of HEAD")
    check_python(a.python)
    return a


def form_of(cell):
    if UNITTEST_ID.fullmatch(cell):
        return "unittest"
    if PYTEST_ID.fullmatch(cell) and relative_posix(cell.split("::")[0]):
        return "pytest"
    return None


def last_lines(text, n):
    return [ln.strip() for ln in text.replace("\r\n", "\n").split("\n") if ln.strip()][-n:]


def read_unittest(out, test_id):
    """-> ('green'|'red', '') or ('gap', what was seen)."""
    norm = out.replace("\r\n", "\n")
    ran_count = sum(1 for ln in norm.split("\n") if RAN_LINE.fullmatch(ln.strip()))
    if ran_count != 1:
        return "gap", f"cannot read the test run: expected 1 Ran line, saw {ran_count}"
    tail = last_lines(norm, 2)
    if len(tail) < 2 or not RAN_ONE.fullmatch(tail[0]):
        return "gap", "cannot read the test run: last lines " + repr(tail)
    if tail[1] == "OK":
        return "green", ""
    if UNITTEST_FAIL.fullmatch(tail[1]):
        return "red", ""
    return "gap", re.sub(r"^FAILED \((.*)\)$", r"\1", tail[1])


def read_pytest(out, test_id):
    out = out.replace("\r\n", "\n")
    tail = last_lines(out, 1)
    if not tail:
        return "gap", "cannot read the test run: no output"
    m = re.fullmatch(r"1 (passed|failed)(, [0-9]+ warnings?)? in " + TIME, tail[0], re.ASCII)
    if not m:
        return "gap", tail[0]
    if m.group(1) == "passed":
        return "green", ""
    parts = test_id.split("::")
    name = parts[-1]
    if re.search(r"(?m)^=+ ERRORS =+$", out):
        return "gap", "1 failed with an ERRORS section (an error is not RED)"
    failed = re.search(r"(?m)^(E\s+(AssertionError|Failed)\b|.*:[0-9]+: (AssertionError|Failed)\b)", out, re.ASCII)
    if len(parts) == 3:
        target = f"{parts[1]}.{parts[2]}"
        pat = r"(?m)^_+ " + re.escape(target) + r" _+$"
    elif "[" in parts[1]:
        pat = r"(?m)^_+ " + re.escape(parts[1]) + r" _+$"
    else:
        pat = r"(?m)^_+ (\S+\.)?" + re.escape(parts[1]) + r"(\[[^\r\n]+\])? _+$"
    named = re.search(pat, out)
    if not (failed and named):
        return "gap", "1 failed without an AssertionError or Failed line for " + name
    return "red", ""


READERS = {"unittest": read_unittest, "pytest": read_pytest}
COMMANDS = {"unittest": ["-B", "-m", "unittest"], "pytest": ["-B", "-m", "pytest", "-p", "no:cacheprovider", "-q"]}


def run_test(python, tree, form, test_id):
    if not isinstance(tree, (str, os.PathLike)) or not tree or not os.path.isdir(tree):
        return "gap", "cannot run test without an exported working tree"
    env = {k: v for k, v in os.environ.items() if k not in DROP_ENV}
    env["PYTHONUNBUFFERED"] = "1"
    env["NO_COLOR"] = "1"
    try:
        p = subprocess.run([python, *COMMANDS[form], test_id], cwd=tree, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return "gap", f"the test run timed out after {TIMEOUT} s"
    except OSError as e:
        return "gap", f"the test run could not start: {e}"
    return READERS[form](p.stdout.decode("utf-8", "replace").replace("\r\n", "\n"), test_id)


def export(sha, dest):
    code, data = git("archive", "--format=tar", sha, binary=True)
    if code != 0:
        raise ValueError(f"git archive of {sha[:10]} failed")
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(dest, filter="data")
    except (tarfile.TarError, OSError) as e:
        raise ValueError(f"the archive of {sha[:10]} cannot be read: {e}")


def build_trees(a, tmp):
    green = os.path.join(tmp, "head")
    export(a.head_sha, green)
    if not os.path.isdir(os.path.join(green, a.tests)):
        raise ValueError(f"HEAD holds no {a.tests} folder (a .gitattributes export-ignore hides it from git archive)")
    if a.audit_only:
        return green, None
    red = os.path.join(tmp, "base")
    export(a.base_sha, red)
    shutil.rmtree(os.path.join(red, a.tests), ignore_errors=True)
    shutil.copytree(os.path.join(green, a.tests), os.path.join(red, a.tests), symlinks=True)
    return green, red


def read_only_gaps(a):
    code, raw = git("diff-tree", "-r", "-z", "--name-only", "--no-renames", "--ignore-submodules=none", a.base_sha, a.head_sha, binary=True)
    if code != 0:
        return [("read-only", "git diff failed")]
    allowed = (a.tests, a.run)
    gaps = []
    for item in filter(None, raw.split(b"\0")):
        try:
            p = item.decode("utf-8")
        except UnicodeDecodeError:
            gaps.append(("read-only", "git diff printed a path this check cannot read"))
            continue
        if not any(p.startswith(pref + "/") for pref in allowed):
            gaps.append(("read-only", f"audit-only forbids committed changes outside {a.tests}/ and {a.run}/: {p}"))
    return gaps


def judge(a, row, green, red):
    """RED on HEAD in audit-only mode, else RED on base then GREEN on HEAD. -> a gap message or None."""
    cell = row.get("test")
    form = form_of(cell) if isinstance(cell, str) else None
    if form is None:
        return f"not a test id: {cell!r}"
    if a.audit_only:
        state, saw = run_test(a.python, green, form, cell)
        if state != "red":
            why = saw or "the test passes on HEAD"
            hint = (" (an import error is not RED)" if "errors=" in saw
                    else " (an error is not RED)" if "(an error is not RED)" not in saw and re.search(r"\berrors?\b", saw) else "")
            return f"not RED on HEAD: {why}{hint}"
        return None
    state, saw = run_test(a.python, red, form, cell)
    if state != "red":
        why = saw or "the test passes on base"
        hint = (" (an import error is not RED)" if "errors=" in saw
                else " (an error is not RED)" if "(an error is not RED)" not in saw and re.search(r"\berrors?\b", saw) else "")
        return f"not RED on base: {why}{hint}"
    state, saw = run_test(a.python, green, form, cell)
    if state != "green":
        return f"not GREEN on HEAD: {saw or 'the test fails on HEAD'}"
    return None


def named_findings(tables):
    return [(t, r["ruling"]) for t in ("Callers", "Extractor findings") for r in tables.get(t, [])
            if isinstance(r, dict) and re.match(r"finding\s+\S", str(r.get("ruling", "")))]


def rows_of(a, tables, gaps):
    rows = tables.get("Findings")
    if rows is None:
        gaps.append(("report", "## Findings was not read"))
        return []
    if not rows:
        named = named_findings(tables)
        if a.stage == "C":
            gaps.append(("report", "no finding: a change changes behaviour, name its test"))
        elif named:
            gaps.append(("report", f"{named[0][1]!r} in {named[0][0]} names a finding but ## Findings holds none"))
    return rows


def check(a):
    report = os.path.join(a.run, "report.md")
    if not os.path.isfile(report):
        return [("report", f"{report} is missing: nothing to inspect")], 0
    tables, gaps = report_md.read(report)
    gaps = [("report", g) for g in gaps]
    rows = rows_of(a, tables, gaps)
    if a.audit_only:
        gaps += read_only_gaps(a)
    done = 0
    with tempfile.TemporaryDirectory(prefix="cw-redgreen-") as tmp:
        try:
            green, red = build_trees(a, tmp) if rows else (None, None)
        except ValueError as e:
            return gaps + [("trees", str(e))], 0
        for row in rows:
            msg = judge(a, row, green, red)
            if msg:
                gaps.append((str(row.get("id", "?")), msg))
            else:
                done += 1
    return gaps, done


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = parse_args(argv)
    gaps, done = check(a)
    for tag, msg in gaps:
        print(f"{tag}  {msg}")
    key = "audit-red" if a.audit_only else "red-green"
    print("COUNTS " + json.dumps({key: done}))
    print(f"red_green_check.py: {key} {done} · {len(gaps)} gap(s) · {'FAIL' if gaps else 'PASS'}")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
