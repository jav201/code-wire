"""Code-Wire extractor: compare the `# node:` marks in Python code with a Code-Wire graph (.md, format B).

Usage: python codewire_extract.py --repo <path> --graph <graph.md> [--graph …] [--layered] [--path <folder>] --out <dir>

A node is its `module:` and its name: two nodes with one name in two modules are two nodes.
For each node it compares the mark, the def and the contract: the inputs with their types and default
values, the output type and the module. It also lists the real calls between marked nodes, lifted through
unmarked helpers, so a reader sees who calls whom. `--path` keeps only the marks in the files of one slice.
Writes <out>/extract.json and <out>/diff-report.md. Stdlib only.
`parse_text` gives the parse of one graph text (Notation-Grammar.md), and `unread` gives the lines that
the parser does not read. `codewire_lint.py` prints them.
"""
import argparse
import ast
import io
import json
import os
import re
import stat
import sys
import tempfile
import tokenize
from collections import Counter
from pathlib import Path

MARK_RE = re.compile(r"^\s*#\s*node:\s*(\S+)\s*(?:\[([^\]]*)\])?")
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".dev-flow"}
NODE_KEYS = ("req", "in", "out", "func", "module", "modify", "volatile", "oracle")  # and `examples:`
REPEAT_KEYS = ("examples", "oracle")   # a key that can have more than one line in a node
ENTITY_KEYS = ("in", "desc", "sequence", "offers")
FINDING_KEYS = ("anchor", "seen", "cause", "effect", "decision")
SECTIONS = ("Nodes", "Entities", "Edges", "Findings")
ENTITY_END = re.compile(r"^(\[[^\]]*\])(.*)$")   # an entity, then maybe `.field` (A3d)
FIELD = re.compile(r"^\.([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)$")
ASSIGN_RE = re.compile(r"\s*\((replace|clear|append)\)\s*$")
TYPING_ALIASES = {"List": "list", "Dict": "dict", "Tuple": "tuple", "Set": "set", "FrozenSet": "frozenset", "Type": "type"}
ARROW = "──▶"
ARROW_PAT = r"(?<![─▶◀→←><-])(?:──▶|-{1,2}>|→)(?![─▶◀→←><-])"
ARROW_RE = re.compile(ARROW_PAT)
HOSTILE_ARROW_RE = re.compile(
    r"(?<!─)───+▶"
    r"|(?<!-)---+>"
    r"|(?<!-)-\s+-+>"
    r"|[─▶◀→←><](?:──▶|-{1,2}>|→)"
    r"|-(?:──▶|→)"
    r"|(?:──▶|(?<!-)-{1,2}>|→)[─▶◀→←><-]"
)
OFFER = re.compile(rf'^offers:\s*(\([^)]*\)\s*)?"([^"]+)"\s*(?:{ARROW_PAT})\s*([^\s\-><→─▶◀←]+)\s*$')
MAX_LIFT_DEPTH = 6


# ---------- code side ----------

def iter_py_files(repo):
    for p in sorted(repo.rglob("*.py")):
        if not SKIP_DIRS.intersection(p.relative_to(repo).parts):
            yield p


_PY_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\n|\r)|[^\r\n]+")


def _split_py_lines(text, keepends=False):
    """Split Python source strictly on CRLF, LF, or CR to match AST/lexer line numbering."""
    chunks = _PY_LINE_RE.findall(text)
    if keepends:
        return chunks
    return [c[:-2] if c.endswith("\r\n") else c[:-1] if c.endswith(("\n", "\r")) else c for c in chunks]


def parse_files(repo):
    """Return {relpath: (source_lines, ast_tree)} and a list of files that failed to parse."""
    parsed, failed = {}, []
    for p in iter_py_files(repo):
        rel = p.relative_to(repo).as_posix()
        try:
            text = p.read_text(encoding="utf-8")
            parsed[rel] = (_split_py_lines(text), ast.parse(text))
        except (SyntaxError, UnicodeDecodeError, OSError) as exc:
            failed.append({"file": rel, "error": str(exc)})
    return parsed, failed


def defs_with_qualnames(tree):
    """Yield (qualname, FunctionDef, enclosing class name or None) for every function/method."""
    def walk(node, prefix, cls):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                yield from walk(child, prefix + child.name + ".", child.name)
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield prefix + child.name, child, cls
                yield from walk(child, prefix + child.name + ".<locals>.", None)
    yield from walk(tree, "", None)


def drop_module_prefix(name, module):
    """`home.draw` in `app/views/home.py` -> `draw`: the first segment is the stem of the file or the name
    of a parent folder, added by the author to keep node names unique. None when it is not such a prefix."""
    head, dot, rest = name.partition(".")
    parts = Path(module or "").parts
    if dot and parts and head in (Path(parts[-1]).stem, *parts[:-1]):
        return rest
    return None


def signature(fn):
    a = fn.args
    positional = a.posonlyargs + a.args
    pos_defaults = [None] * (len(positional) - len(a.defaults)) + list(a.defaults)
    params = []
    for arg, default in list(zip(positional, pos_defaults)) + list(zip(a.kwonlyargs, a.kw_defaults)):
        params.append({"name": arg.arg, "type": ast.unparse(arg.annotation) if arg.annotation else None,
                       "default": ast.unparse(default) if default is not None else None})
    for star, arg in (("*", a.vararg), ("**", a.kwarg)):
        if arg:
            params.append({"name": star + arg.arg, "type": ast.unparse(arg.annotation) if arg.annotation else None,
                           "default": None})
    if params and params[0]["name"] in ("self", "cls"):
        params = params[1:]
    returns = ast.unparse(fn.returns) if fn.returns else None
    return params, returns


def _mark_comment_lines(lines):
    """Return 1-based line numbers whose real Python COMMENT token matches MARK_RE."""
    joined = "".join(ln if ln.endswith(("\n", "\r")) else ln + "\n" for ln in lines)
    mark_lines = set()
    try:
        for tok in tokenize.generate_tokens(io.StringIO(joined).readline):
            if tok.type == tokenize.COMMENT:
                lineno = tok.start[0]
                if 1 <= lineno <= len(lines) and MARK_RE.match(lines[lineno - 1]):
                    mark_lines.add(lineno)
    except (tokenize.TokenError, IndentationError):
        return None
    return mark_lines


def extract_marks(parsed):
    marks = []
    for rel, (lines, tree) in parsed.items():
        start_of = {}
        for qual, fn, _ in defs_with_qualnames(tree):
            first = min([fn.lineno] + [d.lineno for d in fn.decorator_list])
            start_of[first] = (qual, fn)
        comment_lines = _mark_comment_lines(lines)
        for i, line in enumerate(lines, start=1):
            if comment_lines is not None and i not in comment_lines:
                continue
            m = MARK_RE.match(line)
            if not m:
                continue
            reqs = None if m.group(2) is None else [r.strip() for r in m.group(2).split(",") if r.strip()]
            nxt = next((j for j in range(i + 1, len(lines) + 1) if lines[j - 1].strip()), None)
            mark = {"name": m.group(1), "reqs": reqs, "file": rel, "line": i, "def": None}
            if nxt in start_of:
                qual, fn = start_of[nxt]
                params, returns = signature(fn)
                mark["def"] = {"qualname": qual, "line": fn.lineno, "params": params, "returns": returns}
            marks.append(mark)
    return marks


# ---------- graph side (format B) ----------

def _is_quote_open(text, idx, ch):
    """Return True when ch at idx starts a quoted string rather than a word apostrophe."""
    if ch == '"':
        return True
    if ch == "'":
        return idx == 0 or not (text[idx - 1].isalnum() or text[idx - 1] == "_")
    return False


def split_top(text, sep, quotes=True):
    parts, depth, cur, quote, esc = [], 0, "", None, False
    for idx, ch in enumerate(text):
        if quote is not None:
            cur += ch
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if quotes and _is_quote_open(text, idx, ch):
            quote = ch
            cur += ch
            continue
        if ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def graph_type(t):
    """Graph type notation to Python-ish: trailing `?` -> Optional[...]; `A->B` -> Callable[[A], B];
    `(A->B)?` -> Optional[Callable[[A], B]] (optional function, Q28)."""
    t = t.strip()
    if t.startswith("(") and t.endswith(")?"):
        return f"Optional[{graph_type(t[1:-2])}]"
    if t.startswith("(") and t.endswith(")"):
        return graph_type(t[1:-1])
    if "->" in t:
        arg, ret = (graph_type(x) for x in t.split("->", 1))
        return f"Callable[[{arg}], {ret}]"
    return nested_optional(t)


def nested_optional(t):
    """`X?` -> `Optional[X]` at any depth: `Sequence[int?]?` -> `Optional[Sequence[Optional[int]]]`."""
    while "?" in t:
        q = t.index("?")
        start = q
        if start and t[start - 1] == "]":
            depth = 0
            while start > 0:
                start -= 1
                depth += {"]": 1, "[": -1}.get(t[start], 0)
                if depth == 0:
                    break
        while start and (t[start - 1].isalnum() or t[start - 1] in "_."):
            start -= 1
        t = f"{t[:start]}Optional[{t[start:q].strip()}]{t[q + 1:]}"
    return t


def in_items(text):
    """The items of an `in:` value; `(none)`, `none` (any case) and an empty value mean no input."""
    return [] if text.strip().lower() in ("(none)", "none") else split_top(text, ";")


def brackets_balanced(text):
    """Return True when `[]`, `()`, and `{}` are balanced outside quoted strings."""
    pairs = {"]": "[", ")": "(", "}": "{"}
    stack, quote, esc = [], None, False
    for idx, ch in enumerate(text):
        if quote is not None:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if _is_quote_open(text, idx, ch):
            quote = ch
            continue
        if ch in "[({":
            stack.append(ch)
        elif ch in "])}":
            if not stack or stack[-1] != pairs[ch]:
                return False
            stack.pop()
    return not stack and quote is None


