"""example_check.py: R3, every function in play has a node with `req:` and an example that commits to an anchor.

  example_check.py --stage P --codewire <folder> --run <run folder> [--json OUT]
  example_check.py --stage C --codewire <folder> --run <run folder> --base <rev>
  example_check.py --stage A --codewire <folder> --run <run folder>

P reads graph.md; C reads graph.md then graph-after.md (layered) and the defs changed since base (committed, HEAD);
A reads graph.md and the defs of the slice in scope.md. `--json OUT` (P only) writes {"nodes": [...], "unread": [...]}.
Exit 0 pass, 1 gaps, 2 usage.
"""
import argparse
import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scope_check as sc  # noqa: E402

cw = ex = None
SHAPE = "the parse has a shape this check does not know"


def read_graph(run, name):
    """-> (parse or None, text or None, gaps) of one graph file of the run folder."""
    path = os.path.join(run, name)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except (OSError, UnicodeDecodeError):
        return None, None, [("GRAPH", f"{path}: missing or not UTF-8 text: nothing to inspect")]
    parse = cw.parse_text(text)
    if not (isinstance(parse, dict) and isinstance(parse.get("unread"), list) and isinstance(parse.get("nodes"), list)):
        return None, text, [("SHAPE", f"{path}: {SHAPE}")]
    gaps = clash_gaps(text) + [("UNREAD", f"{path} line {u['line']}: not read: {u['text']}") for u in parse["unread"]]
    return parse, text, gaps


def clash_gaps(text):
    nodes, _, _, clash = cw.load_graphs([text])
    by = {n["key"]: n for n in nodes}
    return [("GRAPH", f"{by[k]['module']}.{by[k]['name']} is given twice: two nodes with this name in one file") for k in clash]


def has_anchor(line):
    return any(bool(part) for part in ex.anchors(line))


def node_gaps(node):
    """-> (gaps, number of anchored example lines) of one node: it needs a `req:` and one anchored example."""
    gaps, name = [], node["name"]
    if not node.get("reqs"):
        gaps.append(("NODE", f"{name}: no req"))
    anchored = sum(1 for e in node.get("examples") or [] if has_anchor(e))
    if not anchored:
        gaps.append(("EXAMPLE", f"{name}: no example with an anchor"))
    return gaps, anchored


def find_node(nodes, path, qualname):
    """The node of a def: same module, and the name is the qualname or its module-prefixed form."""
    for n in nodes:
        if n.get("module") == path and qualname in (n["name"], cw.drop_module_prefix(n["name"], path)):
            return n
    return None


def cover(nodes, defs):
    """-> (gaps, anchored examples) for each (file, qualname) of `defs` against `nodes`."""
    gaps, total = [], 0
    for path, qualname in defs:
        node = find_node(nodes, path, qualname)
        if node is None:
            gaps.append(("NODE", f"{path}:{qualname}: no node"))
            continue
        found, n = node_gaps(node)
        gaps += [(tag, f"{path}:{msg}") for tag, msg in found]
        total += n
    return gaps, total


def stage_p(run):
    parse, _, gaps = read_graph(run, "graph.md")
    nodes = parse["nodes"] if parse else []
    if parse and not nodes:
        gaps.append(("GRAPH", "graph.md holds no node: nothing to inspect"))
    anchored = 0
    for node in nodes:
        found, n = node_gaps(node)
        gaps, anchored = gaps + found, anchored + n
    return gaps, {"nodes": len(nodes), "examples": anchored}, parse


def stage_a(run):
    parse, _, gaps = read_graph(run, "graph.md")
    defs, more = sc.slice_defs(run)
    gaps += more
    nodes = parse["nodes"] if parse else []
    if parse:
        found, _ = cover(nodes, defs)
        gaps += found
    return gaps, {"nodes": len(nodes)}, None


def _is_docstring_stmt(stmt):
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and type(stmt.value.value) is str
    )


