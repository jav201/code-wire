#!/usr/bin/env python3
"""run_checks — run one stage's checks from a skill's checks.json; print one summary line.

Usage:
  python3 run_checks.py --skill <skill-dir> --stage <id> [--workdir DIR]
                        [--arg key=value ...] [--json OUT] [--timeout SECONDS]
  python3 run_checks.py --skill <skill-dir> --list

checks.json: {"skill": "<name>", "stages": {"<id>": {"title": "...",
  "checks": [{"id": "...", "proves": "...", "argv": ["{python}", "{skill}/x.py", "{target}"]}]}}}
Optional keys (without them: no record, no log, no chain):
  top level  "records": "<template>" the folder of the stage records; "log": "<template>" a file that
             gets one line per run; "log_args": ["<key>"] argument keys whose values end that line
  per stage  "unit": "<template>" what the stage runs on (filled: [A-Za-z0-9][A-Za-z0-9._-]*);
             "requires": ["<id>"] stages whose PASS record this stage needs (needs "records")
             "inputs": ["<template>"] the files and folders, relative to --workdir, the stage judges; with
             "records" every stage declares it (`[]` only on a stage no other stage requires). Grammar, walk
             and hash: stage_spec.py. An input that is missing, a link, or unreadable fails the stage
             before any check runs; the inputs are hashed again after the checks, a change fails it.
Shape errors (exit 2, nothing runs): records, log or unit not a string; log_args or requires not a list
of strings; log_args naming skill or python; a requires entry that is no stage id; requires without
records; defaults defining skill or python; with records, a stage id outside the unit grammar, or a stage
without a valid `inputs`; inputs without records. A filled input that is not a plain relative path, that
overlaps another input or the records folder, the log or --json path: exit 2 (stage_spec.py).

Each check runs as an argument list without a shell, with a timeout (a timeout is a failure, never a
pass). A stage with no check fails. A check may print a last line `COUNTS {"n": 12}`.
Placeholders (argv, records, log, unit): {skill}, {python}, "defaults", then --arg key=value; a key with
no value is exit 2 and nothing runs. --arg skill/python are reserved; an --arg with a control character
is refused (a newline would forge a log line): exit 2.
Summary: <skill> <stage>[ <unit>][ <title>] · checks N ran · P pass · F fail[ · counts]
  [ · no check in stage][ · input <t> <fault> | · inputs changed during the run]
  [ · after R1, R2 | · R1 has no PASS record] · PASS|FAIL
Before the checks each required stage R is read with stage_record.stage_fault: `PASS requires R — ...`
or `FAIL requires R — <path> <fault>` (not counted in `checks N ran`); a failure fails the stage. Then the
stage's own inputs are hashed: on a fault no check runs (`checks 0 ran`, record FAIL, exit 1).
Record `<records>/<stage>[-<unit>].json` after every run (a FAIL overwrites a PASS), paths relative to
--workdir; its form: stage_record.py. Log line, appended: `<time> · <summary>[ · <key> <value> ...]`.
--json OUT writes the run, after the record and the log line; a path that cannot be written is exit 2
(`cannot write <path>`), the record and the log line already on disk. A log_args value may not be blank
(empty or only whitespace) or hold `·`: exit 2. A checks.json is code: run only a skill you trust.
Exit: 0 every check passed · 1 a check failed or the stage is empty · 2 usage or shape error, or a
record or log that cannot be written.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_record  # noqa: E402
import stage_spec  # noqa: E402
from stage_record import stage_fault  # noqa: E402,F401  (public: other scripts call run_checks.stage_fault)
from stage_spec import RESERVED, UNIT, fill, is_strs, shape_error, spec_error  # noqa: E402,F401


def counts_of(output: str) -> dict:
    lines = [ln for ln in output.strip().splitlines() if ln.startswith("COUNTS ")]
    if not lines:
        return {}
    try:
        return {k: v for k, v in json.loads(lines[-1][7:]).items() if isinstance(v, int)}
    except ValueError:
        return {}


def run_one(check: dict, values: dict, workdir: Path, timeout: int) -> dict:
    argv = [fill(a, values) for a in check["argv"]]
    start = time.monotonic()
    try:
        p = subprocess.run(argv, cwd=workdir, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, check=False)
        code, out = p.returncode, (p.stdout + p.stderr)
    except subprocess.TimeoutExpired:
        code, out = None, f"timeout after {timeout} s"
    except OSError as e:
        code, out = None, f"could not start: {e}"
    return {"id": check["id"], "proves": check.get("proves", ""), "argv": argv,
            "exit": code, "passed": code == 0, "seconds": round(time.monotonic() - start, 1),
            "counts": counts_of(out), "tail": out[-4000:],
            "info": [ln for ln in out.splitlines() if ln.startswith("INFO ")]}


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--skill", required=True)
    ap.add_argument("--stage")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--workdir", default=".")
    ap.add_argument("--arg", action="append", default=[], help="placeholder value, key=value")
    ap.add_argument("--json", help="write the run as JSON to this path")
    ap.add_argument("--timeout", type=int, default=600)
    return ap.parse_args(argv)


def load_spec(skill: Path) -> tuple:
    try:
        digest = stage_record.skill_hash(skill)
        spec = stage_spec.parse_checks((skill / "checks.json").read_bytes())
        stages = spec["stages"]
        if isinstance(stages, dict):
            problem = shape_error(stages) or spec_error(spec, stages)
        else:
            problem = "stages is not an object"
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as e:
        digest, spec, stages, problem = "", {}, {}, f"cannot read {skill / 'checks.json'}: {e}"
    return digest, spec, stages, problem


def arg_error(args: list[str]) -> str:
    for kv in args:
        key = kv.split("=", 1)[0]
        if "=" not in kv:
            return "--arg takes key=value"
        if key in RESERVED:
            return f"--arg {key} is reserved"
        if any(ord(c) < 32 or ord(c) == 127 for c in kv):
            return "--arg may not hold a control character"
    return ""


def unit_of(st: dict, values: dict) -> str:
    if "unit" not in st:
        return ""
    unit = fill(st["unit"], values)
    if not UNIT.fullmatch(unit):
        raise ValueError(f"unit {unit!r} does not match [A-Za-z0-9][A-Za-z0-9._-]*")
    return unit


def input_plan(spec: dict, stages: dict, stage: str, values: dict, workdir: Path, json_out: str) -> list:
    """The stage's inputs (kept); those of each required stage are filled now so a gap is exit 2."""
    guarded = [workdir / fill(spec["records"], values)]
    if "log" in spec:
        guarded.append(workdir / fill(spec["log"], values))
    if json_out:
        guarded.append(Path(json_out))
    for r in stages[stage].get("requires", []):
        stage_spec.plan_inputs(stages[r]["inputs"], values, workdir, guarded)
    return stage_spec.plan_inputs(stages[stage]["inputs"], values, workdir, guarded)