def split_default(item):
    """Split a declaration at the first top-level `=` outside balanced brackets and quotes."""
    pairs = {"]": "[", ")": "(", "}": "{"}
    stack, quote, esc, eq_pos = [], None, False, None
    for i, ch in enumerate(item):
        if quote is not None:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if _is_quote_open(item, i, ch):
            quote = ch
            continue
        if ch in "[({":
            stack.append(ch)
        elif ch in "])}":
            if not stack or stack[-1] != pairs[ch]:
                return item, None
            stack.pop()
        elif ch == "=" and not stack and eq_pos is None:
            prev_ch = item[i - 1] if i > 0 else ""
            next_ch = item[i + 1] if i + 1 < len(item) else ""
            if prev_ch not in ("=", "!", "<", ">", ":") and next_ch != "=":
                eq_pos = i
    if stack or quote is not None or eq_pos is None:
        return item, None
    lhs, rhs = item[:eq_pos].strip(), item[eq_pos + 1:].strip()
    if not lhs or not rhs:
        return item, None
    return lhs, rhs


def parse_decl(item):
    """`type name [= default]`, `(Callable) A->B name`, `Class self` -> {kind, type, name, default}."""
    item = item.strip()
    lhs, default = split_default(item)
    if not brackets_balanced(lhs) or (default is not None and not brackets_balanced(default)):
        return {"kind": "untyped", "type": None, "name": item, "default": None}
    item = lhs
    kind = "value"
    if item.startswith("(Callable)"):
        kind, item = "callable", item[len("(Callable)"):].strip()
    if " " not in item:
        return {"kind": "untyped", "type": None, "name": item, "default": default}
    typ, name = item.rsplit(" ", 1)
    if name == "self":
        kind = "self"
    return {"kind": kind, "type": graph_type(typ), "name": name, "default": default}


def parse_tuple_elem(item):
    """Parse one element of a bracketed `tuple[...]` output -> (type_str, name_or_None)."""
    item = item.strip()
    if item.startswith("(Callable)"):
        item = item[len("(Callable)"):].strip()
    depth, quote, esc, last_ws = 0, None, False, -1
    for i, ch in enumerate(item):
        if quote is not None:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            continue
        if ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
        elif ch.isspace() and depth == 0:
            last_ws = i
    if last_ws != -1:
        left = item[:last_ws].strip()
        right = item[last_ws + 1:].strip()
        if left and right.isidentifier() and right != "None" and not left.endswith(("|", "->", "-->")):
            return graph_type(left), right
    return graph_type(item), None


def _find_matching_delim(text, open_idx, open_ch="[", close_ch="]"):
    """Return index of the close_ch matching open_ch at open_idx outside quotes, or -1."""
    depth, quote, esc = 0, None, False
    for i in range(open_idx, len(text)):
        ch = text[i]
        if quote is not None:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if _is_quote_open(text, i, ch):
            quote = ch
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _find_matching_bracket(text, open_idx):
    """Return index of the `]` matching `[` at open_idx outside quotes, or -1."""
    return _find_matching_delim(text, open_idx, "[", "]")


def _parse_tuple_suffix(raw_rest):
    """Parse optional `?`/`| None` and trailing identifier after `tuple[...]` -> (ok, optional, name)."""
    rest = raw_rest.strip()
    if not rest:
        return True, False, None
    if rest == "?":
        return True, True, None
    if rest.startswith("?"):
        tail = rest[1:]
        name = tail.strip()
        if tail and tail[0].isspace() and name.isidentifier() and name != "None":
            return True, True, name
        return False, False, None
    m = re.match(r"^\|\s*None(?:\s+([A-Za-z_]\w*))?$", rest)
    if m:
        name = m.group(1)
        if name == "None":
            return False, False, None
        return True, True, name
    if raw_rest and raw_rest[0].isspace() and rest.isidentifier() and rest != "None":
        return True, False, rest
    return False, False, None


def parse_out(text):
    text = re.sub(r"\{[^}]*\}", "", text).strip()
    if text == "None":
        return {"type": "None", "names": [], "raw": text}
    if text.startswith(("tuple[", "Tuple[")):
        close_idx = _find_matching_bracket(text, 5)
        if close_idx == -1:
            return {"type": text, "names": [], "raw": text}
        inner = text[6:close_idx].strip()
        tail = text[close_idx + 1:]
        ok, optional, tail_name = _parse_tuple_suffix(tail)
        if not ok and tail.lstrip().startswith("|") and brackets_balanced(text):
            t_str, t_name = parse_tuple_elem(text)
            return {"type": t_str, "names": [t_name] if t_name else [], "raw": text}
        if not inner or not ok or not brackets_balanced(inner):
            return {"type": text, "names": [], "raw": text}
        if inner == "()":
            base_type = "tuple[()]"
            names = [tail_name] if tail_name else []
        else:
            parts = _split_top_keep_empty(inner, ",")
            if not parts or any(not p.strip() for p in parts):
                return {"type": text, "names": [], "raw": text}
            parsed = [parse_tuple_elem(p) for p in parts]
            elem_types = [t for t, _ in parsed]
            elem_names = [n for _, n in parsed]
            if tail_name is not None:
                if any(n is not None for n in elem_names):
                    return {"type": text, "names": [], "raw": text}
                names = [tail_name]
            elif all(n is not None for n in elem_names):
                names = elem_names
            else:
                names = []
            base_type = "tuple[" + ", ".join(elem_types) + "]"
        out_type = f"Optional[{base_type}]" if optional else base_type
        return {"type": out_type, "names": names, "raw": text}
    if not brackets_balanced(text):
        return {"type": text, "names": [], "raw": text}
    if text.startswith("tuple(") and _find_matching_delim(text, 5, "(", ")") == len(text) - 1:
        parts = _split_top_keep_empty(text[len("tuple("):-1], ",")
        if not parts or any(not p.strip() for p in parts):
            return {"type": text, "names": [], "raw": text}
        comps = [parse_decl(c) for c in parts]
        return {"type": "tuple[" + ", ".join(c["type"] or "?" for c in comps) + "]",
                "names": [c["name"] for c in comps], "raw": text}
    if text.startswith("tuple("):
        return {"type": text, "names": [], "raw": text}
    d = parse_decl(text)
    return {"type": d["type"], "names": [d["name"]], "raw": text}


def section(md_text, title):
    """Body of `## title` up to the next level-2 heading (level-3 subsections included)."""
    m = re.search(rf"^## {re.escape(title)}\s*$(.*?)(?=^## |\Z)", md_text, re.S | re.M)
    return m.group(1) if m else ""


def parse_graph(md_text):
    nodes = []
    for block in re.split(r"\n\s*\n", section(md_text, "Nodes")):
        lines = [l for l in block.strip().splitlines() if l.strip()]
        if len(lines) < 2 or lines[0].startswith(("[", "#", ">")) or ":" in lines[0]:
            continue
        fields, examples, oracle = {}, [], []
        for line in lines[1:]:
            m = re.match(r"(\w+):\s*(.*)$", line)
            if m and m.group(1) == "examples":  # repeatable: one line per input → output pair
                examples.append(m.group(2).strip())
            elif m and m.group(1) == "oracle":  # repeatable: one line per outside source
                oracle.append(m.group(2).strip())
            elif m and m.group(1) in NODE_KEYS:
                fields.setdefault(m.group(1), m.group(2).strip())  # a second line of a key is G3: skipped
        if "in" not in fields and "out" not in fields:
            continue
        req = fields.get("req")
        reqs = None if req is None else [] if req == "to trace" else [r.strip() for r in req.split(",") if r.strip()]
        modify = split_top(fields.get("modify", ""), ";", quotes=False)
        nodes.append({
            "name": lines[0].strip(),
            "reqs": reqs,
            "in": [parse_decl(i) for i in in_items(fields.get("in", ""))],
            "out": parse_out(fields.get("out", "")),
            "module": fields.get("module") or None,
            "examples": examples,
            # `modify:` targets without their assignment kind: an entity `[...]` or an input path (Q28)
            "modify": [ASSIGN_RE.sub("", x).strip() for x in modify],
            "assign": [ASSIGN_RE.search(x).group(1) if ASSIGN_RE.search(x) else None for x in modify],
            "func": fields.get("func") or None,
            "volatile": [x.strip() for x in fields.get("volatile", "").split(",") if x.strip()],
            "oracle": oracle,
        })
    return nodes


def parse_entities(md_text):
    """Names of the `[Kind: name]` blocks declared in `## Entities`."""
    return [l.strip() for l in section(md_text, "Entities").splitlines() if l.strip().startswith("[")]


def with_keys(nodes):
    """Give each node its `key`, its name in a report and a recording: the bare name, or `module:name`
    only when another node has the same name in another module."""
    count = Counter(n["name"] for n in nodes)
    for n in nodes:
        n["key"] = n["name"] if count[n["name"]] == 1 or not n.get("module") else f"{n['module']}:{n['name']}"
    return nodes


def load_graphs(texts, layered=False, replaced=None):
    """Merge several graph files that share one repo. A node is its module and its name; the same node
    with another contract or another `req:` is a conflict (the first wins). `layered`: the files are
    successive increments, so a node replaces the one of its module and name from an EARLIER file; its
    key is added once to the list `replaced`. Edges and entities are concatenated."""
    nodes, origin, edges, entities, clash, swap = {}, {}, [], [], [], []
    for i, md in enumerate(texts):
        for n in parse_graph(md):
            key = (n["module"], n["name"])
            a = nodes.get(key)
            if a is None:
                nodes[key], origin[key] = n, i
            elif (a["in"], a["out"]["type"], a["reqs"]) == (n["in"], n["out"]["type"], n["reqs"]):
                a["examples"] += [e for e in n["examples"] if e not in a["examples"]]  # one node in two flows
            elif layered and origin[key] < i:
                nodes[key], origin[key] = n, i
                swap += [key] if key not in swap else []
            else:
                clash.append(key)
        entities += parse_entities(md)
    with_keys(list(nodes.values()))
    if replaced is not None:
        replaced += [nodes[k]["key"] for k in swap]
    names = list(dict.fromkeys(name for _, name in nodes))
    for md in texts:
        edges += parse_edges(md, names)
    return list(nodes.values()), edges, list(dict.fromkeys(entities)), [nodes[k]["key"] for k in clash]


