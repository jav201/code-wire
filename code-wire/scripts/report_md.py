"""report_md.py: the one reader of a run's report.md, shared by report_check.py and red_green_check.py.

  read(path) -> (tables, gaps)

The headings `## Callers`, `## Extractor findings` and `## Findings` each appear exactly once. Under each stands the line `none.`
or one table whose header is the closed one below. Cells are trimmed and backticks dropped. `tables` maps each heading to a
list of dicts keyed by the header cells (an empty list for `none.`); `gaps` is a list of strings, one fault each.
Other headings, prose (including inline `|`), horizontal rules, and closed fenced code blocks are allowed outside the three
sections; a hidden table or unclosed code fence outside the three tables is a gap.
"""
import re

HEADERS = {
    "Callers": ("caller", "callee", "ruling"),
    "Extractor findings": ("where", "kind", "ruling"),
    "Findings": ("id", "requirement", "test"),
}
HEADING = re.compile(r"^#{1,6}\s")
SEPARATOR = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")
OPEN_FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
CLOSE_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
LIST_ITEM = re.compile(r"^ {0,3}(?:[-+*]|\d{1,9}[.)])[ \t]")
CONTAINER_PREFIX = re.compile(r"^[ \t]*(?:>[ \t]*|(?:[-+*]|\d{1,9}[.)])[ \t]+)")
CM_LINE_RE = re.compile(r"\r\n|\n|\r")
GFM_SEP = re.compile(
    r"^(?:\|[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?"
    r"|:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)+\|?"
    r"|:?-+:?[ \t]*\|[ \t]*)$"
)


def _split_cm_lines(text):
    if not text:
        return []
    parts = CM_LINE_RE.split(text)
    if text.endswith(("\n", "\r")):
        parts.pop()
    return parts


def _open_fence(line):
    m = OPEN_FENCE.match(line)
    if not m:
        return None
    indent, marker, info = len(m.group(1)), m.group(2), m.group(3)
    if marker[0] == "`" and "`" in info:
        return None
    return marker[0], len(marker), indent


def _is_close_fence(line, fence):
    m = CLOSE_FENCE.match(line)
    if not m:
        return False
    marker = m.group(1)
    return marker[0] == fence[0] and len(marker) >= fence[1]


def _leading_spaces(line):
    return len(line) - len(line.lstrip(" "))


def _strip_outside_prefix(line):
    text = line
    while True:
        m = CONTAINER_PREFIX.match(text)
        if not m:
            break
        text = text[m.end():]
    return text.lstrip(" \t")


def cells(line):
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [c.strip().replace("`", "") for c in text.split("|")]


def split_sections(lines):
    """-> ({name: [(lineno, text)]}, [line numbers of hidden table lines outside the three sections], gaps)."""
    sections, outside, gaps = {}, set(), []
    current, fence, prev_pipe, in_table, in_list = None, None, None, False, False
    for n, raw in enumerate(lines, 1):
        raw_line = raw.rstrip("\r\n")
        line = raw.rstrip()
        if current is None and fence is not None:
            if fence[3] is not None and raw_line.strip() and _leading_spaces(raw_line) < fence[3]:
                fence = None
                in_list = False
            else:
                if _is_close_fence(raw_line, fence):
                    fence = None
                continue
        if HEADING.match(line):
            prev_pipe, in_table, in_list = None, False, False
            name = line[3:].strip() if line.startswith("## ") else None
            current = name if name in HEADERS else None
            if current in sections:
                gaps.append(f"line {n}: the heading `## {current}` appears twice")
                current = None
            elif current:
                sections[current] = []
            continue
        if current:
            sections[current].append((n, line))
            continue
        opened = _open_fence(raw_line)
        if opened is not None:
            list_indent = opened[2] if (in_list and opened[2] > 0) else None
            fence = (opened[0], opened[1], n, list_indent)
            prev_pipe, in_table = None, False
            continue
        if LIST_ITEM.match(raw_line):
            in_list = True
        elif raw_line.strip() and not raw_line.startswith((" ", "\t")):
            in_list = False
        stripped = _strip_outside_prefix(line)
        if not stripped:
            prev_pipe, in_table = None, False
            continue
        if stripped.startswith("|"):
            outside.add(n)
        if GFM_SEP.match(stripped):
            outside.add(n)
            if prev_pipe is not None:
                outside.add(prev_pipe)
            in_table = True
            prev_pipe = n
        elif in_table and "|" in stripped:
            outside.add(n)
            prev_pipe = n
        elif "|" in stripped:
            prev_pipe = n
        else:
            prev_pipe, in_table = None, False
    if fence is not None:
        gaps.append(f"line {fence[2]}: unclosed code fence")
    return sections, sorted(outside), gaps


def read_table(name, body):
    """-> (rows, gaps) for one section body."""
    lines = [(n, t.strip()) for n, t in body if t.strip()]
    head = HEADERS[name]
    if not lines:
        return [], [f"`## {name}` is empty: write `none.` or the table"]
    if lines[0][1] == "none.":
        extra = [n for n, _ in lines[1:]]
        return [], ([f"line {extra[0]}: `none.` with more lines under `## {name}`"] if extra else [])
    if cells(lines[0][1]) != list(head):
        return [], [f"line {lines[0][0]}: `## {name}` header must be exactly `{' | '.join(head)}`"]
    if len(lines) < 3 or not SEPARATOR.match(lines[1][1]):
        return [], [f"line {lines[0][0]}: `## {name}` table has no separator line, or no row (write `none.`)"]
    rows, gaps = [], []
    for n, text in lines[2:]:
        got = cells(text)
        if "|" not in text or len(got) != len(head):
            gaps.append(f"line {n}: not a row of `## {name}` ({len(head)} cells)")
        else:
            rows.append(dict(zip(head, got)))
    return rows, gaps


def parse(text):
    sections, outside, gaps = split_sections(_split_cm_lines(text))
    tables = {name: [] for name in HEADERS}
    for name in HEADERS:
        if name not in sections:
            gaps.append(f"missing the heading `## {name}`")
            continue
        rows, bad = read_table(name, sections[name])
        tables[name] = rows
        gaps += bad
    ids = [r["id"] for r in tables["Findings"]]
    gaps += ["`## Findings`: a row has an empty id" for i in ids if not i]
    gaps += [f"`## Findings`: the id {i} is given twice" for i in sorted({i for i in ids if i and ids.count(i) > 1})]
    gaps += [f"`## Findings`: the row {r['id'] or '(no id)'} has an empty {c} cell" for r in tables["Findings"] for c in ("requirement", "test") if not r[c]]
    gaps += [f"line {n}: a `|` line outside the three tables" for n in outside]
    return tables, gaps


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError) as e:
        return {name: [] for name in HEADERS}, [f"cannot read {path}: {type(e).__name__} (nothing to inspect)"]
    return parse(text)
