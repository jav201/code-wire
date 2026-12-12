"""stage_spec — checks.json as run_checks.py reads it: its shape rules, `fill`, and the hash of a stage's inputs.

Not a command: stage_record.py and run_checks.py import it. It imports no sibling module.

Shape rules (a failure is exit 2 in the runner, nothing runs): spec_error(spec, stages) returns "" or ONE text.
  records, log        strings            log_args  a list of strings, never skill or python
  defaults            an object that does not define skill or python
  per stage "unit"    a string           "requires"  a list of stage ids; needs "records"
  with "records"      a stage id matches UNIT
  per stage "inputs"  the files and folders, relative to --workdir, that the stage judges:
                      a list of non-empty strings, placeholders filled by `fill` as in argv; an entry may not
                      name {skill} or {python}, hold `·`, a control character or a lone surrogate. With "records" EVERY stage
                      declares `inputs`; without "records" none does. `[]` (judges no file of the work
                      folder) is refused on a stage that another stage names in "requires".

A filled input (plan_inputs) is a plain relative path: parts split on `/`, none empty, `.` or `..`; no leading
`/`, no `\\`, no control character. The spelling is not normalised, because it enters the hash. Two inputs that
are equal or one inside the other, and an input that equals, holds or lies inside a guarded path (the records
folder, the log file, the --json file), are refused: ValueError. A placeholder with no value is NeedsValue
(a KeyError whose `.template` names the entry).

digest(root, files): sha256 hex, files sorted by POSIX path relative to root; for each: path, NUL, the bytes
with CRLF turned into LF, NUL. It is the ONE hash function: skill_hash (stage_record.py) and the inputs hash
both use it. OSError when a file cannot be read.

inputs_hash(workdir, pairs) -> (hex, fault); never raises. pairs = plan_inputs output. A declared file is
hashed under its declared path; a declared folder contributes every counted file under `<declared>/<rel>`,
walked with os.scandir and never through a link. `hashed` decides which names count: a dot file or folder,
`__pycache__`, a name ending `~` or `.pyc` are left out, a declared path never is. The fault names the
template, never the path, and is the first in declared order: `input <t> is missing` · `goes through a
symbolic link` · `holds a symbolic link` · `is not a regular file or a folder` (never opened: no hang on a
FIFO) · `holds no file that counts` · `cannot be read` · `holds a name that is not UTF-8`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
RESERVED = ("skill", "python")
NEVER_IN_INPUT = re.compile(r"\{(skill|python)\}|·|[\x00-\x1f\x7f\ud800-\udfff]")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class NeedsValue(KeyError):
    """A placeholder of an input has no value; `.template` is the entry that holds it."""

    def __init__(self, key: str, template: str):
        super().__init__(key)
        self.template = template


def no_twice(items: list) -> dict:
    out: dict = {}
    for k, v in items:
        if k in out:
            raise ValueError(f"checks.json gives the key {k!r} twice")
        out[k] = v
    return out


def parse_checks(raw: bytes):
    """checks.json bytes -> the parsed value; ValueError on bad UTF-8 or JSON, or a key twice in one object."""
    return json.loads(raw.decode("utf-8"), object_pairs_hook=no_twice)


def fill(arg: str, values: dict) -> str:
    return re.sub(r"\{([a-z_]+)\}", lambda m: values[m.group(1)], arg)


def is_strs(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def skipped_dir(name: str) -> bool:
    return name.startswith(".") or name == "__pycache__"


def hashed(rel: Path) -> bool:
    """rel is relative to the folder walked: False for a dot or __pycache__ folder, a dot, `~` or `.pyc` file."""
    if any(skipped_dir(d) for d in rel.parts[:-1]):
        return False
    name = rel.name
    return not (name.startswith(".") or name.endswith(("~", ".pyc")))


def combine(items: list) -> str:
    h = hashlib.sha256()
    for rel, data in sorted(items):
        h.update(rel.encode("utf-8") + b"\0")
        h.update(data.replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def digest(root, files: list) -> str:
    """sha256 of the named files (paths relative to root) by path and bytes, CRLF as LF."""
    return combine([(rel, (Path(root) / rel).read_bytes()) for rel in files])


def shape_error(stages: dict) -> str:
    """A malformed checks.json is a usage error, never a pass or a crash."""
    for sid, st in stages.items():
        for c in (st.get("checks", []) if isinstance(st, dict) else [None]):
            argv = c.get("argv") if isinstance(c, dict) else None
            if not isinstance(c, dict) or not isinstance(c.get("id"), str):
                return f"stage {sid}: each check needs an id and a non-empty argv list of strings"
            if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
                return f"stage {sid}: each check needs an id and a non-empty argv list of strings"
    return ""


def top_error(spec: dict) -> str:
    for key in ("records", "log"):
        if key in spec and not isinstance(spec[key], str):
            return f"{key} must be a string"
    if "log_args" in spec:
        if not is_strs(spec["log_args"]):
            return "log_args must be a list of strings"
        if any(k in RESERVED for k in spec["log_args"]):
            return "log_args may not name skill or python (a path would land in the log)"
    defaults = spec.get("defaults", {})
    if not isinstance(defaults, dict):
        return "defaults must be an object"
    if any(k in defaults for k in RESERVED):
        return "defaults may not define skill or python (reserved)"
    return ""


def stage_error(sid: str, st: dict, stages: dict, has_records: bool) -> str:
    if "unit" in st and not isinstance(st["unit"], str):
        return f"stage {sid}: unit must be a string"
    if has_records and not UNIT.fullmatch(sid):
        return f"stage {sid}: with records, a stage id matches [A-Za-z0-9][A-Za-z0-9._-]*"
    req = st.get("requires", [])
    if not is_strs(req):
        return f"stage {sid}: requires must be a list of strings"
    if req and not has_records:
        return f"stage {sid}: requires needs records in checks.json"
    for r in req:
        if r not in stages:
            return f"stage {sid}: requires {r!r}, which is not a stage"
    return ""


def inputs_error(sid: str, st: dict, stages: dict, has_records: bool) -> str:
    if "inputs" not in st:
        return f"stage {sid}: with records, a stage declares inputs" if has_records else ""
    if not has_records:
        return f"stage {sid}: inputs needs records in checks.json"
    ins = st["inputs"]
    if not is_strs(ins) or not all(ins):
        return f"stage {sid}: inputs must be a list of non-empty strings"
    for e in ins:
        if NEVER_IN_INPUT.search(e):
            return f"stage {sid}: input {e!r} may not name {{skill}} or {{python}}, hold · or a control character"
    if not ins and any(sid in s.get("requires", []) for s in stages.values()):
        return f"stage {sid}: inputs [] on a stage that another stage requires"
    return ""


def spec_error(spec: dict, stages: dict) -> str:
    problem = top_error(spec)
    for sid, st in stages.items():
        problem = problem or stage_error(sid, st, stages, "records" in spec)
    for sid, st in stages.items():
        problem = problem or inputs_error(sid, st, stages, "records" in spec)
    return problem


def plain_path(t: str, rel: str) -> None:
    parts = rel.split("/")
    if "\\" in rel or CONTROL.search(rel) or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"input {t} filled as {rel!r} is not a plain relative path")


def inside(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def plan_inputs(templates: list, values: dict, workdir, guarded: list) -> list:
    """[(template, filled path)] or NeedsValue / ValueError; nothing is read from disk."""
    pairs = []
    for t in templates:
        try:
            pairs.append((t, fill(t, values)))
        except KeyError as e:
            raise NeedsValue(e.args[0], t) from None
    for t, rel in pairs:
        plain_path(t, rel)
    for i, (t, rel) in enumerate(pairs):
        for t2, rel2 in pairs[:i]:
            if inside(rel, rel2):
                raise ValueError(f"inputs {t2} and {t} are equal or one lies inside the other")
    base = os.path.abspath(workdir)
    for t, rel in pairs:
        for g in guarded:
            if inside(os.path.join(base, rel).replace(os.sep, "/"), os.path.abspath(g).replace(os.sep, "/")):
                raise ValueError(f"input {t} holds or lies inside the records folder, the log or the --json file")
    return pairs


def walk(base: str, rel: str) -> tuple:
    """(counted files of the folder rel, as paths relative to base, fault phrase)."""
    files, stack = [], [rel]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(os.path.join(base, cur)) as it:
                entries = sorted(it, key=lambda e: e.name)
            kinds = [(e, None if e.name.startswith(".") else stat.S_IFMT(e.stat(follow_symlinks=False).st_mode))
                     for e in entries]
        except OSError:
            return [], "cannot be read"
        for e, mode in kinds:
            sub = f"{cur}/{e.name}"
            if mode is None or (stat.S_ISDIR(mode) and skipped_dir(e.name)):
                continue
            if not stat.S_ISDIR(mode) and not hashed(Path(sub[len(rel) + 1:])):
                continue
            try:
                sub.encode("utf-8")
            except UnicodeEncodeError:
                return [], "holds a name that is not UTF-8"
            if stat.S_ISDIR(mode):
                stack.append(sub)
            elif stat.S_ISLNK(mode):
                return [], "holds a symbolic link"
            elif not stat.S_ISREG(mode):
                return [], "is not a regular file or a folder"
            else:
                files.append(sub)
    return files, "" if files else "holds no file that counts"


def collect(base: str, rel: str) -> tuple:
    """(files, fault phrase) of one declared input; a link anywhere on its path is a fault."""
    try:
        rel.encode("utf-8")
    except UnicodeEncodeError:
        return [], "holds a name that is not UTF-8"
    path, mode = base, 0
    for part in rel.split("/"):
        path = os.path.join(path, part)
        try:
            mode = stat.S_IFMT(os.lstat(path).st_mode)
        except (FileNotFoundError, NotADirectoryError):
            return [], "is missing"
        except (OSError, ValueError):
            return [], "cannot be read"
        if stat.S_ISLNK(mode):
            return [], "goes through a symbolic link"
    if stat.S_ISREG(mode):
        return [rel], ""
    if stat.S_ISDIR(mode):
        return walk(base, rel)
    return [], "is not a regular file or a folder"


def inputs_hash(workdir, pairs: list) -> tuple:
    """(sha256 hex, "") or ("", "input <template> <fault>"); never raises."""
    base, items = str(workdir), []
    for t, rel in pairs:
        files, why = collect(base, rel)
        try:
            items += [] if why else [(f, Path(base, f).read_bytes()) for f in files]
        except (OSError, ValueError):
            why = "cannot be read"
        if why:
            return "", f"input {t} {why}"
    return combine(items), ""