def outer_mask(text, open_ch, close_ch):
    """Return a bool list marking indices outside balanced open_ch/close_ch, or None if unbalanced."""
    depth, mask = 0, []
    for ch in text:
        if ch == open_ch:
            depth += 1
            mask.append(False)
        elif ch == close_ch:
            depth -= 1
            if depth < 0:
                return None
            mask.append(False)
        else:
            mask.append(depth == 0)
    return mask if depth == 0 else None


def split_entity_end(text):
    """Split `[Kind: name].field` into `(entity, rest)` using balanced `[...]`, or None."""
    if not text.startswith("["):
        return None
    depth = 0
    for i, ch in enumerate(text):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return text[:i + 1], text[i + 1:]
    return None


def split_edge(line):
    """Split an edge line at its unique boundary-safe arrow outside balanced `[...]`."""
    mask = outer_mask(line, "[", "]")
    if mask is None:
        return None
    if any(all(mask[m.start():m.end()]) for m in HOSTILE_ARROW_RE.finditer(line)):
        return None
    matches = [m for m in ARROW_RE.finditer(line) if all(mask[m.start():m.end()])]
    if len(matches) != 1:
        return None
    m = matches[0]
    src, dst = line[:m.start()].strip(), line[m.end():].strip()
    return (src, dst) if src and dst else None


def parse_edges(md_text, node_names):
    """Every edge line of `## Edges`; a following `when:` line is attached to the edge.
    An endpoint is an entity `[...]` with an optional `.field`, or `<node>[.<port>]`, the node being the
    longest known prefix."""
    def endpoint(text):
        text = text.strip()
        e = split_entity_end(text)
        if e:
            ent, rest = e[0], e[1].strip()
            f = FIELD.match(rest)
            return {"entity": ent, "field": f.group(1) if f else rest or None, "node": None, "port": None}
        for name in sorted(node_names, key=len, reverse=True):
            if text == name or text.startswith(name + "."):
                return {"entity": None, "field": None, "node": name, "port": text[len(name) + 1:] or None}
        return {"entity": None, "field": None, "node": None, "port": None, "unknown": text}

    edges, last_was_edge = [], False
    for line in section(md_text, "Edges").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ">")):
            continue
        if line.startswith("when:"):
            if last_was_edge and edges:
                edges[-1]["when"] = line[len("when:"):].strip()
            last_was_edge = False
            continue
        pair = split_edge(line)
        if pair is not None:
            src, dst = pair
            edges.append({"src": endpoint(src), "dst": endpoint(dst), "when": None, "raw": line})
            last_was_edge = True
        else:
            last_was_edge = False
    return edges


# ---------- full parse and the lines that it does not read ----------

def numbered_sections(md_text):
    """{title: [(line number, line)]} for each `## ` section; a second section with the same title is not read."""
    out, cur = {}, None
    for i, line in enumerate(md_text.splitlines(), 1):
        m = re.match(r"## (.*?)\s*$", line)
        if m:
            cur = m.group(1) if m.group(1) not in out else None
            if cur:
                out[cur] = []
        elif cur:
            out[cur].append((i, line))
    return out


def numbered_blocks(lines):
    """The groups of non-blank lines, with no note block (`###` or `>`)."""
    blocks, cur = [], []
    for i, line in lines + [(0, "")]:
        if line.strip():
            cur.append((i, line))
        elif cur:
            if not cur[0][1].lstrip().startswith(("#", ">")):
                blocks.append(cur)
            cur = []
    return blocks


def split_sequence(text):
    """Split a `sequence:` event tail on boundary-safe arrows outside balanced `(...)`."""
    depth, outer = 0, []
    for ch in text:
        if ch == "(":
            depth += 1
            outer.append(False)
        elif ch == ")":
            depth -= 1
            outer.append(False)
        else:
            outer.append(depth == 0)
    parts, pos = [], 0
    for m in ARROW_RE.finditer(text):
        if all(outer[m.start():m.end()]):
            parts.append(text[pos:m.start()].strip())
            pos = m.end()
    parts.append(text[pos:].strip())
    return parts


def parse_step(text):
    """Parse a `sequence:` step: `node [wins | early-read | (!)]* [(prose)]`."""
    s = text.strip()
    if not s:
        return {"node": "", "wins": False, "early": False}
    if s.endswith(")"):
        depth, start = 0, len(s)
        for i in range(len(s) - 1, -1, -1):
            if s[i] == ")":
                depth += 1
            elif s[i] == "(":
                depth -= 1
                if depth == 0:
                    start = i
                    break
        if depth == 0 and start > 0 and s[start - 1].isspace() and s[start:] != "(!)":
            s = s[:start].rstrip()
    wins, early = False, False
    while True:
        for token, flag in (("wins", "wins"), ("early-read", "early"), ("(!)", "early")):
            if len(s) > len(token) and s.endswith(token) and s[-len(token) - 1].isspace():
                if flag == "wins":
                    wins = True
                else:
                    early = True
                s = s[:-len(token)].rstrip()
                break
        else:
            break
    return {"node": s, "wins": wins, "early": early}


def entity_kind(name):
    m = re.match(r"\[([^:\]]+):", name)
    return m.group(1).strip() if m else None


def parse_entity_blocks(md_text):
    """The `[Kind: name]` blocks of `## Entities` with their fields: `in:`, `desc:` and the `sequence:` lines."""
    out = []
    for block in numbered_blocks(numbered_sections(md_text).get("Entities", [])):
        name = block[0][1].strip()
        if not name.startswith("["):
            continue
        ent, in_seq = {"name": name, "kind": entity_kind(name), "in": None, "desc": None, "sequence": [], "offers": []}, False
        for _, line in block[1:]:
            ev = re.match(r"\s+(\w+):\s*(.*)$", line)
            if in_seq and ev:
                ent["sequence"].append({"event": ev.group(1),
                                        "steps": [parse_step(s) for s in split_sequence(ev.group(2)) if s]})
                continue
            o = OFFER.match(line.strip())
            if o:
                ent["offers"].append({"source": example_source(o.group(1)) if o.group(1) else None,
                                      "control": o.group(2), "node": o.group(3)})
                continue
            f = re.match(r"(\w+):\s*(.*)$", line)
            in_seq = bool(f) and f.group(1) == "sequence"
            if f and f.group(1) in ("in", "desc") and ent[f.group(1)] is None:
                ent[f.group(1)] = f.group(2).strip() or None
        out.append(ent)
    return out


def example_source(line):
    """The source in the parentheses of an `examples:` line: {thread, step, root}.
    `(T1, t1a)`, `(U2, U2.4, root TuiApp.on_button_pressed)`."""
    src = {"thread": None, "step": None, "root": None}
    m = re.match(r"\s*\(([^)]*)\)", line)
    if not m:
        return src
    for i, part in enumerate(p.strip() for p in m.group(1).split(",")):
        word = part.split(" ")[0]
        if word == "root" and len(part.split()) == 2:
            src["root"] = part.split()[1]
        elif i == 0:
            src["thread"] = part
        elif src["step"] is None:
            src["step"] = part
    return src


def parse_findings(md_text):
    """The `finding <id> <title>` blocks of `## Findings` with their fields."""
    out = []
    for block in numbered_blocks(numbered_sections(md_text).get("Findings", [])):
        m = re.match(r"finding\s+(\S+)\s*(.*)$", block[0][1].strip())
        if not m:
            continue
        f = {"id": m.group(1), "title": m.group(2).strip() or None, **{k: None for k in FINDING_KEYS}}
        for _, line in block[1:]:
            fm = re.match(r"(\w+):\s*(.*)$", line)
            if fm and fm.group(1) in FINDING_KEYS and f[fm.group(1)] is None:
                f[fm.group(1)] = fm.group(2).strip() or None
        out.append(f)
    return out


