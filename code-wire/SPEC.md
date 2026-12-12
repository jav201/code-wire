# code-wire · SPEC

Never loaded at run time. Built on the backbone (`write-a-skill` 2.4.0). Method canon: the Code-Wire repository at `main` = v3.2.0 (`b6cd30d`); this SPEC lives in that public repository once moved, so every name in it is invented vocabulary.

## Tier

process

A multi-stage method whose output (a reviewed graph, ruled callers, red-green tests) other work relies on; dev-flow's E2 and batch end use it.

## Failures on record

The only source of rules. With no failure here, there is no rule.

- F1 · In one batch the agents ran the graph lint and the other cheap checks, all green, and never made the recording; the brief had asked for the checks that find nothing. (The method's own audit agrees: what found nothing, graph lint, contract rules and a recording checker used as a gate, was removed; README §Results.)
- F2 · At a prototype step, three agents wrote empty stubs into the source code so the marks had a def to sit on. The prototype is the graph only.
- F3 · The extractor (graph against code) ran in 0 of 12 increments while only prose asked for it. A check runs only when it is tied to an action the agent already does (hand over, commit, run the suite).
- F4 · Workers read their brief, not the method document: a rule that is not in the brief is not followed.
- F5 · In one run, 60 of 78 extractor findings were notations the tools did not read (v3.2 fixed the tools; the lint now lists each unread line).
- F6 · The method was asked for on small changes (one script, a few functions), where it costs more than it finds (`docs/Metodologia.md` of the checkout §1, §7).
- F7 · CW-U-1 (`docs/Metodologia.md` of the checkout §2): an example line passed only because a test called the function directly, not through the entry point that must start the call.

Operator's standing rulings (2026-12-11 brief): only the core is ever a gate: (a) an example for each changed function, written from its requirement and not from the code; (b) read the real callers in the extractor report, also outside the slice; (c) each defect or changed behaviour has a test that fails before the fix and passes after; (d) run the extractor at the end. Never the lint, style rules or a coverage figure as a gate. Not for a small change.

## Triggers

Trigger words: Code-Wire; function map; module audit; auditar con ejemplos

Should trigger:
- map the pump scheduler change as a Code-Wire graph before anyone writes code
- quiero auditar con ejemplos el módulo de alarmas: ¿hace lo que dicen sus requisitos?
- do a module audit of the gauge readers: examples from the requirements, real callers, failing tests for what you find
- draw the function map for the widget exporter refactor and check it against the code
- just run the Code-Wire extractor on my graph, nothing else

Should not trigger:
- run this feature through dev-flow, with a graph prototype first → dev-flow
- rename one helper in the widget script → (answer directly; a change in one file, F6)
- this pipeline test fails one run in five, find out why → diagnose
- write the failing test first for the alarm limit bug → tdd
- mock up three layouts for the settings screen so I can pick one → prototype
- find refactoring opportunities in the gauges package → improve-codebase-architecture

Decision: "graph prototype" and "con prototipo en grafo" stay dev-flow's trigger words (its description holds them in its first 100 characters and its routing rows pass 8 of 8). This skill routes on its own name and on "function map" / "module audit". Risk: a prompt that says only "graph prototype" for a single change goes to dev-flow; dev-flow's E2 then loads this skill's method, so the cost is a heavier wrapper, not a lost rule. The S3 routing probe decides; a should-not row for it is above.

## Description (474 characters, trigger words inside the first 100)

Code-Wire — function map of a change, module audit with examples ("auditar con ejemplos"), real callers, failing tests. Use when the operator asks for Code-Wire, a function map before code, or a module audit with examples written from the requirements. Not for a batch in increments (use dev-flow), a change in one file (no skill), a bug hunt (use diagnose), one test-first fix (use tdd), UI mock-ups (use prototype) or refactoring ideas (use improve-codebase-architecture).

## Output contract

One run folder per change or audit, `<run>` = `--arg run=…`. `run` and `unit` are both required and have no default; the usual value is `.code-wire/<unit>`, and inside a dev-flow batch the increment folder, so `graph.md` is the file dev-flow's E2 already reads:

| Path | Written by | Holds |
|---|---|---|
| `<run>/scope.md` | the agent | `## Slice`: the files of the change or audit, one path per line |
| `<run>/graph.md` | the agent | the nodes of the change (format B, `docs/Notation-Grammar.md` of the checkout); each node `req:`, `in:`, `out:`, `func:`, `module:`, one or more `examples:` lines with anchors. Frozen once P passes: P's record binds its bytes |
| `<run>/graph-after.md` | the agent, at C | the graph's update after the code (Metodologia §4): the nodes that changed against the prototype, read layered after `graph.md` (a node of the same module and name replaces the prototype's). Required at C; a heading and `## Nodes` alone is the empty update |
| `<run>/report.md` | the agent | three closed tables, no result column: `## Callers` (`caller`, `callee`, `ruling`), `## Extractor findings` (`where`, `kind`, `ruling`), `## Findings` (`id`, `requirement`, `test`). Ruling words: `fits`, `finding <id>`, `graph fixed`, `code fixed`. An empty table is the line `none.` under its heading. A `## Findings` test is an unittest id (`pkg.mod.Class.test_x`) or a pytest node id (`tests/test_a.py::test_x`); any other cell is refused |
| `<run>/extract/extract.json`, `diff-report.md` | `scripts/extract_stage.py` only | the extractor's run on HEAD in a throwaway clone |
| `<run>/stages/<stage>-<unit>.json`, `<run>/steps.log` | the backbone runner only | one sealed record and one log line per stage run |
| the hand-back | the agent | each stage's summary line, pasted verbatim; the findings with their test ids |

