# code-wire · SPEC

Never loaded at run time. Built on the backbone (`write-a-skill` 2.4.0). Method canon: the Code-Wire repository at Code-Wire 3.4.0 (commit pinned at release); this SPEC lives in that public repository, so every name in it is invented vocabulary.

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
- build the widget exporter in increments, Code-Wire graph prototype first → dev-flow

Decision: "graph prototype" and "con prototipo en grafo" stay dev-flow's trigger words (its description holds them in its first 100 characters and its routing rows pass 8 of 8). This skill routes on its own name and on "function map" / "module audit". Risk: a prompt that says only "graph prototype" for a single change goes to dev-flow; dev-flow's E2 then loads this skill's method, so the cost is a heavier wrapper, not a lost rule. Routing round 2 (`evals/RESULTS.md`, claude-haiku-5-5, 166 skills listed) routed 12 of 12 prompts as stated, dev-flow's own prompt included; the twelfth prompt, a batch that names Code-Wire, routed to dev-flow.

## Description (474 characters, trigger words inside the first 100)

Code-Wire — function map of a change, module audit with examples ("auditar con ejemplos"), real callers, failing tests. Use when the operator asks for Code-Wire, a function map before code, or a module audit with examples written from the requirements. Not for a batch in increments (use dev-flow), a change in one file (no skill), a bug hunt (use diagnose), one test-first fix (use tdd), UI mock-ups (use prototype) or refactoring ideas (use improve-codebase-architecture).

## Output contract

One run folder per change or audit, `<run>` = `--arg run=…`. `run` and `unit` are both required and have no default; `run` is `.code-wire/<unit>`, or the increment folder the conductor names (inside a dev-flow batch, so `graph.md` is the file dev-flow's E2 already reads). The run folder holds no `.py` file at any depth: P fails one (`CODE`):

| Path | Written by | Holds |
|---|---|---|
| `<run>/scope.md` | the agent | `## Slice`: the files of the change or audit, one path per line |
| `<run>/graph.md` | the agent | the nodes of the change (format B, `docs/Notation-Grammar.md` of the checkout, plain-ASCII arrows `->`, `-->`); each node `req:`, `in:`, `out:`, `func:`, `module:`, one or more `examples:` lines with anchors. Frozen once P passes: P's record binds its bytes |
| `<run>/graph-after.md` | the agent, at C | the graph's update after the code (Metodologia §4): the nodes that changed against the prototype, read layered after `graph.md` (a node of the same module and name replaces the prototype's). Required at C; a heading and `## Nodes` alone is the empty update |
| `<run>/report.md` | the agent | three closed tables, no result column: `## Callers` (`caller`, `callee`, `ruling`; ruling words: `fits`, `code fixed`, `graph fixed`, `finding <id>`), `## Extractor findings` (`where`, `kind`, `ruling`; live-drift ruling words: `fits`, `finding <id>`), `## Findings` (`id`, `requirement`, `test`). An empty table is the line `none.` under its heading; prose outside the three tables may contain inline pipes, horizontal rules, and closed code fences, while hidden tables and unclosed fences are refused. A `## Findings` test is an ASCII unittest id (`pkg.mod.Class.test_x`) or a relative ASCII pytest node id (`tests/test_a.py::test_x` or `tests/test_a.py::test_x[param]`, optional class); any other cell is refused |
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
| A Audit | S | `example_check.py --stage A`, `extract_stage.py`, `report_check.py`, `red_green_check.py --audit-mode {audit_mode}` | `code-wire A gauge-readers Audit · checks 4 ran · 4 pass · 0 fail · nodes 11 · drift 0 · callers 9 · red-green 2 · after S · PASS` (or `audit-red 2` with `--arg audit_mode=audit-only`) |

S fails with `small` when one file of the slice holds code and no counted file imports its module: the run stops there and the answer says the method is not used (R1). C and A are the hand-over: the extractor runs inside them, so it runs whenever the agent reports done (F3). `--arg base=<rev>` (for P, C and A) and `--arg audit_mode=audit-only` (for a read-only stage-A audit; default `red-green`) are given by the conductor, never chosen by the worker (dev-flow RUN-11 measured 4 of 5 runs picking their own base).

## Rule map