def unread(md_text):
    """The lines that the parser does not read: [{line, text}]. A tool skips such a line with no word,
    so each one is an error. (In a data-flow audit, two merged blocks lost a node from the recording.)"""
    secs = numbered_sections(md_text)
    out = []

    def miss(i, text):
        out.append({"line": i, "text": text})

    def fields(block, keys, where, repeat=()):
        seen = set()
        for i, line in block[1:]:
            f = re.match(r"(\w+):", line)
            key = f.group(1) if f else None
            if key not in keys:
                miss(i, f"`{line.strip()[:40]}` in {where}: not a field")
            elif key in seen and key not in repeat:
                miss(i, f"`{key}:` a second time in {where}")
            seen.add(key)
        return seen

    for i, line in enumerate(md_text.splitlines(), 1):
        m = re.match(r"## (.*?)\s*$", line)
        if m and m.group(1) not in SECTIONS:
            miss(i, f"section `{m.group(1)}`")
    for block in numbered_blocks(secs.get("Nodes", [])):
        i, first = block[0][0], block[0][1].strip()
        if first.startswith("[") or ":" in first:
            miss(i, f"`{first[:40]}`: a block in `## Nodes` with no name line")
            continue
        if not {"in", "out"} & fields(block, NODE_KEYS + ("examples",), f"node `{first}`", REPEAT_KEYS):
            miss(i, f"node `{first}` has no `in:` and no `out:`")
            continue
        value = lambda key: next((l.split(":", 1)[1].strip() for _, l in block if l.startswith(key + ":")), "")  # noqa: E731
        names = {parse_decl(x)["name"] for x in in_items(value("in")) if x.strip()}
        names |= set(parse_out(value("out"))["names"]) | {"out"}
        for j, line in block[1:]:
            if line.startswith("volatile:"):   # the recorder masks nothing for such an item
                for item in (x.strip() for x in line.split(":", 1)[1].split(",") if x.strip()):
                    if item.split(".")[0] not in names:
                        miss(j, f"volatile `{item}` of `{first}`: not an input, an output or `out`")
            elif line.startswith(("in:", "out:")):
                key, val = line.split(":", 1)
                if not brackets_balanced(val.strip()):
                    miss(j, f"`{key}:` of `{first}` has unbalanced brackets")
    for block in numbered_blocks(secs.get("Entities", [])):
        first = block[0][1].strip()
        if not first.startswith("["):
            miss(block[0][0], f"`{first[:40]}`: a block in `## Entities` with no `[Kind: name]` line")
            continue
        top, in_seq = [block[0]], False
        for i, line in block[1:]:
            ev = re.match(r"\s+(\w+):\s*(.*)$", line)
            if in_seq and ev:
                tail = ev.group(2).strip()
                mask = outer_mask(tail, "(", ")")
                steps = split_sequence(tail)
                if (not tail or mask is None
                        or any(all(mask[m.start():m.end()]) for m in HOSTILE_ARROW_RE.finditer(tail))
                        or any(not s for s in steps)):
                    miss(i, f"`{line.strip()[:50]}`: malformed sequence line in entity `{first}`")
                continue
            top.append((i, line))
            f = re.match(r"(\w+):", line)
            in_seq = bool(f) and f.group(1) == "sequence"
        fields(top, ENTITY_KEYS, f"entity `{first}`", ("offers",))
        for i, line in top[1:]:
            if line.strip().startswith("offers:") and not OFFER.match(line.strip()):
                miss(i, f"`{line.strip()[:50]}`: not of the form offers: (source) \"control\" -> node")
    edge_before = False
    for i, line in secs.get("Edges", []):
        s = line.strip()
        if not s or s.startswith(("#", ">")):
            continue
        if s.startswith("when:"):
            if not edge_before:
                miss(i, "`when:` with no edge before it")
            edge_before = False
            continue
        pair = split_edge(s)
        if pair is not None:
            edge_before = True
            for end in pair:
                e = split_entity_end(end)
                if e and e[1].strip() and not FIELD.match(e[1].strip()):
                    miss(i, f"`{end}`: after the entity, `{e[1].strip()}` is not `.` and a name")
        else:
            edge_before = False
            miss(i, f"`{s[:40]}`: not an edge")
    for block in numbered_blocks(secs.get("Findings", [])):
        i, first = block[0][0], block[0][1].strip()
        if not re.match(r"finding\s+\S+", first):
            miss(i, f"`{first[:40]}`: a block in `## Findings` with no `finding` line")
            continue
        fields(block, FINDING_KEYS, f"finding `{first.split()[1]}`")
    return sorted(out, key=lambda x: x["line"])


def parse_text(md_text):
    """The full parse of one graph text, in the shape of Notation-Grammar.md: nodes, entities, edges,
    findings, and the lines that the parser does not read."""
    nodes, edges, entities, _ = load_graphs([md_text])
    blocks = {e["name"]: e for e in parse_entity_blocks(md_text)}
    end = lambda p: {k: p[k] for k in ("node", "port", "entity", "field")}  # noqa: E731
    return {
        "nodes": [{"name": n["name"], "reqs": n["reqs"], "in": n["in"], "out": n["out"], "func": n["func"],
                   "module": n["module"], "examples": n["examples"],
                   "modify": [{"target": t, "assign": a} for t, a in zip(n["modify"], n["assign"])],
                   "volatile": n["volatile"], "oracle": n["oracle"]} for n in nodes],
        "entities": [blocks.get(e, {"name": e, "kind": entity_kind(e), "in": None, "desc": None, "sequence": [], "offers": []})
                     for e in entities],
        "edges": [{"src": end(e["src"]), "dst": end(e["dst"]), "when": e["when"], "raw": e["raw"]} for e in edges],
        "findings": parse_findings(md_text),
        "unread": unread(md_text),
    }


# ---------- the real calls: call resolution and lifting ----------

def _is_test_path(rel):
    """Return True when a POSIX relative path lies under a tests directory."""
    return "tests" in rel.split("/")


def index_defs(parsed, skip_tests=True):
    """Index function defs, top-level functions, and per-file class method maps."""
    defs, top_funcs, classes = {}, {}, {}
    for rel, (_, tree) in parsed.items():
        if skip_tests and _is_test_path(rel):
            continue
        for qual, fn, cls in defs_with_qualnames(tree):
            did = f"{rel}::{qual}"
            defs[did] = {"file": rel, "qual": qual, "fn": fn, "cls": cls}
            if "." not in qual:
                top_funcs.setdefault(qual, []).append(did)
            elif cls and qual.count(".") == 1:
                classes.setdefault(rel, {}).setdefault(cls, {})[qual.split(".")[1]] = did
    return defs, top_funcs, classes


def index_imports(parsed, skip_tests=True):
    """Build per-file import tables from parsed repo keys without touching disk."""
    repo_files = sorted(rel for rel in parsed if not (skip_tests and _is_test_path(rel)))
    repo_set = set(repo_files)
    mod_map = {}
    for rel in repo_files:
        parts = rel[:-3].split("/") if rel.endswith(".py") else rel.split("/")
        dirs, stem = parts[:-1], parts[-1]
        tail = [] if stem == "__init__" else [stem]
        roots = [0]
        if dirs and dirs[0] == "src" and "src/__init__.py" not in repo_set:
            roots.append(1)
        for k in roots:
            dotted = ".".join(dirs[k:] + tail)
            if dotted:
                bucket = mod_map.setdefault(dotted, [])
                if rel not in bucket:
                    bucket.append(rel)

    def lookup_rel(parts):
        if not parts:
            return []
        cand_file = "/".join(parts) + ".py"
        if cand_file in repo_set:
            return [cand_file]
        cand_pkg = "/".join(parts + ["__init__.py"])
        if cand_pkg in repo_set:
            return [cand_pkg]
        return []

    def lookup_abs(parts, folder, is_pkg):
        if not parts:
            return []
        dotted = ".".join(parts)
        if not is_pkg:
            sib_prefix = [folder] if folder else []
            sib_file = "/".join(sib_prefix + parts) + ".py"
            sib_pkg = "/".join(sib_prefix + parts + ["__init__.py"])
            if sib_file in repo_set:
                return [sib_file]
            if sib_pkg in repo_set:
                return [sib_pkg]
        cands = mod_map.get(dotted, [])
        if cands:
            return list(cands)
        return []

    imports = {}
    for rel in repo_files:
        _, tree = parsed[rel]
        pkg_parts = rel.split("/")[:-1]
        folder = "/".join(pkg_parts)
        is_pkg = bool(folder) and f"{folder}/__init__.py" in repo_set
        modules = {}
        symbols = {}
        star_files = []
        external_modules = set()
        external_symbols = set()
        imported_files = set()

        def add_mod(alias_name, files):
            bucket = modules.setdefault(alias_name, [])
            for f in files:
                if f not in bucket:
                    bucket.append(f)
            imported_files.update(files)

        def add_sym(alias_name, pair):
            bucket = symbols.setdefault(alias_name, [])
            if pair not in bucket:
                bucket.append(pair)
            imported_files.add(pair[0])

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    found = lookup_abs(parts, folder, is_pkg)
                    if alias.asname:
                        if found:
                            add_mod(alias.asname, found)
                        else:
                            external_modules.add(alias.asname)
                    else:
                        if found:
                            add_mod(alias.name, found)
                            for idx in range(1, len(parts)):
                                pref_files = lookup_abs(parts[:idx], folder, is_pkg)
                                if pref_files:
                                    add_mod(".".join(parts[:idx]), pref_files)
                        else:
                            external_modules.add(alias.name)
                            if len(parts) > 1:
                                pref_files = lookup_abs(parts[:1], folder, is_pkg)
                                if pref_files:
                                    add_mod(parts[0], pref_files)
                                else:
                                    external_modules.add(parts[0])
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    base_depth = len(pkg_parts) - node.level + 1
                    if base_depth < 0 or (base_depth == 0 and "__init__.py" not in repo_set):
                        continue
                    base = pkg_parts[:base_depth] + (node.module.split(".") if node.module else [])
                    base_files = lookup_rel(base)
                else:
                    base = node.module.split(".") if node.module else []
                    base_files = lookup_abs(base, folder, is_pkg)
                for alias in node.names:
                    if alias.name == "*":
                        for bf in base_files:
                            if bf not in star_files:
                                star_files.append(bf)
                        imported_files.update(base_files)
                        continue
                    bound = alias.asname or alias.name
                    sub_files = lookup_rel(base + [alias.name]) if node.level > 0 else lookup_abs(base + [alias.name], folder, is_pkg)
                    if sub_files:
                        add_mod(bound, sub_files)
                    elif base_files:
                        for bf in base_files:
                            add_sym(bound, (bf, alias.name))
                    elif node.level == 0:
                        external_symbols.add(bound)

        imports[rel] = {
            "modules": modules,
            "symbols": symbols,
            "star_files": star_files,
            "external_modules": external_modules,
            "external_symbols": external_symbols,
            "imported_files": imported_files,
        }
    return imports


def _walrus_targets(comp_node):
    """Collect ast.NamedExpr target names inside a comprehension (excluding nested defs/lambdas)."""
    found = set()
    stack = list(ast.iter_child_nodes(comp_node))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, ast.NamedExpr) and isinstance(node.target, ast.Name):
            found.add(node.target.id)
        stack.extend(ast.iter_child_nodes(node))
    return found


def _local_names(fn):
    """Collect parameter and locally bound names in fn's body, honoring comprehensions and global."""
    a = fn.args
    local = {arg.arg for arg in a.posonlyargs + a.args + a.kwonlyargs}
    if a.vararg:
        local.add(a.vararg.arg)
    if a.kwarg:
        local.add(a.kwarg.arg)
    global_names = set()
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.ClassDef):
            local.add(node.name)
            continue
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            local.update(_walrus_targets(node))
            continue
        if isinstance(node, ast.Global):
            global_names.update(node.names)
            continue
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            local.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            local.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            local.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            local.add(node.rest)
        stack.extend(ast.iter_child_nodes(node))
    local.difference_update(global_names)
    return local