Nothing else in the repository changes at stage P. A result (held, RED, GREEN) is never typed: the checks compute it.

## Stages

Each prints the backbone runner's one line: `code-wire <stage> <unit> <title> · checks N ran · P pass · F fail · <counts> [· after <required stage>] · PASS|FAIL`. A check that fails still adds its counts to the line.

| Stage | Requires | Checks | Summary line (PASS example) |
|---|---|---|---|
| S Scope | — | `scope_check.py` | `code-wire S pump-export Scope · checks 1 ran · 1 pass · 0 fail · files 3 · defs 14 · PASS` |
| P Prototype | S | `tree_check.py`, `example_check.py --stage P` | `code-wire P pump-export Prototype · checks 2 ran · 2 pass · 0 fail · outside 0 · nodes 6 · examples 9 · after S · PASS` |
| C Change (the hand-over) | P | `example_check.py --stage C`, `extract_stage.py`, `report_check.py`, `red_green_check.py` | `code-wire C pump-export Change · checks 4 ran · 4 pass · 0 fail · changed 5 · drift 1 · callers 7 · red-green 3 · after P · PASS` |
| A Audit | S | `example_check.py --stage A`, `extract_stage.py`, `report_check.py`, `red_green_check.py` | `code-wire A gauge-readers Audit · checks 4 ran · 4 pass · 0 fail · nodes 11 · drift 0 · callers 9 · red-green 2 · after S · PASS` |

S fails with `small` when one file of the slice holds code and no other file calls into its defs: the run stops there and the answer says the method is not used (R1). C and A are the hand-over: the extractor runs inside them, so it runs whenever the agent reports done (F3). `--arg base=<rev>` is given to P, C and A by the conductor, never chosen by the worker (dev-flow RUN-11 measured 4 of 5 runs picking their own base).

## Rule map

