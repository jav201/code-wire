"""report_check.py: every caller and drift the extractor lists has a ruling row in report.md, and no row is invented (rules R4, R6).

  report_check.py --stage C|A --codewire <folder of codewire_extract.py> --run <relative run folder>

Reads {run}/report.md (through report_md.read) and {run}/extract/extract.json. Exit 0 no gap, 1 gaps, 2 usage. The cwd is the
repository root. Rulings are a closed list; a caller the extractor cannot see goes to `## Findings` with a test.
`graph fixed` on a Callers row (at C) passes when the caller cell or the callee cell is a node of graph-after.md: either node may
be the one that was corrected. The nodes come from `codewire_extract.parse_text`; a graph-after.md with unread lines is a gap. It is read only
when a Callers row says `graph fixed`.
"""
import argparse
import json
import os
import re
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import report_md  # noqa: E402
from extract_stage import check_repo, check_run, finish, usage  # noqa: E402
extract = None
CALLER_WORDS = ("fits", "code fixed", "graph fixed")
FINDING = re.compile(r"^finding (\S+)$")


def _is_qualname(name):
    return bool(name) and all(part.isidentifier() for part in name.split("."))


def _valid_nodes(nodes):
    return all(
        isinstance(n, dict)
        and isinstance(n.get("name"), str)
        and (n.get("module") is None or isinstance(n.get("module"), str))
        for n in nodes
    )


def _node_keys(nodes):
    keys = set()
    for node in nodes:
        name = node["name"]
        keys.add(name)
        mod = node.get("module")
        if isinstance(mod, str) and mod and _is_qualname(name):
            keys.add(f"{mod}:{name}")
    return keys


def load_extract(path):
    """-> (data, gaps)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):
        return None, [f"{path} is missing or unreadable (nothing to inspect)"]
    if not (isinstance(data, dict) and isinstance(data.get("graph_nodes"), list) and isinstance(data.get("calls"), list)
            and isinstance(data.get("findings"), list) and isinstance(data.get("top_level_sites"), dict)):
        return None, ["extract.json has a shape this check does not know"]
    nodes_ok = _valid_nodes(data["graph_nodes"])
    calls_ok = all(isinstance(c, dict) and isinstance(c.get("caller"), str) and isinstance(c.get("callee"), str)
                for c in data["calls"])
    finds_ok = all(isinstance(f, dict) and isinstance(f.get("where"), str) and isinstance(f.get("kind"), str) for f in data["findings"])
    sites_ok = all(isinstance(v, list) and all(isinstance(s, str) for s in v) for v in data["top_level_sites"].values())
    if not (nodes_ok and calls_ok and finds_ok and sites_ok):
        return None, ["extract.json has a shape this check does not know"]
    return data, []


def expected_callers(data):
    nodes = _node_keys(data["graph_nodes"])
    pairs = {(c["caller"], c["callee"]) for c in data["calls"] if c["callee"] in nodes}
    pairs |= {(site, callee) for callee, sites in data["top_level_sites"].items() if callee in nodes for site in sites}
    return pairs


def expected_drift(data):
    return {(f["where"], f["kind"]) for f in data["findings"] if not f["kind"].startswith("info_")}


def compare(label, rows, wanted, first, second):
    """Rows against the expected pairs: -> gaps."""
    gaps, seen = [], set()
    for row in rows:
        key = (row[first], row[second])
        if key in seen:
            gaps.append(f"{label}: duplicate row {key[0]} | {key[1]}")
        seen.add(key)
        if key not in wanted:
            gaps.append(f"{label}: a row the extractor does not list: {key[0]} | {key[1]}")
    gaps += [f"{label}: missing row for {k[0]} | {k[1]}" for k in sorted(wanted - seen)]
    return gaps


def graph_after_names(codewire, run):
    """-> (node names, gaps), read by the extractor's own parser."""
    path = os.path.join(run, "graph-after.md")
    try:
        with open(path, encoding="utf-8") as f:
            parsed = extract.parse_text(f.read())
    except (OSError, UnicodeDecodeError):
        return set(), [f"{path} is missing or unreadable (nothing to inspect)"]
    nodes, unread = (parsed.get("nodes"), parsed.get("unread")) if isinstance(parsed, dict) else (None, None)
    if not (isinstance(nodes, list) and isinstance(unread, list) and _valid_nodes(nodes)):
        return set(), ["graph-after.md: the parse has a shape this check does not know"]
    if unread:
        return set(), [f"graph-after.md: {len(unread)} line(s) not read: {unread[0]}"]
    return _node_keys(nodes), []


def ruling_gaps(label, rows, words, ids, fixed_names, first, second):
    gaps = []
    allowed = ", ".join((*words, "finding <id>"))
    for row in rows:
        ruling, where = row["ruling"], f"{row[first]} | {row[second]}"
        m = FINDING.match(ruling)
        if ruling in words:
            if ruling == "graph fixed" and fixed_names is not None and not {row[first], row[second]} & fixed_names:
                gaps.append(f"{label}: {where}: `graph fixed` but graph-after.md has no node of that name")
        elif m:
            if m.group(1) not in ids:
                gaps.append(f"{label}: {where}: `{ruling}` names no row of `## Findings`")
        else:
            gaps.append(f"{label}: {where}: ruling not one of the closed words ({ruling!r}); allowed: {allowed}")
    return gaps


def check(codewire, run, stage):
    tables, gaps = report_md.read(os.path.join(run, "report.md"))
    if gaps:
        return 0, gaps
    data, gaps = load_extract(os.path.join(run, "extract", "extract.json"))
    if gaps:
        return 0, gaps
    callers, drift = tables["Callers"], tables["Extractor findings"]
    ids = {r["id"] for r in tables["Findings"]}
    wanted = expected_callers(data)
    gaps = compare("Callers", callers, wanted, "caller", "callee")
    gaps += compare("Extractor findings", drift, expected_drift(data), "where", "kind")
    wants = stage == "C" and any(r["ruling"] == "graph fixed" for r in callers)
    fixed, bad = graph_after_names(codewire, run) if wants else (None, [])
    gaps += bad
    gaps += ruling_gaps("Callers", callers, CALLER_WORDS, ids, fixed, "caller", "callee")
    gaps += ruling_gaps("Extractor findings", drift, ("fits",), ids, None, "where", "kind")
    return len(wanted), gaps


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="report_check.py", description=__doc__.splitlines()[0])
    ap.add_argument("--stage", required=True, choices=("C", "A"))
    ap.add_argument("--codewire", required=True)
    ap.add_argument("--run", required=True)
    args = ap.parse_args(argv)
    check_run(args.run)
    if not os.path.isfile(os.path.join(args.codewire, "codewire_extract.py")):
        usage("--codewire holds no codewire_extract.py")
    global extract
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.path.abspath(args.codewire))
    import codewire_extract as extract
    check_repo()
    count, gaps = check(args.codewire, args.run, args.stage)
    return finish("report_check", {"callers": count}, gaps)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