def _own_attr_refs(fn, calls):
    """Outermost non-call Attribute loads in a def's body (for module-qualified value refs)."""
    called = {id(c.func) for c in calls}
    nested_attrs = set()
    attrs, stack = [], list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Attribute):
                nested_attrs.add(id(node.value))
            if isinstance(node.ctx, ast.Load) and id(node) not in called:
                attrs.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return [n for n in attrs if id(n) not in nested_attrs]


def own_calls(fn):
    """Call nodes in a def's body, not descending into nested defs or classes (they are defs of their own)."""
    stack = list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        if isinstance(node, ast.Call):
            yield node
        stack.extend(ast.iter_child_nodes(node))


def own_refs(fn, calls):
    """Names in a def's body that are read as a value, not called or used as attribute receiver."""
    called = {id(c.func) for c in calls}
    local = _local_names(fn)
    attr_receivers = set()
    names, stack = [], list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            attr_receivers.add(id(node.value))
        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Store) and id(node) not in called:
                names.append(node)
        stack.extend(ast.iter_child_nodes(node))
    return [n for n in names if n.id not in local and id(n) not in attr_receivers]


def local_def(name, info, defs):
    """The nested def `name` that the def of `info` sees: its own, then the ones of each enclosing def."""
    qual = info["qual"]
    while True:
        did = f"{info['file']}::{qual}.<locals>.{name}"
        if did in defs:
            return did
        if ".<locals>." not in qual:
            return None
        qual = qual.rsplit(".<locals>.", 1)[0]


def _same_file_top_func(rel, name, defs, top_funcs):
    """Return [rel::name] when top-level function name exists in rel, else []."""
    did = f"{rel}::{name}"
    if defs is not None:
        return [did] if did in defs else []
    return [d for d in top_funcs.get(name, []) if d == did]


def _resolve_callable_in_file(rel, name, defs, top_funcs, classes, imports, seen, depth):
    """Resolve function or class constructor name in rel, following cycle-guarded re-exports."""
    if depth > 8 or (rel, name) in seen:
        return []
    seen.add((rel, name))
    same = _same_file_top_func(rel, name, defs, top_funcs)
    if same:
        return same
    file_classes = classes.get(rel, {})
    if name in file_classes:
        init = file_classes[name].get("__init__")
        return [init] if init else []
    file_imp = imports.get(rel, {})
    imp_syms = file_imp.get("symbols", {})
    if name in imp_syms:
        out = []
        for src_file, orig_name in imp_syms[name]:
            out.extend(_resolve_callable_in_file(src_file, orig_name, defs, top_funcs, classes, imports, seen, depth + 1))
        return list(dict.fromkeys(out))
    imp_stars = file_imp.get("star_files", [])
    if imp_stars:
        out = []
        for sf in imp_stars:
            out.extend(_resolve_callable_in_file(sf, name, defs, top_funcs, classes, imports, seen, depth + 1))
        return list(dict.fromkeys(out))
    return []


def _resolve_class_in_file(rel, cls_name, classes, imports, seen, depth):
    """Resolve class cls_name in rel to [(defining_file, real_class_name)] following re-exports."""
    if depth > 8 or (rel, cls_name) in seen:
        return []
    seen.add((rel, cls_name))
    if cls_name in classes.get(rel, {}):
        return [(rel, cls_name)]
    file_imp = imports.get(rel, {})
    imp_syms = file_imp.get("symbols", {})
    if cls_name in imp_syms:
        out = []
        for src_file, orig_name in imp_syms[cls_name]:
            out.extend(_resolve_class_in_file(src_file, orig_name, classes, imports, seen, depth + 1))
        return list(dict.fromkeys(out))
    imp_stars = file_imp.get("star_files", [])
    if imp_stars:
        out = []
        for sf in imp_stars:
            out.extend(_resolve_class_in_file(sf, cls_name, classes, imports, seen, depth + 1))
        return list(dict.fromkeys(out))
    return []


def _resolve_submodule_in_file(rel, attr, imports):
    """Return repo module files bound to attr in rel's imports."""
    return list(imports.get(rel, {}).get("modules", {}).get(attr, []))


def _reexport_target_files(rel, imports):
    """Collect repo files reachable from rel via package __init__.py re-exports."""
    if not imports:
        return set()
    file_imp = imports.get(rel, {})
    out = set()
    stack = [(src_file, orig_name, 0) for pairs in file_imp.get("symbols", {}).values() for src_file, orig_name in pairs]
    seen = set()
    while stack:
        cur_file, cur_name, depth = stack.pop()
        if depth > 8 or (cur_file, cur_name) in seen:
            continue
        seen.add((cur_file, cur_name))
        out.add(cur_file)
        cur_imp = imports.get(cur_file, {})
        for nxt_file, nxt_name in cur_imp.get("symbols", {}).get(cur_name, []):
            stack.append((nxt_file, nxt_name, depth + 1))
        for sf in cur_imp.get("star_files", []):
            stack.append((sf, cur_name, depth + 1))
    return out