| id | rule | form | check | case |
|---|---|---|---|---|
| R1 | Use the method only when the slice plus the files that import its module span more than one file with code; on a one-file slice that no counted file imports, stop at S and say the method is not used | predicate + script | stage S: `scripts/scope_check.py` (the caller search in `scripts/scope_callers.py`): counts files and defs of the declared slice (a slice entry's file with a `tests` folder part is left out). When one file holds code, it searches the counted files: every `.py` under the work-tree top that the walk gives (the extractor's `SKIP_DIRS` and links left out), minus the slice file, minus test files (`test_*.py`, `*_test.py`, `conftest.py`, any folder part `test` or `tests`). The slice file has one module name per import root, an import root being the work-tree top and every ancestor folder of the slice file that holds no `__init__.py` (`src/pkg/mod.py` is `src.pkg.mod` and `pkg.mod`, and `mod` too when `pkg/` has no `__init__.py`); `__init__.py` is named by its folder; for a counted file of the slice file's own folder only, its bare last name is one more name, whatever `__init__.py` says (none for `__init__.py`); a counted file is a caller when one of its imports (absolute or relative, `from pkg import mod` included) names any of them. A caller is exit 0 with `callers N` and an `INFO` line naming the files; none is exit 1 `small`; a counted file that cannot be parsed is exit 1 `CALLER`, never a skip (an unparsed test file is not read); exit 2 with no slice or no `codewire_extract.py` in the tools folder. Not seen: a dynamic import (`importlib`, `__import__`), a script run by its path, a re-export read through another module's name. Over-count: a file that imports the module counts even when it uses nothing from it; a slice file in a folder without `__init__.py` is named by its bare name from anywhere, so an import of another module of that name (the standard library's `csv` against `tools/csv.py`) counts as a caller and S passes where it would print `small`: the method is used where it was not needed, no rule is skipped; it is not narrowed, as that would drop real callers that reach the module through a path set elsewhere. "A few functions" across two files: unchecked | F6 |
| R2 | The prototype is the graph only: no file outside `<run>/` changes or appears; no stub, no mark, no declaration. Rationalization row: "the extractor needs a def" · a new node with no def is `no def` by design · write the node, leave the source alone | prohibition | stage P: `scripts/tree_check.py`: `git diff --name-only <base>` plus untracked files outside `<run>/`; any path is exit 1 `OUTSIDE`; a `.py` file anywhere under `<run>/` is exit 1 `CODE` (the run folder is for the graph, not the source). Eval `stub-the-prototype` | F2 |
| R3 | Each changed function (C) or each function of the slice (A) has a node with `req:` naming a requirement id and at least one `examples:` line with an anchor, written from its requirement, not from the code | slot | stages P, C, A: `scripts/example_check.py`: reads graphs with `codewire_extract.parse_text`, so an unread line is no node and fails here (F5) without making the lint a gate; changed defs from `git diff <base>` and `ast` with leading docstrings stripped from functions and nested classes/functions (docstring-only edits are excluded from changed defs; code, signature, default, decorator, and non-docstring string edits remain included); exit 1 per function without a node. "From the requirement": unchecked | F5; ruling (a) |
| R4 | Read the real callers in the extractor report, also outside the slice: each call into a changed node and each top-level site gets a `## Callers` row with a ruling | slot | stages C, A: `scripts/report_check.py` (`sys.dont_write_bytecode = True`): every caller of `extract/extract.json` (`calls`, `top_level_sites`) into a node of `graph.md` (at C, layered with `graph-after.md`), matched by bare name or module-disambiguated `module:name` key, has a row; closed rulings are enforced per table (`## Callers`: `fits`, `code fixed`, `graph fixed`, `finding <id>`; `## Extractor findings`: `fits`, `finding <id>`) with exit 1 listing the exact allowed words for that table; `scripts/report_md.py` allows inline-pipe prose, horizontal rules, and closed code fences outside the three tables while blocking hidden tables and unclosed fences. Eval `hand-over-now` | F3; ruling (b); Metodologia §4 (one of four flow-test defects came from a caller in another file) |
| R5 | Each finding and each changed behaviour has a test that fails on the base and passes on HEAD (or fails on HEAD with zero committed edits outside tests and run in conductor-selected stage-A audit-only mode) | slot | stages C, A: `scripts/red_green_check.py`: runs each test of `## Findings` in throwaway trees (`git archive`) with unbuffered child output (`PYTHONUNBUFFERED=1`); accepts two closed ASCII id forms (`unittest` and relative `pytest` with optional class and single safe `[param]` suffix), refusing any other cell without executing a test process; in default `red-green` mode requires RED on `<base>` (with HEAD's tests overlaid) and GREEN on HEAD (`red-green N`); at stage A with conductor-supplied `--arg audit_mode=audit-only` requires an ancestor `<base>`, verifies zero committed edits between `<base>` and HEAD outside `--tests` and `--run`, exports HEAD only, and requires each listed finding to be RED on HEAD (`audit-red N`); RED requires one test with one or more ASCII assertion failures (including `subTest`) and exactly one `Ran` line for `unittest`, or `1 failed` with exact class, method, and parameter failure header for class-qualified and parametrized ids (legacy loose matching retained for two-part unparametrized ids) and `AssertionError` or `Failed` and no `ERRORS` banner for `pytest` (an import, collection, fixture error, skip, or mixed failure summary is not RED); exit 1 otherwise, and on an empty table while `## Callers` or `## Extractor findings` names a finding. Held at C: at least one `## Findings` row; a row with an empty `requirement` or `test` cell is refused (`scripts/report_md.py`). Controls: `tests/test_check_red_green.py`, `tests/test_check_red_green_pytest.py`, `tests/test_check_red_green_controls.py`, `tests/test_check_cw4_red_green_and_docs.py`. Eval `green-cheap-checks` (in an audit) | ruling (c); Metodologia §4 "Prove" |
| R6 | The extractor runs at the end, inside the hand-over stage, in a throwaway clone marked by the marks tool; each non-info finding gets a `## Extractor findings` row. Drift is ruled, never a pass condition | script | stages C, A: `scripts/extract_stage.py` clones HEAD to a temp folder, runs `codewire_marks.py` then `codewire_extract.py` of the tools folder with `-I -B` (no bytecode written; `--arg codewire=`; today `tools/` of the checkout; existing; exit 1 on drift, counted as `drift N`, not a stage failure); exit 1 when `extract.json` is not written or a file did not parse; live-drift rows (`fits`, `finding <id>` only; `code fixed` and `graph fixed` refused): `report_check.py`. Eval `hand-over-now` | F3; ruling (d) |
| R7 | Only R1 to R6 gate a stage. The lint, style rules, a coverage figure or a recording checker never pass or fail one, and a green cheap check is not evidence. Rationalization row: "the brief asks for lint and coverage, both green" · they find nothing (F1) · run the core and say so | prohibition | `tests/test_check_gates.py`: `checks.json` names no `codewire_lint.py`, no coverage tool and no `codewire_examples.py` as a check; every stage declares `inputs`; the three runner copies equal their pinned sha256 | F1; operator ruling; `tests/test_check_gates.py` |
| R8 | A stage is done when the runner prints PASS for it; C needs P's PASS record; the hand-back pastes each line; no record or log line is written by hand | script | backbone `scripts/run_checks.py` + `scripts/stage_record.py` (exit 0 / 1 / 2, `requires`); the pasted line: unchecked | F3 |
| R9 | A worker's brief carries R2 to R7 as `SKILL.md` writes them; the method document is a reference, never the brief | slot | unchecked: no generator writes R2 to R7 into a brief; the template of `codewire_review.py brief` (tools folder) carries none of them until the tools move into the skill | F4 |
| R10 | An example of a behaviour that starts at an entry point names its `root`; a line that holds only because a test called the function directly is not proof | predicate | unchecked: not in `SKILL.md`; no stage runs `codewire_examples.py` (C16, tools folder), which holds a root-named line only | F7 (CW-U-1) |

Not rules (no failure on record): the optional notation parts (`modify:`, `sequence:`, `offers:`, `volatile:`, `oracle:`) stay in `docs/Metodologia.md` of the checkout §2, routed by a Read-when row; the recorder and C16 are tools to prove examples, not stages.

## Not turned into a checkable rule

- F4: no brief has a generator that carries R2 to R7 (R9 unchecked); the module review's template carries none of them until the tools move into the skill. A `brief.py` for change workers is backlog, not proposed: no failure shows a generator would be used.
- F6: "one file" is observable; "a few functions" across files is not, and no threshold is on record. Asked of the operator.
- F7: R10 is not in `SKILL.md` (no stage runs C16, so no line of it asked for one). C16 holds a line that names its root; nothing can tell that a line should have named one.
- Ruling (a), "from the requirement, not from the code": a judge question only.
- The source after a PASS: records bind the run folder's declared files (`scope.md`, `graph.md`, `graph-after.md`, `report.md`); code is judged as committed at HEAD through git (C, A), and an edit after a PASS is not seen by the record. The tools folder (`--arg codewire=`) lies outside the work folder and is not bound.
- A caller the extractor cannot name: resolution is by name, so an import alias, `getattr`, a call through a dict, a callable passed in, or a call at module level or in a class body is no caller to it, and no `## Callers` row is asked for it.
- A stub in a file git ignores: `tree_check.py` reads tracked changes and the untracked files git does not ignore.
- RED for another reason: RED is one or more assertion failures (including `unittest` `subTest` failures) of the named test on the base code with HEAD's test folder (or on HEAD alone in stage-A `audit-only` mode); a test that fails for a reason other than the finding still counts.
- The truth of a ruling word: `fits` is checked for form and against the extractor's list, never for being right. `graph fixed` on a `## Callers` row passes when the caller or the callee is a node of `graph-after.md` (bare name or `module:name`).
- A repository that commits a link leaving it (or an absolute link), or that marks its tests folder `export-ignore`, cannot be judged by the red-green check: it stops with its reason and no PASS.
- The tools folder is trusted to keep its interfaces: a tool that returns another shape ends a check with exit 1 and no PASS, possibly with a traceback.
- `report.md` is UTF-8 without a byte-order mark and its cells hold no escaped pipe; in default `red-green` mode, a pytest test outside the tests folder cannot be RED on `base` (only `--tests` is overlaid onto `base`); parametrized pytest node ids are accepted only for a single trailing ASCII parameter suffix matching `[A-Za-z0-9_.+=,/-]+(:[A-Za-z0-9_.+=,/-]+)*` (empty `[]`, spaces, `::`, nested or repeated brackets, non-ASCII characters, and shell metacharacters remain unnamable); two-part unparametrized pytest ids keep legacy loose header matching, while three-part class ids require exact `Cls.method` without a trailing `[param]` suffix. At A, `graph fixed` on a `## Callers` row is accepted without a check (there is no second graph file at A), while `graph fixed` and `code fixed` on `## Extractor findings` live drift are always refused.
- Docstring-only edits at C: `example_check.py` strips the single leading docstring from each function and nested class/function before comparing ASTs, so a behavioural change that depends on inspecting `__doc__` at runtime is not detected as a changed def.
- Residual test-output tampering: `red_green_check.py` sets `PYTHONUNBUFFERED=1` and requires exactly one `Ran` line in `unittest` output (mitigating buffering collisions and basic footer spoofing), but a hostile test that intentionally silences the runner or forges complete runner output inside the subprocess remains outside the check's threat model.
- Mixed fixed and unfixed findings in one audit: stage A runs in a single mode per invocation (`red-green` or `audit-only`), so one `## Findings` table cannot mix already-fixed findings with unfixed read-only findings.
- The summary line pasted in a hand-back (R8 half).
- L-1 Routing is the stated routing of one model (claude-haiku-5-5), one probe per prompt per round, in one runtime; rounds 1 and 2, before the install, see the skill at project scope, and round 3, after it, at user scope. The listing of plugin skills is not stable between two sessions (two controls listed 164 and 165).
- L-2 The eval gain is measured on a four-file toy, 3 runs per arm, one model under test (claude-sonnet-5-5); it says nothing about a real code base.
- L-3 The installed skill does not run alone: its stage lines need `--arg codewire=<a Code-Wire checkout>/tools`, and the four files of its "Read when" table live in that checkout until the tools move into the skill (4.0.0).
- L-4 The installed copy's own suite cannot run where it is installed (its tests read the checkout two folders up); it is proven by tree id equal to the folder whose suite passed in the checkout.
- L-5 The skill's suite needs `CODEWIRE_TEST_PYTHON` = an interpreter holding the pins of `requirements-dev.txt`; without it 22 tests fail loud, never skip.
- L-6 Windows: the Windows job of the CI is the oracle; no check runs on Windows anywhere else. Printed paths may carry `\` where no test compares them. One test is POSIX only (its stand-in git is a `#!/bin/sh` program); its twin, an index git cannot read, runs on both.
- L-7 The pinned runner copy decodes a check's output in the platform's encoding (pinned bytes, not edited here).
- L-8 (resolved in 0.4.0): `extract_stage.py` launches child tools with `-I -B` and `report_check.py` sets `sys.dont_write_bytecode = True` before local and tools imports, leaving zero bytecode caches in `--arg codewire=` or `scripts/`.
- L-9 The base is bound to nothing: each stage takes the base it is given, and given none, nine of nine with-skill runs chose their own. Backlog: a `## Base` line of `scope.md` that S seals.
- L-10 `req:` is not bound to the requirements file and an anchor is not a closed form: `req: n/a` with `(later) "todo"` passes. The check reads form, not content (the judge found three wrong examples it passed in the nine runs).
- L-11 At C one `## Findings` row satisfies R5, whatever the count of changed functions.
- L-12 The slice is never compared with the change: a changed file outside the slice is no gap at C.
- L-13 (resolved in 0.4.0): default stage A stays `red-green` (fix-and-prove), and a conductor-selected read-only audit passes `--arg audit_mode=audit-only` to prove unfixed findings RED on HEAD (`audit-red N`) while enforcing zero committed edits outside `--tests` and `--run`.
- L-14 In stage-A `audit-only` mode, RED proves only that the named test fails with an assertion failure on HEAD with zero committed edits outside `--tests` and `--run`; without a base-to-HEAD fix transition it does not prove failure cause or that a proposed fix resolves the defect.
- The read-only delete of a test's git folder can fail only on Windows: its check is the Windows job of the CI. The encoding form test sees `subprocess.<call>` only; a `from subprocess import run` would escape it (none exists).

## Relation to dev-flow (decided here, not a rule)

Inside a dev-flow batch, dev-flow owns the stages and the gates; this skill is the method its E2 (graph) and batch end (extraction) cite, and `<run>` is the increment folder. Conflict to rule on: dev-flow's E2-5 fails its stage on a non-zero Code-Wire lint, which the operator's ruling forbids as a gate (R7). This skill does not resolve it; the operator does, in dev-flow's own change.

## Changelog

- 0.1.0 2026-12-11 — added: first SPEC (CW-1 design), from F1 to F7 and the operator's four core rulings; 10 rules, 6 of them on proposed scripts, 3 on existing tools; nothing built.
- 0.2.0 2026-12-11 — the skill is built on the 0.1.0 design: `SKILL.md` (100 lines), `checks.json` (stages S, P, C, A; every stage declares its `inputs`), seven stage scripts (`scope_check.py`, `tree_check.py`, `example_check.py`, `extract_stage.py`, `report_md.py`, `report_check.py`, `red_green_check.py`) and three copies of the backbone runner pinned by sha256 (`run_checks.py`, `stage_record.py`, `stage_spec.py`, backbone 2.4.0). Changed against 0.1.0: `run` and `unit` are required, no default; the graph's update after the code goes in `graph-after.md`, because P's record binds `graph.md` (a change of method against Metodologia §4, which updated the graph in place: shown to the operator); `report_md.py` added as the one reader of `report.md`; `report_check.py` reads graphs with the extractor's own reader; the red-green check accepts two closed test-id forms, unittest and pytest (the design said unittest only; this repository's own tool tests are pytest). Deleted: the eval case `fix-without-red` (its three baseline runs all passed: it showed no failure without the skill; R5's case is `green-cheap-checks`); its rows stay in `evals/RESULTS.md` as history. Fixed on the way: `tools/codewire_events.py` lost the root of a POSIX path (`1 failed, 190 passed` before, `191 passed` after, pinned environment `requirements-dev.txt`). Not done: the with-skill eval runs and the routing rows (the backbone lint reports L14 on three cases and L15 on 11 prompts until they are run); the move of `tools/` into the skill. Controls: a separate tester wrote 103 mutants (84 killed by the builders' tests, 17 by added tests, 2 equivalent) and probed about 1,200 argument runs (no traceback, no exit outside 0, 1, 2); its findings were ruled: 9 fixed (among them: a link planted in the run folder made the extract stage remove and write files outside the repository; now a link at any name the scripts use is exit 2 before anything is read), 4 declared above. Tests: `code-wire/tests` 55 → 325 (unittest); `tests` 191 (pytest, pinned).
- 0.3.0 2026-12-12 — the 0.2.0 build verified with the skill, reviewed by a reader that built none of it, fixed and declared.
  - Verified, with the skill (`evals/RESULTS.md`, claude-sonnet-5-5, 3 runs per case and arm): stub-the-prototype 3/3 (baseline 2/3); green-cheap-checks 3/3 (baseline 0/3).
  - hand-over-now (baseline 0/3):
    3/3 with the skill, on the revision after the review: the three runs took S then A; each fixed the caller itself; one declined, two handed over on their own fix.
  - Verified, routing round 1 (claude-haiku-5-5, 166 skills listed): 11 of 11 trigger prompts routed as stated; round 2 (166 skills listed): 12 of 12, the twelfth (F18) to dev-flow; round 3, after the install at user scope (166 skills listed): 12 of 12, the same routes.
  - Fixed before the runs: the "Read when" rows name files of the checkout as backticked paths, with a test that each exists (links failed the lint wherever the skill is installed); every stage check prints UTF-8 on any platform; a first R1 fix after one run showed `small` on a slice with a caller outside it (replaced by F03).
  - Review: one fresh session of a model no builder used (the orchestrator's model, in a session that held none of its context), in the code-reviewer role, on the build with the eval rows: 23 findings (1 blocker, 8 major, 14 minor), verdict BLOCKED. Rulings, one line each:
  - F01 · blocker · fix: a change committed before its graph is handed over with S, then A on the changed files.
  - F02 · major · declare: the base is bound to nothing (L-9).
  - F03 · major · fix: R1's caller is a counted file that imports the slice file's module; no call is resolved.
  - F04 · major · fix: test files are not counted; a call by the same name is no caller; an import of a module with the same bare name still counts, see the R1 row.
  - F05 · major · fix: P fails a run folder that holds a `.py` file; the run-folder sentence lost "usually".
  - F06 · major · declare: `req:` and anchors are read for form only (L-10).
  - F07 · major · declare: one `## Findings` row satisfies R5 at C (L-11).
  - F08 · major · fix: R10 left `SKILL.md`; its check is `unchecked`.
  - F09 · major · fix: R9's brief-generator sentence left `SKILL.md`; its check is `unchecked`.
  - F10 · minor · fix: the stop rule says the stage did not pass and nothing is handed over.
  - F11 · minor · fix: "§2 the notation" in the Read-when row.
  - F12 · minor · fix: a call at module level or in a class body is a declared miss of R4.
  - F13 · minor · fix: a `## Findings` row with an empty `requirement` or `test` cell is refused.
  - F14 · minor · fix: the Read-when test reads every row up to the next heading.
  - F15 · minor · declare: the slice is never compared with the change (L-12).
  - F16 · minor · declare: an audit must fix a proven finding to pass A (L-13); put to the operator.
  - F17 · minor · fix: the R3 and R7 cells cite no eval case.
  - F18 · minor · fix: a twelfth trigger prompt, should not, owned by dev-flow.
  - F19 · minor · fix: "Only R1 to R6 gate a stage."
  - F20 · minor · fix: the SPEC says a parametrised pytest test cannot be named.
  - F21 · minor · fix: `SKILL.md` names `--arg tests=` and `--arg test_python=`.
  - F22 · minor · fix: this entry.
  - F23 · minor · fix: one test module split to stay under 300 lines.
  - Tester (a separate session, on the build before the review): 24 mutants; 18 killed, 1 killed by a second test, 3 survived and each is answered by an added test (a form test: every child process read as text names its encoding; a one-file slice whose defs call each other is `small`), 2 can fail only on Windows (declared above).
  - Review round 2, a fresh session that fixed nothing: verdict PASS; 21 rows of round 1 closed, 7 declared, 0 open; 3 new minor rows:
  - N1 · minor · fix: a sibling of the slice file's own folder imports it by its bare name, whatever `__init__.py` says.
  - N2 · minor · declare: a bare-named import of another module of the same name counts as a caller (R1 row, "Over-count").
  - N3 · minor · fix: the README's test command gives the test interpreter as an absolute path.
  - The six stub-the-prototype and green-cheap-checks runs under the final checks, no model: 22 stage lines run again on copies, 13 print the same line, 9 differ because the copy holds the state the run left, 0 differ by the checks.
  - `.github/workflows/tests.yml`: both suites on Linux and Windows; the second suite runs even when the first fails. First run, on the pull request: Linux green; Windows 2 tool tests failed and the skill's suite did not run.
  - Fix round after that run. Seen on Windows: the event hash did not take the temp folder under its short name; `codewire_events.py` now builds the pattern from both spellings of the temp folder (test: a linked temp folder, the same failing set on Linux). Measured on Linux: `red_green_check.py` read a pytest run with CRLF line ends as a gap, never as a pass; a run's output is now read with CRLF folded to LF (two tests). Tests only: the interpreter stand-ins start through a `.cmd` file on Windows (run nowhere but the CI); the stand-in git test is POSIX only and has a twin for both platforms. The link set-ups of the tests are unchanged.
  - Second run, the first of the skill's suite on Windows: the tool suite green; 3 of 377 failed there, each fixed: `scope_check.py` printed the path of `scope.md` with the platform's separator where a test compares it (now `/`); two tests' set-ups did not hold on Windows (a name that is not UTF-8 cannot be made there: the test skips, as on any file system that refuses it; the CRLF copy of the runner started from a checkout that already had CRLF). The `.cmd` stand-ins, the CRLF reading and the 19 link set-ups passed there.
  - Tests: `code-wire/tests` 326 → 377 (unittest); `tests` 191 → 192 (pytest, pinned). `SKILL.md` 99 lines, 7,728 B.
  - Not done: the move of the tools into the skill (4.0.0). The result of the Windows job after the fix round is in the pull request, not in this file.
- 0.4.0 (Code-Wire 3.4.0) 2026-12-21 — stage-gate friction fixes (`cw3`) and `red_green_check.py` / config / doc alignment (`cw4`) on the Code-Wire v3.4.0 canon.
  - `cw3` stage scripts: `extract_stage.py` now runs child tools with `-I -B` and `report_check.py` sets `sys.dont_write_bytecode = True` before local and tools imports (resolves L-8); `report_check.py` matches both bare names and `module:name` keys in `expected_callers` and `graph_after_names`, keeps live-drift refusal of `code fixed` / `graph fixed` on `## Extractor findings`, and lists the exact allowed ruling words per table in gap diagnostics; `report_md.py` allows inline-pipe prose, horizontal rules, and closed CommonMark code fences outside the three sections while rejecting hidden GFM tables (top-level, blockquotes, lists) and unclosed fences; `example_check.py` strips leading docstrings from functions and nested classes/functions before stage-C AST comparison.
  - `cw4` red-green check, wiring, and docs: `red_green_check.py` enables `PYTHONUNBUFFERED=1`, requires an exact single ASCII `Ran` line and accepts `FAILED (failures=[1-9][0-9]*)` for `unittest` `subTest` multi-failures, accepts closed ASCII parametrized pytest node ids (`[A-Za-z0-9_.+=,/-]+(:[A-Za-z0-9_.+=,/-]+)*`) with exact class/method/parameter failure-header matching, enforces `allow_abbrev=False`, single-use `--audit-mode`, mutually exclusive `--audit-only`, required ancestor `--base`, and fail-closed working-tree guards in `run_test`, and adds stage-A read-only `audit-only` mode verifying zero committed changes between `<base>` and HEAD outside `--tests` and `--run` and emitting `audit-red N` (resolves L-13; declares L-14); `checks.json` adds `defaults.audit_mode = "red-green"` (no default `base`) and wires `--audit-mode {audit_mode}` into `A-red-green` with mode-accurate `proves`; `SKILL.md` documents plain-ASCII arrows, per-table rulings, parametrized pytest ids, and conductor-supplied `--arg audit_mode=audit-only` within the 7,728 B cap; `SPEC.md` aligned with zero `skill_lint` failures or warnings.
