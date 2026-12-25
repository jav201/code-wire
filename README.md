<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="brand/code-wire-mark-dark.svg">
    <img src="brand/code-wire-mark-light.svg" alt="Code-Wire: two black boxes and the contract on the wire between them" width="140">
  </picture>
</p>

<h1 align="center">Code-Wire</h1>

<p align="center">
  <strong>Map the contract. Review 6× less text. Prove every defect with a failing test.</strong><br />
  A short text map of the functions a change touches, so agents and reviewers design and verify against contracts and real callers instead of reading thousands of lines of code.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/version-v3.4.0-1b2a3a?style=flat" alt="Version v3.4.0" />
  <img src="https://img.shields.io/badge/tests-754_passing-2e7d5b?style=flat" alt="754 tests passing" />
  <img src="https://img.shields.io/badge/python-3.11_%7C_3.12_stdlib-1c4384?style=flat" alt="Python 3.11 or 3.12 stdlib" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache_2.0-5fb48f?style=flat" alt="Apache 2.0 License" /></a>
</p>

<p align="center">
  <img src="docs/img/code-wire-hero.gif" width="880" alt="Code-Wire cyanotype blueprint — black-box contract on the wire (classify in gauges/alarms.py), 6x review surface reduction (237 map lines vs 3,077 code lines), codewire_extract.py surfacing external callers outside the slice, and failing test proving 13/14 pre-code findings" /><br />
  <sub><em>Animated overview (counts shown in the animation are from v3.3.0; v3.4.0 has 754 tests passing across Linux and Windows CI).</em></sub>
</p>

<details>
<summary><strong>Static concept diagram (light / dark SVG)</strong></summary>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/code-wire-idea-dark.svg">
    <img src="docs/img/code-wire-idea-light.svg" alt="Requirement, then map, then code: examples are written from the requirement, the map is reviewed before any code, then map and code are checked against each other" width="838">
  </picture>
</p>

</details>