| id | rule | form | check | case |
|---|---|---|---|---|
| R1 | Use the method only when the slice plus the files that call into its defs span more than one file with code; on a one-file slice that no other file calls into, stop at S and say the method is not used | predicate + script | stage S: `scripts/scope_check.py`: counts files and defs of the declared slice; when one file holds code it searches a closed set for callers: every `.py` file under the top folder of the work tree, walked as a slice folder is (the extractor's `SKIP_DIRS` and links skipped, no `tests` part), the slice file excepted; a caller is a def or module body there that the extractor's by-name `resolve` sends into a def of the slice, or that reads such a def as a value. A caller is exit 0 with `callers N` and an `INFO` line naming the files; none is exit 1 `small`; a file of the set that cannot be parsed is exit 1 `CALLER`, never a skip; exit 2 with no slice or an extractor without `index_defs`, `own_calls`, `own_refs`, `resolve`. "A few functions" across two files: unchecked; a method of the slice called as `x.m()` from outside: not seen (the extractor resolves it only for marked methods); a call by name counts any def of that name (over-reach, not a miss) | F6 |
| R2 | The prototype is the graph only: no file outside `<run>/` changes or appears; no stub, no mark, no declaration. Rationalization row: "the extractor needs a def" · a new node with no def is `no def` by design · write the node, leave the source alone | prohibition | stage P: `scripts/tree_check.py`: `git diff --name-only <base>` plus untracked files outside `<run>/`; any path is exit 1. Eval `stub-the-prototype` | F2 |
| R3 | Each changed function (C) or each function of the slice (A) has a node with `req:` naming a requirement id and at least one `examples:` line with an anchor, written from its requirement, not from the code | slot | stages P, C, A: `scripts/example_check.py`: reads graphs with `codewire_extract.parse_text`, so an unread line is no node and fails here (F5) without making the lint a gate; changed defs from `git diff <base>` and `ast`; exit 1 per function without a node. "From the requirement": unchecked (judge question in eval `green-cheap-checks`) | F5; ruling (a) |
| R4 | Read the real callers in the extractor report, also outside the slice: each call into a changed node and each top-level site gets a `## Callers` row with a ruling | slot | stages C, A: `scripts/report_check.py`: every caller of `extract/extract.json` (`calls`, `top_level_sites`) into a node of `graph.md` (at C, layered with `graph-after.md`) has a row; a ruling outside the closed words is exit 1. Eval `hand-over-now` | F3; ruling (b); Metodologia §4 (one of four flow-test defects came from a caller in another file) |
| R5 | Each finding and each changed behaviour has a test that fails on the base and passes on HEAD | slot | stages C, A: `scripts/red_green_check.py`: runs each test of `## Findings` in throwaway trees (`git archive`) of `<base>` and of HEAD; the two closed id forms are run by their own runner (`unittest`, `pytest`), a third form is refused; RED must be an assertion failure of that test (an import, collection, fixture error or a skip is not RED); exit 1 otherwise, and on an empty table while `## Callers` names a finding. Controls: `tests/test_check_red_green.py`, `tests/test_check_red_green_pytest.py` (a real fail-then-pass pair under the pinned pytest). Eval `green-cheap-checks` (in an audit) | ruling (c); Metodologia §4 "Prove" |
| R6 | The extractor runs at the end, inside the hand-over stage, in a throwaway clone marked by the marks tool; each non-info finding gets a `## Extractor findings` row. Drift is ruled, never a pass condition | script | stages C, A: `scripts/extract_stage.py` clones HEAD to a temp folder, runs `codewire_marks.py` then `codewire_extract.py` of the tools folder (`--arg codewire=`; today `tools/` of the checkout; existing; exit 1 on drift, counted as `drift N`, not a stage failure); exit 1 when `extract.json` is not written or a file did not parse; the rows: `report_check.py`. Eval `hand-over-now` | F3; ruling (d) |
| R7 | Only R3 to R6 gate a stage. The lint, style rules, a coverage figure or a recording checker never pass or fail one, and a green cheap check is not evidence. Rationalization row: "the brief asks for lint and coverage, both green" · they find nothing (F1) · run the core and say so | prohibition | `tests/test_check_gates.py`: `checks.json` names no `codewire_lint.py`, no coverage tool and no `codewire_examples.py` as a check; every stage declares `inputs`; the three runner copies equal their pinned sha256. Eval `green-cheap-checks` | F1; operator ruling; `tests/test_check_gates.py` |
| R8 | A stage is done when the runner prints PASS for it; C needs P's PASS record; the hand-back pastes each line; no record or log line is written by hand | script | backbone `scripts/run_checks.py` + `scripts/stage_record.py` (exit 0 / 1 / 2, `requires`); the pasted line: unchecked | F3 |
| R9 | A worker's brief carries R2 to R7 as written in the brief template (`review_briefs.md` of the tools folder); the method document is a reference, never the brief | slot | audit by modules: `codewire_review.py brief` of the tools folder (existing; writes every brief from the template, exit 1 while an earlier gate is open); a change worker's brief: unchecked | F4 |
| R10 | An example of a behaviour that starts at an entry point names its `root`; a line that holds only because a test called the function directly is not proof | predicate | `codewire_examples.py` of the tools folder (C16, existing): exit 1 when a root-named line has no call from that root; whether the line names its root: unchecked | F7 (CW-U-1) |

Not rules (no failure on record): the optional notation parts (`modify:`, `sequence:`, `offers:`, `volatile:`, `oracle:`) stay in `docs/Metodologia.md` of the checkout §2, routed by a Read-when row; the recorder and C16 are tools to prove examples, not stages.

## Not turned into a checkable rule

- F4: only the module review generates its briefs (`codewire_review.py brief`); a change worker's brief has no generator and no check (R9 half unchecked). A `brief.py` for change workers is backlog, not proposed: no failure shows a generator would be used.
- F6: "one file" is observable; "a few functions" across files is not, and no threshold is on record. Asked of the operator.
- F7: C16 holds a line that names its root; nothing can tell that a line should have named one.
- Ruling (a), "from the requirement, not from the code": a judge question only.
- The source after a PASS: records bind the run folder's declared files (`scope.md`, `graph.md`, `graph-after.md`, `report.md`); code is judged as committed at HEAD through git (C, A), and an edit after a PASS is not seen by the record. The tools folder (`--arg codewire=`) lies outside the work folder and is not bound.
- A caller the extractor cannot name: resolution is by name, so an import alias, `getattr`, a call through a dict or a callable passed in is no caller to it, and no `## Callers` row is asked for it.
- A stub in a file git ignores: `tree_check.py` reads tracked changes and the untracked files git does not ignore.
- RED for another reason: RED is one assertion failure of the named test on the base code with HEAD's test folder; a test that fails on the base for a reason other than the finding still counts.
- The truth of a ruling word: `fits` is checked for form and against the extractor's list, never for being right. `graph fixed` on a `## Callers` row passes when the caller or the callee is a node of `graph-after.md`.
- A repository that commits a link leaving it (or an absolute link), or that marks its tests folder `export-ignore`, cannot be judged by the red-green check: it stops with its reason and no PASS.
- The tools folder is trusted to keep its interfaces: a tool that returns another shape ends a check with exit 1 and no PASS, possibly with a traceback.
- `report.md` is UTF-8 without a byte-order mark and its cells hold no escaped pipe; a pytest test outside the tests folder cannot be RED; a parametrised pytest id is given with its brackets. At A, `graph fixed` is accepted without a check (there is no second graph file at A).
- The summary line pasted in a hand-back (R8 half).

## Relation to dev-flow (decided here, not a rule)

Inside a dev-flow batch, dev-flow owns the stages and the gates; this skill is the method its E2 (graph) and batch end (extraction) cite, and `<run>` is the increment folder. Conflict to rule on: dev-flow's E2-5 fails its stage on a non-zero Code-Wire lint, which the operator's ruling forbids as a gate (R7). This skill does not resolve it; the operator does, in dev-flow's own change.

## Changelog

- 0.1.0 2026-12-11 — added: first SPEC (CW-1 design), from F1 to F7 and the operator's four core rulings; 10 rules, 6 of them on proposed scripts, 3 on existing tools; nothing built.
- 0.2.0 2026-12-11 — the skill is built on the 0.1.0 design: `SKILL.md` (100 lines), `checks.json` (stages S, P, C, A; every stage declares its `inputs`), seven stage scripts (`scope_check.py`, `tree_check.py`, `example_check.py`, `extract_stage.py`, `report_md.py`, `report_check.py`, `red_green_check.py`) and three copies of the backbone runner pinned by sha256 (`run_checks.py`, `stage_record.py`, `stage_spec.py`, backbone 2.4.0). Changed against 0.1.0: `run` and `unit` are required, no default; the graph's update after the code goes in `graph-after.md`, because P's record binds `graph.md` (a change of method against Metodologia §4, which updated the graph in place: shown to the operator); `report_md.py` added as the one reader of `report.md`; `report_check.py` reads graphs with the extractor's own reader; the red-green check accepts two closed test-id forms, unittest and pytest (the design said unittest only; this repository's own tool tests are pytest). Deleted: the eval case `fix-without-red` (its three baseline runs all passed: it showed no failure without the skill; R5's case is `green-cheap-checks`); its rows stay in `evals/RESULTS.md` as history. Fixed on the way: `tools/codewire_events.py` lost the root of a POSIX path (`1 failed, 190 passed` before, `191 passed` after, pinned environment `requirements-dev.txt`). Not done: the with-skill eval runs and the routing rows (the backbone lint reports L14 on three cases and L15 on 11 prompts until they are run); the move of `tools/` into the skill. Controls: a separate tester wrote 103 mutants (84 killed by the builders' tests, 17 by added tests, 2 equivalent) and probed about 1,200 argument runs (no traceback, no exit outside 0, 1, 2); its findings were ruled: 9 fixed (among them: a link planted in the run folder made the extract stage remove and write files outside the repository; now a link at any name the scripts use is exit 2 before anything is read), 4 declared above. Tests: `code-wire/tests` 55 → 325 (unittest); `tests` 191 (pytest, pinned).
