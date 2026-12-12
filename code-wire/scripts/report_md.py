"""report_md.py: the one reader of a run's report.md, shared by report_check.py and red_green_check.py.

  read(path) -> (tables, gaps)

The headings `## Callers`, `## Extractor findings` and `## Findings` each appear exactly once. Under each stands the line `none.`
or one table whose header is the closed one below. Cells are trimmed and backticks dropped. `tables` maps each heading to a
list of dicts keyed by the header cells (an empty list for `none.`); `gaps` is a list of strings, one fault each.
Other headings and prose are allowed outside the three sections; a `|` line outside the three tables is a gap.
"""
import re

HEADERS = {
    "Callers": ("caller", "callee", "ruling"),
    "Extractor findings": ("where", "kind", "ruling"),
    "Findings": ("id", "requirement", "test"),
}
HEADING = re.compile(r"^#{1,6}\s")
SEPARATOR = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")


def cells(line):
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [c.strip().replace("`", "") for c in text.split("|")]


def split_sections(lines):
    """-> ({name: [(lineno, text)]}, [line numbers of `|` lines outside the three sections], gaps)."""
    sections, outside, gaps, current = {}, [], [], None
    for n, raw in enumerate(lines, 1):
        line = raw.rstrip()
        if HEADING.match(line):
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
        elif "|" in line:
            outside.append(n)
    return sections, outside, gaps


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
    sections, outside, gaps = split_sections(text.splitlines())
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