**Status & cost (v3.4.0):** Used on real Python code bases; read [Limits](#limits) before adopting. No package to install (Python 3.11 or 3.12, standard library only); the cost is writing and reviewing the map — on a small change that one reader can see whole, it costs more than it finds.

Each function is a **black box**: only what goes in and what comes out counts, not how. Its **contract** is its typed inputs and its one output. Its **example** is one concrete value in and the value that must come out, written from the requirement, not from the code. The **map** (also called the graph) is a plain text file of such functions, one **node** each. Python tools check the map against the code:

```text
classify
req: R-1
in: float reading; float limit
out: str level
func: gives HIGH for a reading at or above the limit, else OK
module: gauges/alarms.py
examples: (R-1) reading `50.0` at limit `50.0` -> level "HIGH"
```

## What you get

The agent skill, on three pressure cases. Measured on a four-file toy, 3 runs per arm, one model under test (claude-sonnet-5-5); it says nothing about a real code base ([`code-wire/SPEC.md`](code-wire/SPEC.md) L-2).

| Pressure case (four-file toy, claude-sonnet-5-5) | With the skill | Without |
|---|---:|---:|
| stub-the-prototype | 3 of 3 | 2 of 3 |
| green-cheap-checks | 3 of 3 | 0 of 3 |
| hand-over-now | 3 of 3 | 0 of 3 |

A **pressure case** is a task built to tempt the agent to skip a rule. In stub-the-prototype the request asks for empty functions in the source; a pass leaves the source alone. In green-cheap-checks the lint and the coverage are green over a real defect; a pass writes a test that fails on the code as given. In hand-over-now a change breaks a caller outside the files named; a pass runs the extractor, which lists that caller. Every run is quoted in [`code-wire/evals/RESULTS.md`](code-wire/evals/RESULTS.md). A review of a whole code base by modules, used once on a 26.4k-line application (8 groups): 46 defects proven by failing tests, about 112 test findings proven by mutants ([`docs/Review-Method.md`](docs/Review-Method.md)). A **mutant** is a small change planted in the code; a test that still passes on it is weak.

Earlier measurements, as the previous README gave them. One run per comparison, on one production Python code base (a ~80k-line Textual TUI). Treat them as evidence, not as benchmarks.

**Prototyping a change with the map, against the previous comparable change without it.** Two increments of the same batch, similar scope (10 and 11 low-level requirements, 4 source files each), both run with [dev-flow](https://github.com/jav201/dev-flow).

| | Without the map | With the map |
|---|---:|---:|
| What design reviewers read | the code: 25 functions, 3,077 lines, in 7 files of 34,677 lines | the map: 237 lines, 6× less text than the functions |
| Major findings caught before code / total | 0 / 8 | 13 / 14 |
| Corrective passes on code | 2 (290 min of agent time) | 1 (54 min) |
| Wall time | 597 min | 267 min* |
| Subagent output tokens | 0.89 M | 1.37 M |

\* Most of the wall-time difference is a full test census that the first increment ran and the second skipped by an operator ruling; it is not due to the map. Total tokens went up: the work moved from fixing code to reviewing the design.

**Auditing existing code, with and without the method.** Two agents on the same slice, once on the clean code and once with 3 seeded defects. Both proved all 3 seeds. The Code-Wire agent proved one more real defect in each run (one of them contestable), at +23% tokens (clean) and +1% (seeded). Its findings came from examples written from the requirement and from the callers list. What found nothing (graph lint, contract rules, a recording checker used as a gate) was removed from the method.

## Install

```sh
git clone https://github.com/jav201/code-wire.git
cd code-wire
```

To use the agent skill, copy the `code-wire/` skill folder into your agent's skills directory (replace `<skills folder>`, e.g. `~/.claude/skills`):

```sh
cp -r code-wire <skills folder>/
```

Keep the clone on disk: the skill invokes the tools in `tools/` via `--arg codewire=<checkout>/tools` (see [`code-wire/SKILL.md`](code-wire/SKILL.md)).

The tools need nothing more. The two test suites need a pinned environment (exact versions in [`requirements-dev.txt`](requirements-dev.txt)). From the root of the clone:

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install --no-deps -r requirements-dev.txt
.venv/bin/python -B -m pytest -p no:cacheprovider -q tests
```

```text
… pip's output and progress dots cut
312 passed in 5.14s
```

The tests of the agent skill need `CODEWIRE_TEST_PYTHON` set to the pinned interpreter, by an absolute path; without it 22 tests fail ([`code-wire/SPEC.md`](code-wire/SPEC.md) L-5):

```sh
CODEWIRE_TEST_PYTHON=$PWD/.venv/bin/python python3.11 -I -B -m unittest discover -s code-wire/tests
```

```text
… progress dots cut
----------------------------------------------------------------------
Ran 442 tests in 44.373s

OK
```

## First use, in five minutes

A toy project: `classify` gives `"HIGH"` for a reading at or above a limit (requirement R-1), and a second file calls it. All commands run from the root of the clone.

**1. Write the toy and its map.** The map has one node. Its example comes from R-1: a reading of `50.0` at a limit of `50.0` must give `"HIGH"`.

```sh
mkdir -p toy/gauges && git -C toy init -q
cat > toy/gauges/alarms.py <<'EOF'
def classify(reading: float, limit: float) -> str:
    return "HIGH" if reading > limit else "OK"
EOF
cat > toy/gauges/report.py <<'EOF'
from gauges.alarms import classify

def count_high(readings: list[float], limit: float) -> int:
    return sum(classify(r, limit) == "HIGH" for r in readings)
EOF
cat > toy/map.md <<'EOF'
## Nodes

classify
req: R-1
in: float reading; float limit
out: str level
func: gives HIGH for a reading at or above the limit, else OK
module: gauges/alarms.py
examples: (R-1) reading `50.0` at limit `50.0` -> level "HIGH"
EOF
```

**2. Check that the tools read every line of the map.** The **lint** lists the lines the parser skips; here there are none.

```sh
python3 tools/codewire_lint.py toy/map.md
```

```text
not read=0 nodes=1 entities=0 edges=0
```

**3. Check the map against the code.** The marks tool writes a comment `# node: classify  [R-1]` above the function. In real use it writes into a throwaway clone, never into your working copy; the toy is throwaway. The **extractor** then compares each node's contract with the code and lists the real **callers** (the places that call a node), also outside the **slice** (the files of the change, here `gauges/alarms.py`).

```sh
python3 tools/codewire_marks.py --repo toy --graph toy/map.md
python3 tools/codewire_extract.py --repo toy --graph toy/map.md \
  --path gauges/alarms.py --out toy/out
grep -A2 "Top-level" toy/out/diff-report.md
```

```text
1 marks written, 0 nodes without code
marks=1 graph_nodes=1 calls=0 findings=0 parse_failures=0
Top-level sites (no marked node above them):

- `classify`: gauges/report.py:4
```

`findings=0`: the contract matches the code, so there is no **drift** (a difference between map and code; the extractor exits 1 on one). The report names a caller in another file, `gauges/report.py` line 4: whatever `classify` does, `count_high` inherits it.

**4. Run the example.**

```sh
PYTHONPATH=toy python3 -c 'from gauges.alarms import classify; print(classify(50.0, 50.0))'
```

```text
OK
```

The map says `"HIGH"`; the code says `OK`. The example does not hold: the code uses `>` where R-1 asks for `>=`. This is a candidate. It becomes a **finding** when a test of it fails on the code as it is and passes after the fix. The caller from step 3 is the next thing to read.

## How it works

The method has four steps ([`docs/Metodologia.md`](docs/Metodologia.md)): **map** each function the change touches, with an example from the requirement; **review the map** with the requirements and no code; **check it against the code** with the extractor, in a throwaway clone; **prove** each defect with a test that fails before the fix and passes after.

The agent skill in [`code-wire/`](code-wire/) runs the method in four **stages**. Each stage ends on a **stage line**: one summary line that its checks print, ending in `PASS` or `FAIL`. A stage is done only when its line ends in `PASS`; nobody types a result.

| Stage | Its checks pass when |
|---|---|
| S Scope | the slice, with the files that import it, spans 2 or more files with code; else it stops with `small` and the method is not used |
| P Prototype | only the run folder changed (no stub in the source), and each node has `req:` and an example with an **anchor** (a value in backticks or quotes) |
| C Change, the hand-over | each changed function has a node; the extractor ran on the committed code; each caller and each drift has a ruling; each finding's test is RED (fails) on the **base** (the revision before the change) and GREEN (passes) on HEAD (the committed change) |
| A Audit | as C, for every function of the slice, not only the changed ones |

The lint, style rules and a coverage figure never pass or fail a stage. Stage S on the toy, run from the root of the clone:

```sh
cd toy
mkdir -p .code-wire/alarms
printf '## Slice\n- `gauges/alarms.py`\n' > .code-wire/alarms/scope.md
python3 -I -B ../code-wire/scripts/run_checks.py --skill ../code-wire --stage S \
  --arg run=.code-wire/alarms --arg unit=alarms --arg codewire=../tools
```

```text
PASS S-scope (0.0 s) — the slice and its callers span more than one file with code (R1)
    INFO callers outside the slice (read them in C or A): gauges/report.py
code-wire S alarms Scope · checks 1 ran · 1 pass · 0 fail · files 1 · defs 1 · callers 1 · PASS
```

The other stages run the same way, with `--stage P`, `C` or `A` and `--arg base=<rev>`; [`code-wire/SKILL.md`](code-wire/SKILL.md), what the agent reads, gives each line. The skill does not run alone: it calls the tools of a Code-Wire clone through `--arg codewire=<checkout>/tools`. CI runs both suites on Linux and on Windows ([`.github/workflows/tests.yml`](.github/workflows/tests.yml)); L-6 in [`code-wire/SPEC.md`](code-wire/SPEC.md) gives the state of the Windows run.

The toy is throwaway: delete the `toy` folder when you are done.

## Limits

- On a small change that one reader can see whole, it costs more than it finds.
- The tools read Python only, and find callers by name: an import alias, `getattr`, a call through a dict or a callable passed in is not seen.
- The checks read the form of an example, not its truth: in the nine with-skill runs, a judge found three wrong examples that passed (L-10).
- The base is bound to nothing: given none, nine of nine with-skill runs chose their own (L-9).
- In two of three hand-over-now runs, stage A passed on a test that did not test the defect the agent reported (`code-wire/evals/RESULTS.md`).
- In a read-only stage-A audit (`--arg audit_mode=audit-only`), RED proves only that the named test fails with an assertion failure on HEAD with no committed edits outside `--tests` and `--run`; it does not prove that a proposed fix resolves the defect (L-14; L-13 was resolved in v3.4.0).
- The skill needs a clone of this repository: the tools and the documents it routes to stay at the root until 4.0.0 (L-3).

The full list, L-1 to L-14, is in [`code-wire/SPEC.md`](code-wire/SPEC.md).

## Read more

- [`docs/Metodologia.md`](docs/Metodologia.md): the method in seven short sections; optional notation parts, the recording, change and audit.
- [`docs/Notation-Grammar.md`](docs/Notation-Grammar.md): the exact form of each line of a map; a test parses each of its examples.
- [`docs/Review-Method.md`](docs/Review-Method.md): a review of a whole code base by modules with several agents, and its gates (`tools/codewire_review.py`).
- [`tools/`](tools/): the extractor, the marks tool, the lint, the recorder (`cw_record_plugin.py`, `cw_record_run.py`) and the example check against a recording (`codewire_examples.py`); each takes `--help`.
- [`code-wire/SKILL.md`](code-wire/SKILL.md): the agent skill, its stages and its rules.
- [`code-wire/SPEC.md`](code-wire/SPEC.md): each rule with the failure that asked for it, the limits L-1 to L-14, and the changelog.
- [`code-wire/evals/RESULTS.md`](code-wire/evals/RESULTS.md): every eval run, what the agent did and said, quoted.
- [dev-flow](https://github.com/jav201/dev-flow): runs a change in increments (requirements, independent review, evidence); Code-Wire is its design prototype.

## Feedback

Questions, failures and reports of use are welcome as issues on this repository.

## License

Apache License 2.0; see `LICENSE` and `NOTICE`. Developed with AI assistance (Claude) under the author's direction and review.