def make_plan(spec: dict, stages: dict, stage: str, values: dict, workdir: Path, json_out: str = "") -> dict:
    """Fill every template before anything runs: a gap here is a usage error."""
    plan = {"unit": unit_of(stages[stage], values), "record_path": None, "log_path": None,
            "log_vals": [], "needs": [], "inputs": None}
    for c in stages[stage].get("checks", []):
        for a in c["argv"]:
            fill(a, values)
    if "records" in spec:
        rdir = workdir / fill(spec["records"], values)
        plan["record_path"] = stage_record.record_path(rdir, stage, plan["unit"])
        for r in stages[stage].get("requires", []):
            plan["needs"].append((r, rdir, unit_of(stages[r], values)))
        plan["inputs"] = input_plan(spec, stages, stage, values, workdir, json_out)
    if "log" in spec:
        plan["log_path"] = workdir / fill(spec["log"], values)
        plan["log_vals"] = [(k, values[k]) for k in spec.get("log_args", [])]
        for k, v in plan["log_vals"]:
            if not v.strip() or "·" in v:
                raise ValueError(f"log arg {k!r} may not be blank or hold the character ·")
    return plan


def check_requires(skill: Path, plan: dict, values: dict, workdir: Path) -> list:
    out = []
    for r, rdir, runit in plan["needs"]:
        fault = stage_fault(skill, r, runit, rdir, values, workdir)
        if fault:
            print(f"FAIL requires {r} — {stage_record.record_path(rdir, r, runit)} {fault}")
        else:
            print(f"PASS requires {r} — stage {r} left a PASS record")
        out.append((r, not fault))
    return out