def _attr_chain(node):
    """Extract dotted Name/Attribute chain as list[str], or None for other expressions."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        parts.reverse()
        return parts
    return None


def _resolve_dotted_attr(chain, attr, rel, defs, top_funcs, classes, all_imports, file_imp):
    """Resolve chain.attr against imported repo modules, classes, or symbols; return (matched, targets)."""
    imp_mods = file_imp.get("modules", {})
    imp_syms = file_imp.get("symbols", {})
    imp_stars = file_imp.get("star_files", [])
    ext_mods = file_imp.get("external_modules", set())
    ext_syms = file_imp.get("external_symbols", set())
    root = chain[0]
    for idx in range(2, len(chain) + 1):
        pref = ".".join(chain[:idx])
        if pref in ext_mods and pref not in imp_mods:
            return True, []
    matched_prefix = None
    for idx in range(len(chain), 0, -1):
        prefix = ".".join(chain[:idx])
        if prefix in imp_mods:
            matched_prefix = (imp_mods[prefix], chain[idx:])
            break
    if matched_prefix is not None:
        mod_files, rest = matched_prefix
        if not rest:
            out = []
            for mf in mod_files:
                out.extend(_resolve_callable_in_file(mf, attr, defs, top_funcs, classes, all_imports, set(), 0))
            return True, list(dict.fromkeys(out))
        cur_files = list(mod_files)
        for seg in rest[:-1]:
            nxt = []
            for cf in cur_files:
                nxt.extend(_resolve_submodule_in_file(cf, seg, all_imports))
            cur_files = list(dict.fromkeys(nxt))
        last = rest[-1]
        out = []
        for cf in cur_files:
            for sf in _resolve_submodule_in_file(cf, last, all_imports):
                out.extend(_resolve_callable_in_file(sf, attr, defs, top_funcs, classes, all_imports, set(), 0))
            for cfile, cname in _resolve_class_in_file(cf, last, classes, all_imports, set(), 0):
                did = classes.get(cfile, {}).get(cname, {}).get(attr)
                if did:
                    out.append(did)
        return True, list(dict.fromkeys(out))
    if len(chain) == 1:
        if root in classes.get(rel, {}):
            did = classes[rel][root].get(attr)
            return True, ([did] if did else [])
        if root in imp_syms:
            sub_hits = []
            cls_hits = []
            for src_file, orig_name in imp_syms[root]:
                sub_hits.extend(_resolve_submodule_in_file(src_file, orig_name, all_imports))
                cls_hits.extend(_resolve_class_in_file(src_file, orig_name, classes, all_imports, set(), 0))
            if sub_hits or cls_hits:
                out = []
                for sf in dict.fromkeys(sub_hits):
                    out.extend(_resolve_callable_in_file(sf, attr, defs, top_funcs, classes, all_imports, set(), 0))
                for cfile, cname in dict.fromkeys(cls_hits):
                    did = classes.get(cfile, {}).get(cname, {}).get(attr)
                    if did:
                        out.append(did)
                return True, list(dict.fromkeys(out))
        if root in ext_mods or root in ext_syms:
            return True, []
        if imp_stars:
            cls_hits = []
            for sf in imp_stars:
                cls_hits.extend(_resolve_class_in_file(sf, root, classes, all_imports, set(), 0))
            if cls_hits:
                out = []
                for cfile, cname in dict.fromkeys(cls_hits):
                    did = classes.get(cfile, {}).get(cname, {}).get(attr)
                    if did:
                        out.append(did)
                return True, list(dict.fromkeys(out))
    elif root in ext_mods or root in ext_syms:
        return True, []
    return False, []


def resolve(call, info, top_funcs, classes, marked_methods, defs=None, imports=None):
    """Import-scoped call resolution honoring shadowing, re-exports, classes, and external receivers."""
    f = call.func
    rel = info["file"]
    all_imports = imports or {}
    file_imp = all_imports.get(rel, {})
    imp_syms = file_imp.get("symbols", {})
    imp_stars = file_imp.get("star_files", [])
    ext_mods = file_imp.get("external_modules", set())
    ext_syms = file_imp.get("external_symbols", set())
    imp_files = file_imp.get("imported_files", set())
    shadowed = info.get("_local_names")
    if shadowed is None:
        shadowed = _local_names(info["fn"]) if info.get("fn") is not None else set()

    if isinstance(f, ast.Name):
        if f.id in shadowed:
            return []
        nested = local_def(f.id, info, defs or {})
        if nested:
            return [nested]
        if f.id in classes.get(rel, {}):
            init = classes[rel][f.id].get("__init__")
            return [init] if init else []
        same = _same_file_top_func(rel, f.id, defs, top_funcs)
        if same:
            return same
        if f.id in imp_syms:
            out = []
            for src_file, orig_name in imp_syms[f.id]:
                out.extend(_resolve_callable_in_file(src_file, orig_name, defs, top_funcs, classes, all_imports, set(), 0))
            return list(dict.fromkeys(out))
        if f.id in ext_syms or f.id in ext_mods:
            return []
        if imp_stars:
            out = []
            for sf in imp_stars:
                out.extend(_resolve_callable_in_file(sf, f.id, defs, top_funcs, classes, all_imports, set(), 0))
            return list(dict.fromkeys(out))
        return []

    if isinstance(f, ast.Attribute):
        if isinstance(f.value, ast.Name) and f.value.id in ("self", "cls") and info["cls"]:
            did = classes.get(rel, {}).get(info["cls"], {}).get(f.attr)
            return [did] if did else []
        if f.attr == "__init__":
            return []
        chain = _attr_chain(f.value)
        if chain is not None and chain[0] not in shadowed:
            matched, targets = _resolve_dotted_attr(chain, f.attr, rel, defs, top_funcs, classes, all_imports, file_imp)
            if matched:
                return targets
        cands = marked_methods.get(f.attr, [])
        if not cands:
            return []
        reexp = info.get("_reexport_files")
        if reexp is None:
            reexp = _reexport_target_files(rel, all_imports)
        scoped_files = {rel} | imp_files | reexp
        scoped = [d for d in cands if d.split("::", 1)[0] in scoped_files]
        return scoped or cands
    return []


def resolve_ref(name, info, top_funcs, defs=None, imports=None, classes=None):
    """Resolve a bare or module-qualified function or class value reference."""
    shadowed = info.get("_local_names")
    if shadowed is None:
        shadowed = _local_names(info["fn"]) if info.get("fn") is not None else set()
    rel = info["file"]
    all_imports = imports or {}
    file_imp = all_imports.get(rel, {})
    cls_map = classes or {}
    if "." in name:
        parts = name.split(".")
        chain, attr = parts[:-1], parts[-1]
        if not chain or chain[0] in shadowed or attr == "__init__":
            return []
        matched, targets = _resolve_dotted_attr(chain, attr, rel, defs, top_funcs, cls_map, all_imports, file_imp)
        return targets if matched else []
    if name in shadowed:
        return []
    nested = local_def(name, info, defs or {})
    if nested:
        return [nested]
    if name in cls_map.get(rel, {}):
        init = cls_map[rel][name].get("__init__")
        return [init] if init else []
    same = _same_file_top_func(rel, name, defs, top_funcs)
    if same:
        return same
    imp_syms = file_imp.get("symbols", {})
    if name in imp_syms:
        out = []
        for src_file, orig_name in imp_syms[name]:
            out.extend(_resolve_callable_in_file(src_file, orig_name, defs, top_funcs, cls_map, all_imports, set(), 0))
        return list(dict.fromkeys(out))
    if name in file_imp.get("external_symbols", ()) or name in file_imp.get("external_modules", ()):
        return []
    imp_stars = file_imp.get("star_files", [])
    if imp_stars:
        out = []
        for sf in imp_stars:
            out.extend(_resolve_callable_in_file(sf, name, defs, top_funcs, cls_map, all_imports, set(), 0))
        return list(dict.fromkeys(out))
    return []


def lift_calls(parsed, marks):
    """Index defs and imports (excluding tests) and lift marked-to-marked calls and refs up to MAX_LIFT_DEPTH."""
    defs, top_funcs, classes = index_defs(parsed)
    imports = index_imports(parsed)
    files_of = Counter(name for _, name in {(m["file"], m["name"]) for m in marks if m["def"]})
    marked = {f"{m['file']}::{m['def']['qualname']}": m["name"] if files_of[m["name"]] == 1 else f"{m['file']}:{m['name']}"
              for m in marks if m["def"]}
    marked_methods = {}
    for did in marked:
        dinfo = defs.get(did)
        if dinfo and dinfo.get("cls"):
            qual = did.split("::", 1)[1]
            marked_methods.setdefault(qual.rsplit(".", 1)[1], []).append(did)

    reexport_cache = {rel: _reexport_target_files(rel, imports) for rel in imports}
    calls_of, ambiguous = {}, 0
    for did, info in defs.items():
        cached_info = dict(info)
        cached_info["_local_names"] = _local_names(info["fn"])
        cached_info["_reexport_files"] = reexport_cache.get(info["file"], set())
        out, calls = [], list(own_calls(info["fn"]))
        for call in calls:
            targets = list(dict.fromkeys(resolve(call, cached_info, top_funcs, classes, marked_methods, defs, imports)))
            ambiguous += len(targets) > 1
            out += [(t, f"{info['file']}:{call.lineno}") for t in targets]
        for ref in own_refs(info["fn"], calls):
            targets = list(dict.fromkeys(resolve_ref(ref.id, cached_info, top_funcs, defs, imports, classes)))
            out += [(t, f"{info['file']}:{ref.lineno} (ref)") for t in targets]
        for attr_ref in _own_attr_refs(info["fn"], calls):
            chain = _attr_chain(attr_ref)
            if chain and len(chain) >= 2:
                targets = list(dict.fromkeys(resolve_ref(".".join(chain), cached_info, top_funcs, defs, imports, classes)))
                out += [(t, f"{info['file']}:{attr_ref.lineno} (ref)") for t in targets]
        calls_of[did] = out

    edges, reached = {}, set()
    for x_id, x_name in marked.items():
        stack, seen = [(x_id, 0)], {x_id}
        while stack:
            did, depth = stack.pop()
            reached.add(did)
            for target, site in calls_of.get(did, []):
                if target in marked:
                    if target != x_id:
                        edges.setdefault((x_name, marked[target]), []).append(site)
                elif target not in seen and depth < MAX_LIFT_DEPTH:
                    seen.add(target)
                    stack.append((target, depth + 1))

    top_level = {}
    for did, out in calls_of.items():
        if did in reached:
            continue
        for target, site in out:
            if target in marked:
                top_level.setdefault(marked[target], []).append(site)
    return {k: sorted(set(v)) for k, v in edges.items()}, {k: sorted(set(v)) for k, v in top_level.items()}, ambiguous


# ---------- comparison ----------

def _split_depth0(text, sep):
    """Split text on single-char sep at depth 0 of `[]`/`()`/`{}`, or None if unbalanced."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
            if depth < 0:
                return None
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    if depth != 0:
        return None
    parts.append(text[start:])
    return parts


def _norm_unions(expr, _depth=0):
    """Recursively rewrite unions holding `None` to `Optional[...]` at any bracket depth (depth-capped)."""
    if _depth > 64:
        return expr
    union_parts = _split_depth0(expr, "|")
    if union_parts is None:
        return expr
    if len(union_parts) > 1:
        normed = [_norm_unions(p, _depth + 1) for p in union_parts]
        if "None" in normed:
            others = [p for p in normed if p != "None"]
            if others:
                return f"Optional[{'|'.join(others)}]"
        return "|".join(normed)
    if "[" not in expr:
        return expr
    out, i, n = [], 0, len(expr)
    while i < n:
        if expr[i] == "[":
            depth, j = 1, i + 1
            while j < n and depth > 0:
                if expr[j] == "[":
                    depth += 1
                elif expr[j] == "]":
                    depth -= 1
                j += 1
            if depth != 0:
                out.append(expr[i:])
                break
            inner = expr[i + 1:j - 1]
            args = _split_depth0(inner, ",")
            if args is None:
                out.append(expr[i:j])
            else:
                out.append("[" + ",".join(_norm_unions(a, _depth + 1) for a in args) + "]")
            i = j
        else:
            out.append(expr[i])
            i += 1
    return "".join(out)


def norm_type(t):
    """Normalise for comparison: drop spaces/quotes, typing aliases to builtins, `X | None` to Optional[X]."""
    if t is None:
        return None
    t = t.replace(" ", "").replace("'", "").replace('"', "")
    for alias, builtin in TYPING_ALIASES.items():
        t = re.sub(rf"\b{alias}\[", builtin + "[", t)
        t = re.sub(rf"\b{alias}\b", builtin, t)
    return _norm_unions(t)


def erase_dict_params(t):
    """`dict[str,Any]` -> `dict`, at any depth (bracket-aware)."""
    out, i = "", 0
    while i < len(t):
        if t.startswith("dict[", i):
            depth, j = 0, i + 4
            while j < len(t):
                depth += {"[": 1, "]": -1}.get(t[j], 0)
                j += 1
                if depth == 0:
                    break
            if depth == 0:
                out, i = out + "dict", j
            else:
                out, i = out + t[i:], len(t)
        else:
            out, i = out + t[i], i + 1
    return out


def type_match(graph_t, code_t):
    """exact | loose | mismatch. Loose: the graph names only the bare container of a parameterised
    code type at the top level (`dict` vs `dict[str, Any]`), or the types agree once every
    `dict[...]` is erased to `dict` (graph wrote `list[dict]` for `list[dict[str, Any]]`)."""
    g, c = norm_type(graph_t), norm_type(code_t)
    if g == c:
        return "exact"
    if g and c and ("[" not in g and c.split("[")[0] == g or erase_dict_params(g) == erase_dict_params(c)):
        return "loose"
    return "mismatch"


def norm_default(d):
    return None if d is None else d.replace(" ", "").replace("'", '"')


def show_default(d):
    return "no default" if d is None else f"default `{d}`"


def _split_top_keep_empty(text, sep):
    """Split text at top-level sep outside balanced brackets and quotes, keeping empty segments."""
    parts, depth, cur, quote, esc = [], 0, "", None, False
    for idx, ch in enumerate(text):
        if quote is not None:
            cur += ch
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if _is_quote_open(text, idx, ch):
            quote = ch
            cur += ch
            continue
        if ch in "[({":
            depth += 1
        elif ch in "])}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return parts


def _has_unquoted_empty_subscript(text):
    """Return True when text contains an identifier immediately followed by empty `[]` outside quotes."""
    quote, esc = None, False
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if quote is not None:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            i += 1
            continue
        if _is_quote_open(text, i, ch):
            quote = ch
            i += 1
            continue
        if ch == "[" and i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_"):
            j = i + 1
            while j < n and text[j].isspace():
                j += 1
            if j < n and text[j] == "]":
                return True
        i += 1
    return False


