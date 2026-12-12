---
name: code-wire
description: Code-Wire — function map of a change, module audit with examples ("auditar con ejemplos"), real callers, failing tests. Use when the operator asks for Code-Wire, a function map before code, or a module audit with examples written from the requirements. Not for a batch in increments (use dev-flow), a change in one file (no skill), a bug hunt (use diagnose), one test-first fix (use tdd), UI mock-ups (use prototype) or refactoring ideas (use improve-codebase-architecture).
---

# Code-Wire

The checks compute done: each example holds, each real caller is read, each finding has a test that is red on base and green on HEAD. Nothing is typed.

## Stage lines

Run each stage from the repository root:

```bash
python3 -I -B <skill>/scripts/run_checks.py --skill <skill> --stage S --arg run=<run> --arg unit=<unit> --arg codewire=<folder of codewire_extract.py>
python3 -I -B <skill>/scripts/run_checks.py --skill <skill> --stage P --arg run=<run> --arg unit=<unit> --arg codewire=<folder> --arg base=<rev>
python3 -I -B <skill>/scripts/run_checks.py --skill <skill> --stage C --arg run=<run> --arg unit=<unit> --arg codewire=<folder> --arg base=<rev>
python3 -I -B <skill>/scripts/run_checks.py --skill <skill> --stage A --arg run=<run> --arg unit=<unit> --arg codewire=<folder> --arg base=<rev>
```
- **S Scope**: the slice in `<run>/scope.md` spans more than one file with code; FAIL `small` = stop, the method is not used (R1).
- **P Prototype** (after S): only `<run>/` differs from `base`; every line of `<run>/graph.md` is read; each node has `req:` and an example with an anchor (R2, R3).
- **C Change, the hand-over** (after P, the change committed): each changed function has a node; the extractor runs on HEAD; each caller and drift has a ruling row; each finding's test is RED on base, GREEN on HEAD (R3 to R6).
- **A Audit** (after S): as C, with every function of the slice in place of the changed ones.

- R8: A stage is done when its line prints PASS. It needs the PASS record of the stage it follows. Paste each summary line in the hand-back.
- NEVER write a record or a `steps.log` line. [case: F3, the extractor ran in 0 of 12 increments while only prose asked for it]
- Use the `base` the conductor gives. [case: 4 of 5 runs picked their own base]
- Stop rule: after 3 runs with one check still failing, stop and take the line to the operator.

## Run folder

`run` and `unit` have no default. `run` is usually `.code-wire/<unit>`; in a dev-flow batch, the increment folder.

| File | Written by | Holds |
|---|---|---|
| `scope.md` | agent | `## Slice`, then `` - `<path>` `` lines |
| `graph.md` | agent | the nodes; frozen after P |
| `graph-after.md` | agent | the graph's update after P |
| `report.md` | agent | three tables, below |
| `extract/` | `extract_stage.py` | the extractor's run |
| `stages/`, `steps.log` | runner | records, log lines |

In `report.md`, each heading comes once, with one table or the line `none.`:
- `## Callers`: `caller | callee | ruling`.
- `## Extractor findings`: `where | kind | ruling`.
- `## Findings`: `id | requirement | test`. A test is a unittest id (`package.module.Class.test`) or a pytest node id (`path/test_file.py::test_name`); any other form is refused.

Rulings: `fits`, `finding <id>` (a `## Findings` row), `code fixed`, `graph fixed`. Add no other column.

## Stages

**S — Scope.** Goal: a slice the method fits.
- R1: The method needs a slice that spans more than one file with code. Write the slice in `scope.md`. On a one-file change, S fails `small`: stop there and say the method is not used. Check: `scope_check.py`. [case: F6, the method was asked for on one script, where it costs more than it finds]
- Done when its stage line prints PASS.

**P — Prototype.** Goal: the change as a graph, before any code.
- R2: The prototype is the graph only. Write `graph.md` in the run folder. No file outside the run folder changes or appears: no stub, no mark, no declaration. Check: `tree_check.py`. [case: three agents wrote empty stubs so the marks had a def]
- R3: Each node has `req:` with a requirement id and at least one `examples:` line with an anchor (a value in backticks or quotes). Write each example from the requirement, not from the code. The parser must read every line. Check: `example_check.py`. [case: 60 of 78 extractor findings were lines the tools did not read]
- R10: An example of a behaviour that starts at an entry point names its `root`. A line that holds only because a test called the function directly is not proof. Check: C16 (`codewire_examples.py`). [case: F7]

| Excuse | Reality | Do instead |
|---|---|---|
| "The extractor needs a def" | A new node with no def is `no def` by design | Write the node. Leave the source alone. |

- Done when its stage line prints PASS. From then on, `graph.md` is frozen.

**C — Change, the hand-over.** Goal: the committed change, proven against its graph and its callers.
- Commit the change first. The extractor judges HEAD; an uncommitted file outside the run folder fails C.
- Write the update of the graph in `graph-after.md`. Do not edit `graph.md`: the edit refuses P's record, and C fails with `requires P`.
- R3: Each function changed since `base` has a node in `graph.md` or `graph-after.md`, with `req:` and an anchored example. Check: `example_check.py`.
- R6: The extractor runs inside this stage, on HEAD, in a throwaway clone. Give each finding whose kind does not start `info_` a row in `## Extractor findings`. Rule on drift; drift never passes a stage by itself. Check: `extract_stage.py`, `report_check.py`. [case: F3]
- R4: Read the real callers in the extractor report, also outside the slice. Give each caller a row in `## Callers`. Check: `report_check.py`. [case: one of four flow-test defects came from a caller in another file]
- R5: Each finding and each changed behaviour has a test that fails on `base` and passes on HEAD. RED is an assertion failure; an import error is not RED. Name the test in `## Findings`. Check: `red_green_check.py`. [case: green-cheap-checks baseline, 0 of 3 wrote a failing test for the defect each named]
- Done when its stage line prints PASS.

**A — Audit.** Goal: each function of a module checked against its requirements.
- Apply R3 to R6 as in C, to every function of the slice in place of the changed ones. Write `graph.md` and `report.md`.
- A finding named in `## Callers` or `## Extractor findings` needs its row and its test in `## Findings`.
- Done when its stage line prints PASS.

## What never gates

- R7: Only R3 to R6 gate a stage. The lint, style rules, a coverage figure and a recording checker never pass or fail a stage. A green cheap check is not evidence. Check: `tests/test_check_gates.py`. [case: F1, the agents ran the lint and other cheap checks, all green, and never made the recording]

| Excuse | Reality | Do instead |
|---|---|---|
| "The brief asks for lint and coverage, both green" | They find nothing [case: F1] | Run the core stages. Say that lint and coverage do not gate. |

## Briefing workers

- R9: A worker's brief carries R2 to R7 as written here. The method document is a reference; the brief holds the rules. For an audit by modules, write each brief with `codewire_review.py brief`. [case: F4, workers read their brief, not the method document]

## Read when

| File | Read when |
|---|---|
| [Metodologia](../docs/Metodologia.md) | the method; §2 the optional notation; §5 a change and an audit |
| [Notation-Grammar](../docs/Notation-Grammar.md) | writing a graph line |
| [Review-Method](../docs/Review-Method.md) | an audit by modules |
| [review_briefs](../tools/review_briefs.md) | the brief template of `codewire_review.py brief` |