def list_stages(stages: dict, listing: bool) -> int:
    for sid, st in stages.items():
        print(f"{sid}\t{st.get('title', '')}\t{len(st.get('checks', []))} check(s)")
    if any(st.get("checks") for st in stages.values()):
        return 0 if listing else 2
    print("run_checks: no stage has a check", file=sys.stderr)
    return 1


def show(r: dict) -> None:
    print(f"{'PASS' if r['passed'] else 'FAIL'} {r['id']} ({r['seconds']} s) — {r['proves']}")
    shown = "\n".join(r["info"]) if r["passed"] else r["tail"].strip()[-1200:]
    if shown:
        print("    " + shown.replace("\n", "\n    "))


def hash_inputs(workdir: Path, plan: dict) -> tuple:
    return ("", "") if plan["inputs"] is None else stage_spec.inputs_hash(workdir, plan["inputs"])


def run_stage(a, skill: Path, loaded: tuple, values: dict, plan: dict) -> int:
    digest, spec, st = loaded
    workdir = Path(a.workdir)
    reqs = check_requires(skill, plan, values, workdir)
    before, note = hash_inputs(workdir, plan)
    results = [] if note else [run_one(c, values, workdir, a.timeout) for c in st.get("checks", [])]
    for r in results:
        show(r)
    if not note and hash_inputs(workdir, plan) != (before, ""):
        note = "inputs changed during the run"
    name = spec["skill"] if isinstance(spec.get("skill"), str) else skill.name
    line = stage_record.summary(name, a.stage, st.get("title", ""), results, plan["unit"], reqs, note)
    print(line)
    meta = {"skill": name, "stage": a.stage, "unit": plan["unit"], "title": st.get("title", ""),
            "summary": line, "requires": st.get("requires", []), "inputs_sha256": before}
    rec = stage_record.build_record(meta, results, digest)
    run = {"summary": line, "stage": a.stage, "results": results}
    problem = stage_record.write_outputs(plan, rec, a.json or "", run)
    if problem:
        print(f"run_checks: {problem}", file=sys.stderr)
        return 2
    return 0 if line.endswith("PASS") else 1


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    a = parse(sys.argv[1:] if argv is None else argv)
    skill = Path(a.skill).expanduser().resolve()
    digest, spec, stages, problem = load_spec(skill)
    problem = problem or arg_error(a.arg)
    if not problem and (a.list or not a.stage):
        return list_stages(stages, a.list)
    if not problem and a.stage not in stages:
        problem = f"no stage {a.stage!r}; stages: {', '.join(stages)}"
    values = {"skill": str(skill), "python": sys.executable}
    if not problem:
        values.update({k: str(v) for k, v in spec.get("defaults", {}).items()})
        values.update(kv.split("=", 1) for kv in a.arg if "=" in kv)
    plan = {}
    try:
        if not problem:
            plan = make_plan(spec, stages, a.stage, values, Path(a.workdir), a.json or "")
    except KeyError as e:
        problem = f"placeholder {e} has no --arg value"
    except ValueError as e:
        problem = str(e)
    if problem:
        print(f"run_checks: {problem}", file=sys.stderr)
        return 2
    return run_stage(a, skill, (digest, spec, stages[a.stage]), values, plan)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