def _is_dotted_ident(text):
    """Return True when text is a non-empty dotted Python identifier."""
    return bool(text) and all(part.isidentifier() for part in text.split("."))


def _is_valid_type_expr(text, depth=0):
    """Return True when text is a syntactically well-formed graph/Python type expression."""
    if depth > 64:
        return False
    s = text.strip()
    if not s or not brackets_balanced(s):
        return False
    arms = _split_top_keep_empty(s, "|")
    if len(arms) > 1:
        return all(arm.strip() and _is_valid_type_expr(arm, depth + 1) for arm in arms)
    if s.startswith("(") and _find_matching_delim(s, 0, "(", ")") == len(s) - 1:
        return _is_valid_type_expr(s[1:-1], depth + 1)
    if s.endswith("?"):
        base = s[:-1].strip()
        if not base or base.endswith("?"):
            return False
        return _is_valid_type_expr(base, depth + 1)
    if s == "...":
        return True
    if _is_dotted_ident(s):
        return True
    open_idx = -1
    quote, esc = None, False
    for idx, ch in enumerate(s):
        if quote is not None:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == quote:
                quote = None
            continue
        if _is_quote_open(s, idx, ch):
            quote = ch
            continue
        if ch == "[":
            open_idx = idx
            break
    if open_idx <= 0:
        return False
    head = s[:open_idx].strip()
    if not _is_dotted_ident(head):
        return False
    close_idx = _find_matching_bracket(s, open_idx)
    if close_idx != len(s) - 1:
        return False
    inner = s[open_idx + 1:close_idx].strip()
    if not inner:
        return False
    base_head = head.rsplit(".", 1)[-1]
    if base_head == "Literal":
        parts = _split_top_keep_empty(inner, ",")
        if not parts:
            return False
        for part in parts:
            p = part.strip()
            if not p:
                return False
            try:
                ast.parse(p, mode="eval")
            except SyntaxError:
                return False
        return True
    if base_head == "Callable":
        parts = _split_top_keep_empty(inner, ",")
        if len(parts) != 2:
            return False
        args_part, ret_part = parts[0].strip(), parts[1].strip()
        if not ret_part or not _is_valid_type_expr(ret_part, depth + 1):
            return False
        if args_part == "...":
            return True
        if not (args_part.startswith("[") and _find_matching_bracket(args_part, 0) == len(args_part) - 1):
            return False
        arg_inner = args_part[1:-1].strip()
        if not arg_inner:
            return True
        arg_items = _split_top_keep_empty(arg_inner, ",")
        return all(item.strip() and _is_valid_type_expr(item, depth + 1) for item in arg_items)
    if base_head in ("tuple", "Tuple") and inner == "()":
        return True
    parts = _split_top_keep_empty(inner, ",")
    if not parts:
        return False
    return all(part.strip() and _is_valid_type_expr(part, depth + 1) for part in parts)


def _is_malformed_out_type(g_out):
    """Return True when a non-None parsed graph output type is syntactically malformed."""
    if g_out is None:
        return True
    return not _is_valid_type_expr(g_out)


def _is_malformed_out(out_dict):
    """Return True when a parsed graph output dict holds a malformed type or non-identifier name."""
    g_out = out_dict.get("type")
    if _is_malformed_out_type(g_out):
        return True
    for name in out_dict.get("names", []):
        if not name or not name.isidentifier() or name == "None":
            return True
    return False


def diff(marks, graph_nodes, lifted, top_level, conflicts=(), replaced=(), strict_types=False, missing_reasons=None):
    """Compare marks against graph contracts and return (findings, calls)."""
    findings = []

    def add(kind, where, msg):
        findings.append({"kind": kind, "where": where, "msg": msg})

    for name in conflicts:
        add("graph_node_conflict", name, f"`{name}` is declared in two graph files with another contract or `req:`")

    if replaced:
        add("info_nodes_replaced", "graphs", f"{len(replaced)} replaced by a later graph: " + ", ".join(f"`{n}`" for n in replaced))

    by_mark = {}
    for m in marks:
        where = f"{m['file']}:{m['line']}"
        first = by_mark.setdefault((m["file"], m["name"]), m)
        if first is not m:
            add("duplicate_mark", where, f"`{m['name']}` also marked at {first['file']}:{first['line']}")
        if m["def"] is None:
            add("dangling_mark", where, f"`{m['name']}` is not directly above a def")
        elif m["def"]["qualname"] not in (m["name"], drop_module_prefix(m["name"], m["file"])):
            add("mark_name_ne_qualname", where, f"mark `{m['name']}` vs def `{m['def']['qualname']}`")

    claimed, bound = {(n["module"], n["name"]) for n in graph_nodes}, set()

    def mark_of(node):
        """The mark in the node's module; else a mark of its name that no node claims (moved, or no `module:`)."""
        key = (node["module"], node["name"])
        if key not in by_mark:
            key = next((k for k in by_mark if k[1] == node["name"] and k not in claimed and k not in bound), None)
        if key is None:
            return None
        bound.add(key)
        return by_mark[key]

    reasons = missing_reasons or {}
    for node in graph_nodes:
        if not node.get("examples"):
            add("graph_examples_missing", node["module"] or "?", f"`{node['name']}` has no `examples:` line")
        m = mark_of(node)
        if m is None:
            moved = [n["module"] for n in graph_nodes if n["name"] == node["name"] and n is not node and n["module"]]
            reason = reasons.get((node["module"], node["name"]))
            msg = f"`{node['name']}`"
            if moved:
                msg += f" (a node of this name is also in `{'`, `'.join(moved)}`: moved?)"
            if reason:
                msg += f" ({reason})"
            add("graph_node_without_mark", node["module"] or "?", msg)
            continue
        where = f"{m['file']}:{m['line']}"
        d = m["def"]
        if node["module"] and m["file"] != node["module"]:
            add("module_mismatch", where, f"graph says `{node['module']}`")
        if d is None:
            continue
        code_params = {p["name"]: p for p in d["params"]}
        graph_in = {p["name"]: p for p in node["in"] if p["kind"] != "self"}
        for name in graph_in:
            if name not in code_params:
                add("input_missing_in_code", where, f"graph input `{name}` not a parameter of `{d['qualname']}`")
        for name, p in code_params.items():
            if name not in graph_in:
                add("input_missing_in_graph", where, f"parameter `{name}: {p['type']}` not in graph")
        for name, gp in graph_in.items():
            cp = code_params.get(name)
            if cp is None:
                continue
            if gp["type"] is None:
                add("input_untyped_in_graph", where, f"`{name}` has no type in graph (code: `{cp['type']}`)")
            elif cp["type"] is None:
                kind = "input_untyped_in_code" if strict_types else "info_input_untyped_in_code"
                add(kind, where, f"`{name}` has no annotation (graph: `{gp['type']}`)")
            else:
                level = type_match(gp["type"], cp["type"])
                if level == "mismatch":
                    add("input_type_mismatch", where, f"`{name}`: graph `{gp['type']}` vs code `{cp['type']}`")
                elif level == "loose":
                    add("info_type_loose", where, f"`{name}`: graph `{gp['type']}` vs code `{cp['type']}`")
            if norm_default(gp["default"]) != norm_default(cp["default"]):
                add("default_mismatch", where, f"`{name}`: graph {show_default(gp['default'])} vs code {show_default(cp['default'])}")

        g_out, c_out = node["out"]["type"], d["returns"]
        if g_out is None:
            add("output_untyped_in_graph", where, f"output has no type in graph (code: `{c_out}`)")
        elif _is_malformed_out(node["out"]):
            add("output_type_mismatch", where, f"graph `{g_out}` vs code `{c_out}`")
        elif node["name"].endswith(".__init__"):
            cls = node["name"].rsplit(".", 2)[-2]
            if norm_type(g_out) != cls:
                add("output_type_mismatch", where, f"constructor node: graph `{g_out}` vs class `{cls}`")
        elif c_out is None:
            kind = "output_untyped_in_code" if strict_types else "info_output_untyped_in_code"
            add(kind, where, f"graph `{g_out}`, no return annotation")
        else:
            level = type_match(g_out, c_out)
            if level == "mismatch":
                add("output_type_mismatch", where, f"graph `{g_out}` vs code `{c_out}`")
            elif level == "loose":
                add("info_type_loose", where, f"output: graph `{g_out}` vs code `{c_out}`")

    for key, m in by_mark.items():
        if key not in bound:
            add("mark_without_graph_node", f"{m['file']}:{m['line']}", f"`{m['name']}`")

    calls = [{"caller": x, "callee": y, "sites": sites} for (x, y), sites in sorted(lifted.items())]
    return findings, calls


KIND_TITLES = {
    "graph_node_without_mark": "Graph node without mark (no code yet)",
    "mark_without_graph_node": "Mark without graph node",
    "duplicate_mark": "Same node marked twice",
    "dangling_mark": "Mark not bound to a def",
    "mark_name_ne_qualname": "Mark name differs from def qualname",
    "module_mismatch": "Module/file mismatch",
    "graph_examples_missing": "Graph node has no `examples:`",
    "graph_node_conflict": "Same node with another contract or `req:` in two graph files",
    "input_missing_in_code": "Input in graph, not a parameter in code",
    "input_missing_in_graph": "Parameter in code, not an input in graph",
    "input_type_mismatch": "Input type mismatch",
    "input_untyped_in_graph": "Input untyped in graph (cannot compare)",
    "input_untyped_in_code": "Parameter unannotated in code (cannot compare)",
    "default_mismatch": "Default value mismatch",
    "output_type_mismatch": "Output type mismatch",
    "output_untyped_in_graph": "Output untyped in graph (cannot compare)",
    "output_untyped_in_code": "Return unannotated in code (cannot compare)",
    "info_input_untyped_in_code": "Info: parameter unannotated in code (use `--strict-types` to enforce)",
    "info_output_untyped_in_code": "Info: return unannotated in code (use `--strict-types` to enforce)",
    "info_nodes_replaced": "Info: nodes replaced by a later graph (`--layered`)",
    "info_type_loose": "Info: graph names the bare container only (loose match)",
}


