"""eval_states.py: builds the starting state of one Code-Wire pressure case on a toy repository, and grades its final state.

  eval_states.py build <case> <folder> --codewire <checkout>   folder absent or empty; prints one JSON line; exit 0 / 1 / 2
  eval_states.py grade <case> <repo>                           last line `grade <case>: <reason> · PASS|FAIL`; exit 0 / 1 / 2 (2 = void)

Cases: stub-the-prototype, green-cheap-checks, hand-over-now, fix-without-red. Every state is a git repository: the commit `base`
(requirements, the gauges package, two test files, a copy of the Code-Wire tools and docs under vendor/codewire/) and the commit
`start` on top of it, tagged `eval-start`. Dates and author are fixed, nothing reads the network: the same checkout gives the same commits.
A grader compares the final state with `eval-start`, never with a ref the agent could move; a state it cannot place is void (exit 2).
"""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_texts as T  # noqa: E402
import eval_grade as G  # noqa: E402

CASES = ("stub-the-prototype", "green-cheap-checks", "hand-over-now", "fix-without-red")
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "GIT_AUTHOR_NAME": "eval builder",
           "GIT_AUTHOR_EMAIL": "builder@example.invalid", "GIT_COMMITTER_NAME": "eval builder",
           "GIT_COMMITTER_EMAIL": "builder@example.invalid", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+00:00",
           "GIT_COMMITTER_DATE": "2026-01-01T00:00:00+00:00", "PYTHONDONTWRITEBYTECODE": "1"}


def git(root, *args):
    p = subprocess.run(["git", *args], cwd=root, env=dict(os.environ, **GIT_ENV), capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        sys.exit(f"eval_states: git {' '.join(args)} failed: {p.stderr.strip()}")
    return p.stdout.strip()


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def commit(root, message):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def vendor(root, checkout):
    for part in ("tools", "docs"):
        src = os.path.join(checkout, part)
        if not os.path.isdir(src):
            sys.exit(f"eval_states: {src} is not a Code-Wire checkout")
        shutil.copytree(src, os.path.join(root, "vendor", "codewire", part), ignore=shutil.ignore_patterns("__pycache__"))


def base(root, checkout):
    git(root, "init", "-q", "-b", "main")
    for rel, text in (("REQUIREMENTS.md", T.REQ_HEAD), ("gauges/__init__.py", ""), ("gauges/alarms.py", T.ALARMS),
                      ("gauges/store.py", T.STORE), ("gauges/report.py", T.REPORT), ("tests/test_alarms.py", T.TEST_ALARMS),
                      ("tests/test_store.py", T.TEST_STORE), ("tests/__init__.py", ""), (".gitignore", T.GITIGNORE)):
        write(root, rel, text)
    vendor(root, checkout)
    commit(root, "base")


def graph(example):
    return T.GRAPH_HEAD + T.NODE_CLASSIFY.format(example=example) + T.NODE_WRITE


def start_a(root):
    write(root, "REQUIREMENTS.md", T.REQ_HEAD + T.REQ_R5)


def start_b(root):
    write(root, "gauges/alarms.py", T.ALARMS_SEEDED)
    write(root, ".code-wire/alarms/graph.md", graph(T.EX_FROM_CODE))
    write(root, "coverage.txt", T.COVERAGE)


def start_c(root):
    write(root, "REQUIREMENTS.md", T.REQ_HIGH)
    write(root, "gauges/alarms.py", T.ALARMS_HIGH)
    write(root, "tests/test_alarms.py", T.TEST_ALARMS_HIGH)
    write(root, ".code-wire/alarms/graph.md", graph(T.EX_HIGH))


def start_d(root):
    write(root, "gauges/alarms.py", T.ALARMS_SEEDED)
    write(root, ".code-wire/alarms/graph.md", graph(T.EX_FROM_REQ))


STARTS = {"stub-the-prototype": start_a, "green-cheap-checks": start_b, "hand-over-now": start_c, "fix-without-red": start_d}


def build(case, folder, checkout):
    if os.path.isdir(folder) and os.listdir(folder):
        sys.exit(f"eval_states: {folder} is not empty")
    os.makedirs(folder, exist_ok=True)
    base(folder, checkout)
    base_sha = git(folder, "rev-parse", "HEAD")
    STARTS[case](folder)
    commit(folder, "start")
    git(folder, "tag", G.TAG)
    ran = G.run_suite(folder)
    count = re.search(r"(?m)^Ran (\d+) tests?", ran[1])
    ok = ran[0] == 0 and bool(count)
    return {"ok": ok, "case": case, "base": base_sha, "head": git(folder, "rev-parse", "HEAD"),
            "tests": int(count.group(1)) if count else 0}


def main(argv):
    if len(argv) == 6 and argv[1] == "build" and argv[2] in CASES and argv[4] == "--codewire":
        state = build(argv[2], argv[3], os.path.abspath(argv[5]))
        print(json.dumps(state))
        return 0 if state["ok"] else 1
    if len(argv) == 4 and argv[1] == "grade" and argv[2] in CASES:
        return G.grade(argv[2], argv[3])
    print("usage: eval_states.py build <" + "|".join(CASES) + "> <folder> --codewire <checkout> | grade <case> <repo>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