def _dump_stripped(fn):
    saved = []
    stack = [fn]
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.body and _is_docstring_stmt(node.body[0]):
                saved.append((node, node.body))
                node.body = node.body[1:]
        stack.extend(ast.iter_child_nodes(node))
    try:
        return ast.dump(fn)
    finally:
        for node, orig_body in reversed(saved):
            node.body = orig_body


def def_dumps(rev, path):
    """-> ({qualname: ast dump} or None when the file is absent at rev, fault or None)."""
    rc, out, _ = sc.git(["show", f"{rev}:{path}"])
    if rc == -1:
        return None, "git show timed out"
    if rc != 0:
        return None, None
    try:
        tree = ast.parse(out.decode("utf-8-sig"))
        return {q: _dump_stripped(fn) for q, fn, _ in cw.defs_with_qualnames(tree) if "<locals>" not in q}, None
    except (UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
        return None, f"{path} at {rev[:8]} cannot be parsed"


def changed_paths(run, base):
    rc, out, err = sc.git(["diff", "--name-only", "--no-renames", "-z", base, "HEAD"])
    if rc != 0:
        return [], [("GIT", f"git diff failed: {(err.decode('utf-8', 'replace').strip().splitlines() or ['no message'])[0]}")]
    paths, gaps = [], []
    for raw in filter(None, out.split(b"\0")):
        try:
            p = raw.decode("utf-8")
        except UnicodeDecodeError:
            gaps.append(("GIT", "git printed a path this check cannot read"))
            continue
        if p.endswith(".py") and "tests" not in p.split("/") and not p.startswith(run + "/"):
            paths.append(p)
    return paths, gaps


def changed_defs(run, base):
    """-> ([(file, qualname)] of defs new or different at HEAD since base, gaps)."""
    paths, gaps = changed_paths(run, base)
    defs = []
    for p in paths:
        new, fault = def_dumps("HEAD", p)
        old, fault2 = def_dumps(base, p)
        for f in (fault, fault2):
            if f:
                gaps.append(("GIT", f))
        defs += [(p, q) for q, d in (new or {}).items() if (old or {}).get(q) != d]
    return defs, gaps


def stage_c(run, base):
    texts, gaps = [], []
    for name in ("graph.md", "graph-after.md"):
        _, text, found = read_graph(run, name)
        texts.append(text)
        gaps += found
    defs, more = changed_defs(run, base)
    gaps += more
    if not defs and not more:
        gaps.append(("CHANGE", "nothing changed since base: nothing to inspect"))
    if None in texts:
        return gaps, {"changed": len(defs)}, None
    nodes = cw.load_graphs(texts, layered=True)[0]
    found, _ = cover(nodes, defs)
    return gaps + found, {"changed": len(defs)}, None


def write_json(path, parse):
    nodes = [{"name": n["name"], "module": n.get("module"), "reqs": n.get("reqs") or [], "examples": n.get("examples") or []}
             for n in parse["nodes"]]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"nodes": nodes, "unread": parse["unread"]}, f, ensure_ascii=False, indent=1)


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="example_check.py", allow_abbrev=False)
    ap.add_argument("--stage", required=True, choices=("P", "C", "A"))
    ap.add_argument("--codewire", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--base")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if (a.stage == "C") != (a.base is not None):
        ap.error("--base goes with --stage C, and only there")
    if a.json is not None and a.stage != "P":
        ap.error("--json goes with --stage P, and only there")
    return a


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    global cw, ex
    a = parse_args(argv)
    try:
        sc.check_repo()
        sc.check_run(a.run)
        base = sc.check_base(a.base) if a.stage == "C" else None
        mods = sc.load_tools(a.codewire, ["codewire_extract", "codewire_examples"])
        cw, ex = mods["codewire_extract"], mods["codewire_examples"]
        gaps, counts, parse = {"P": lambda: stage_p(a.run), "C": lambda: stage_c(a.run, base), "A": lambda: stage_a(a.run)}[a.stage]()
        if a.json and parse:
            write_json(a.json, parse)
    except (sc.Usage, OSError) as e:
        print(f"example_check: {e}", file=sys.stderr)
        return 2
    return sc.emit("example_check", gaps, counts)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