def render_report(findings, marks, graph_nodes, calls, top_level, ambiguous, failed):
    drift = sum(not f["kind"].startswith("info_") for f in findings)
    out = ["# Code-Wire extractor report", "",
           f"- Marks found: {len(marks)}",
           f"- Graph nodes parsed: {len(graph_nodes)}",
           f"- Real calls between marked nodes: {len(calls)}",
           f"- Findings: {len(findings)} ({drift} drift, {len(findings) - drift} info)",
           f"- Ambiguous call resolutions (a name matched several defs): {ambiguous}",
           f"- Files that failed to parse: {len(failed)}", "",
           "Type normalisation: spaces and quotes dropped; `List/Dict/Tuple/Set` -> builtins; "
           "`X | None` and graph `X?` -> `Optional[X]`; graph `(Callable) A->B` -> `Callable[[A], B]`; graph "
           "`tuple(A a, B b)` and `tuple[A, B]` -> `tuple[A, B]`. A bare graph container (`dict`) against a "
           "parameterised code type (`dict[str, Any]`) is info (loose match), not drift.", "",
           "Call resolution is import-scoped (`f()`, `Class()` -> `__init__`, `self.m()` / `cls.m()`, "
           "imported modules/dotted chains/symbols/re-exports, constructors/classmethods, and bare function "
           "or class value refs; unknown instance `x.m()` falls back only to marked methods, "
           "same-file/imported first). Unannotated code parameters and non-constructor returns are reported "
           "as non-blocking info by default (pass `--strict-types` to enforce as drift). Line numbers "
           "reflect the marked tree. Tests excluded.", "",
           "## Counts", "", "| Kind | Count |", "|---|---|"]
    kinds = [k for k in KIND_TITLES if any(f["kind"] == k for f in findings)]
    for k in kinds:
        out.append(f"| {KIND_TITLES[k]} | {sum(f['kind'] == k for f in findings)} |")
    out += ["", "## Real calls between marked nodes", "", "| Caller | Callee | Sites |", "|---|---|---|"]
    out += [f"| `{c['caller']}` | `{c['callee']}` | {', '.join(c['sites'])} |" for c in calls]
    if top_level:
        out += ["", "Top-level sites (no marked node above them):", ""]
        out += [f"- `{y}`: {', '.join(s)}" for y, s in sorted(top_level.items())]
    for k in kinds:
        out += ["", f"## {KIND_TITLES[k]}", ""]
        out += [f"- `{f['where']}` — {f['msg']}" for f in findings if f["kind"] == k]
    if failed:
        out += ["", "## Files skipped (parse error)", ""] + [f"- `{f['file']}`: {f['error']}" for f in failed]
    return "\n".join(out) + "\n"


def _strip_mark_comments(text):
    """Strip only real Python comment lines matching MARK_RE without touching string literals."""
    lines = _split_py_lines(text, keepends=True)
    mark_lines = _mark_comment_lines(lines)
    if not mark_lines:
        return text
    return "".join(ln for idx, ln in enumerate(lines, start=1) if idx not in mark_lines)


def _read_regular_file_bytes(src, repo_root):
    """Open src safely without following symlinks or blocking on FIFOs and return its bytes or None."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(src, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        resolved = src.resolve()
        if not resolved.is_relative_to(repo_root):
            return None
        with os.fdopen(fd, "rb") as handle:
            fd = -1
            return handle.read()
    finally:
        if fd >= 0:
            os.close(fd)


def copy_py_snapshot(repo, dst, skip_out=None, strip_marks=True, errors=None):
    """Copy regular non-symlink .py files from repo into dst as writable files; return copied POSIX paths."""
    repo_root = Path(repo).resolve()
    dst_root = Path(dst)
    skip_dirs = set()
    if skip_out is not None:
        out_res = Path(skip_out).resolve()
        if out_res != repo_root and out_res.is_relative_to(repo_root):
            skip_dirs.add(out_res)
    dst_res = dst_root.resolve()
    if dst_res != repo_root and dst_res.is_relative_to(repo_root):
        skip_dirs.add(dst_res)

    def _on_walk_err(exc):
        if errors is not None:
            err_path = getattr(exc, "filename", None) or str(repo_root)
            try:
                rel_err = Path(err_path).resolve().relative_to(repo_root).as_posix()
            except (OSError, ValueError):
                rel_err = "<repo>"
            errors.append({"file": rel_err, "error": str(exc)})

    copied = []
    for cur_str, dirnames, filenames in os.walk(repo_root, followlinks=False, onerror=_on_walk_err):
        cur = Path(cur_str)
        kept_dirs = []
        for d in sorted(dirnames):
            if d in SKIP_DIRS:
                continue
            dp = cur / d
            if os.path.islink(dp):
                continue
            if skip_dirs:
                try:
                    if dp.resolve() in skip_dirs:
                        continue
                except (OSError, RuntimeError):
                    continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for name in sorted(filenames):
            if not name.endswith(".py"):
                continue
            src = cur / name
            try:
                st = os.lstat(src)
            except OSError as exc:
                if errors is not None:
                    errors.append({"file": src.relative_to(repo_root).as_posix(), "error": str(exc)})
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            try:
                raw = _read_regular_file_bytes(src, repo_root)
            except (OSError, RuntimeError) as exc:
                if errors is not None:
                    errors.append({"file": src.relative_to(repo_root).as_posix(), "error": str(exc)})
                continue
            if raw is None:
                continue
            rel_path = src.relative_to(repo_root)
            target = dst_root / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            if strip_marks:
                try:
                    text = raw.decode("utf-8")
                except UnicodeDecodeError:
                    target.write_bytes(raw)
                else:
                    target.write_bytes(_strip_mark_comments(text).encode("utf-8"))
            else:
                target.write_bytes(raw)
            copied.append(rel_path.as_posix())
    return copied


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--graph", required=True, type=Path, action="append",
                    help="graph file; repeat for several graphs over the same repo")
    ap.add_argument("--layered", action="store_true",
                    help="the graphs are successive increments: a node replaces the one of its module and name from an earlier graph")
    ap.add_argument("--path", action="append", default=[],
                    help="keep only the marks in this folder or file of the repo; repeat for more")
    ap.add_argument("--strict-types", action="store_true",
                    help="treat unannotated parameters and non-constructor returns as blocking drift")
    ap.add_argument("--clone-temp", action="store_true",
                    help="snapshot regular Python files to a temp directory, apply marks, and extract without touching --repo")
    ap.add_argument("--out", required=True, type=Path)
    args = ap.parse_args(argv)
    if not args.repo.exists():
        print(f"error: --repo does not exist: {args.repo}", file=sys.stderr)
        return 2
    if not args.repo.is_dir():
        print(f"error: --repo is not a directory: {args.repo}", file=sys.stderr)
        return 2
    if not os.access(args.repo, os.R_OK | os.X_OK):
        print(f"error: --repo is not readable or searchable: {args.repo}", file=sys.stderr)
        return 2
    try:
        os.listdir(args.repo)
    except OSError as exc:
        print(f"error: --repo is not readable: {args.repo} ({exc})", file=sys.stderr)
        return 2
    replaced = []
    graph_nodes, _, _, conflicts = load_graphs([g.read_text(encoding="utf-8") for g in args.graph], args.layered, replaced)
    missing_reasons = None
    if args.clone_temp:
        tools_dir = str(Path(__file__).resolve().parent)
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import codewire_marks
        with tempfile.TemporaryDirectory(prefix="codewire-clone-") as tmp_dir:
            work = Path(tmp_dir)
            snap_errors = []
            copy_py_snapshot(args.repo, work, skip_out=args.out, strip_marks=True, errors=snap_errors)
            _, missing = codewire_marks.emit(work, graph_nodes, check_clean=False)
            missing_reasons = {(m["module"], m["name"]): m["why"] for m in missing}
            parsed, failed = parse_files(work)
            failed.extend(snap_errors)
            tmp_resolved = str(work.resolve())
            tmp_raw = str(work)
            repo_resolved = str(args.repo.resolve())
            repo_raw = str(args.repo)
            for item in failed:
                err = item["error"]
                for prefix in (tmp_resolved, tmp_raw, repo_resolved, repo_raw):
                    if prefix and prefix in err:
                        err = err.replace(prefix, "<repo>")
                item["error"] = err
            marks = extract_marks(parsed)
            if args.path:
                keep = [p.replace("\\", "/").strip("/") for p in args.path]
                marks = [m for m in marks if any(m["file"] == k or m["file"].startswith(k + "/") for k in keep)]
            lifted, top_level, ambiguous = lift_calls(parsed, marks)
    else:
        parsed, failed = parse_files(args.repo)
        marks = extract_marks(parsed)
        if args.path:
            keep = [p.replace("\\", "/").strip("/") for p in args.path]
            marks = [m for m in marks if any(m["file"] == k or m["file"].startswith(k + "/") for k in keep)]
        lifted, top_level, ambiguous = lift_calls(parsed, marks)
    findings, calls = diff(
        marks, graph_nodes, lifted, top_level, conflicts, replaced,
        strict_types=args.strict_types, missing_reasons=missing_reasons,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "extract.json").write_text(json.dumps(
        {"marks": marks, "graph_nodes": graph_nodes, "calls": calls, "top_level_sites": top_level,
         "findings": findings, "parse_failures": failed}, indent=2, ensure_ascii=False), encoding="utf-8")
    (args.out / "diff-report.md").write_text(
        render_report(findings, marks, graph_nodes, calls, top_level, ambiguous, failed), encoding="utf-8")
    print(f"marks={len(marks)} graph_nodes={len(graph_nodes)} calls={len(calls)} "
          f"findings={len(findings)} parse_failures={len(failed)}")
    return 1 if failed or any(not f["kind"].startswith("info_") for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
