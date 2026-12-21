"""Blind specification tests for Code-Wire notation upgrade (increment cw1)."""
import io
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import codewire_examples as ce  # noqa: E402
import codewire_extract as cw  # noqa: E402
import codewire_lint as lint  # noqa: E402

ARROWS = ("->", "-->", "→", "──▶")
HOSTILE_ARROWS = (
    "--->",
    "<->",
    "<-->",
    "->>",
    "───▶",
    "──▶▶",
    "◀──▶",
    "<──▶",
    "<→",
    "←→",
    "->->",
    "-->->",
    "→→",
    "→->",
    "->→",
    "──▶──▶",
    "──▶->",
    ">->",
    "-→",
    "→>",
    "──▶>",
    "- ->",
)


def _line_no(md: str, needle: str) -> int:
    for idx, line in enumerate(md.splitlines(), start=1):
        if line.strip() == needle.strip():
            return idx
    raise AssertionError(f"line not found in fixture: {needle!r}")


def _minimal_graph(edges_body: str = "", entities_body: str = "", node_extra: str = "") -> str:
    parts = [
        "## Nodes",
        "",
        "fn",
        "req: R-1",
        "in: int x",
        "out: int y",
        "module: app/mod.py",
    ]
    if node_extra:
        parts.append(node_extra)
    if entities_body:
        parts += ["", "## Entities", "", entities_body]
    if edges_body:
        parts += ["", "## Edges", "", edges_body]
    return "\n".join(parts) + "\n"


# ---------- R-CW340-001 ----------

def test_edge_four_arrow_tokens_parse_identically():
    """R-CW340-001: all four arrow tokens in ## Edges parse identically with zero unread."""
    baseline = None
    for arrow in ARROWS:
        md = _minimal_graph(
            entities_body="[Data: x]\ndesc: state",
            edges_body=f"[Data: x] {arrow} fn\nfn {arrow} [Data: x]",
        )
        edges = cw.parse_edges(md, ["fn"])
        assert len(edges) == 2, f"expected 2 edges for arrow {arrow!r}, got {edges!r}"
        assert cw.unread(md) == [], f"unexpected unread for arrow {arrow!r}: {cw.unread(md)!r}"
        normalized = [(e["src"], e["dst"], e["when"]) for e in edges]
        if baseline is None:
            baseline = normalized
        else:
            assert normalized == baseline
    assert baseline == [
        (
            {"entity": "[Data: x]", "field": None, "node": None, "port": None},
            {"entity": None, "field": None, "node": "fn", "port": None},
            None,
        ),
        (
            {"entity": None, "field": None, "node": "fn", "port": None},
            {"entity": "[Data: x]", "field": None, "node": None, "port": None},
            None,
        ),
    ]


def test_split_edge_accepts_four_arrow_tokens():
    """R-CW340-001: split_edge splits all four arrow tokens into (src, dst) (T-43..T-46)."""
    split_edge = getattr(cw, "split_edge", None)
    assert callable(split_edge), "split_edge helper is missing"
    for arrow in ARROWS:
        assert split_edge(f"a {arrow} b") == ("a", "b")


def test_edge_when_condition_with_arrow_attaches_and_is_read():
    """R-CW340-001: when: containing an arrow attaches to prior edge with zero unread (T-57, T-75)."""
    for edge_arrow in ARROWS:
        for when_arrow in ARROWS:
            cond = f"mode {when_arrow} edit"
            md = _minimal_graph(
                entities_body="[Data: x]\ndesc: state",
                edges_body=f"[Data: x] {edge_arrow} fn\nwhen: {cond}",
            )
            edges = cw.parse_edges(md, ["fn"])
            assert len(edges) == 1, f"when: with {when_arrow!r} misparsed as edge: {edges!r}"
            assert edges[0]["when"] == cond
            assert edges[0]["src"]["entity"] == "[Data: x]"
            assert edges[0]["dst"]["node"] == "fn"
            assert cw.unread(md) == []


def test_edge_heading_and_blockquote_notes_skipped():
    """R-CW340-001: ### and > note lines containing arrows are skipped in ## Edges (T-58)."""
    md = _minimal_graph(
        entities_body="[Data: x]\ndesc: state",
        edges_body=(
            "### Flow: a -> b\n"
            "### Legacy: a ──▶ b\n"
            "> note: c -> d\n"
            "> legacy note: c ──▶ d\n"
            "[Data: x] ──▶ fn\n"
            "[Data: x] -> fn"
        ),
    )
    edges = cw.parse_edges(md, ["fn"])
    assert len(edges) == 2
    assert all(e["src"]["entity"] == "[Data: x]" and e["dst"]["node"] == "fn" for e in edges)
    assert cw.unread(md) == []


# ---------- R-CW340-002 ----------

def test_edge_source_bracketed_entity_containing_arrow():
    """R-CW340-002: source entity containing an arrow token stays intact (T-47)."""
    for inner_arrow, outer_arrow in (("->", "->"), ("──▶", "──▶"), ("-->", "->"), ("→", "-->")):
        ent = f"[Data: A{inner_arrow}B]"
        md = _minimal_graph(
            entities_body=f"{ent}\ndesc: mapping",
            edges_body=f"{ent} {outer_arrow} fn",
        )
        edges = cw.parse_edges(md, ["fn"])
        assert len(edges) == 1
        assert edges[0]["src"] == {"entity": ent, "field": None, "node": None, "port": None}
        assert edges[0]["dst"] == {"entity": None, "field": None, "node": "fn", "port": None}
        assert cw.unread(md) == []
    split_edge = getattr(cw, "split_edge", None)
    assert callable(split_edge), "split_edge helper is missing"
    assert split_edge("[Data: A->B] -> fn") == ("[Data: A->B]", "fn")


def test_edge_dest_bracketed_entity_containing_arrow():
    """R-CW340-002: destination entity containing an arrow token stays intact (T-48)."""
    for inner_arrow, outer_arrow in (("->", "->"), ("──▶", "──▶"), ("-->", "->"), ("→", "──▶")):
        ent = f"[Data: A{inner_arrow}B]"
        md = _minimal_graph(
            entities_body=f"{ent}\ndesc: mapping",
            edges_body=f"fn {outer_arrow} {ent}",
        )
        edges = cw.parse_edges(md, ["fn"])
        assert len(edges) == 1
        assert edges[0]["src"] == {"entity": None, "field": None, "node": "fn", "port": None}
        assert edges[0]["dst"] == {"entity": ent, "field": None, "node": None, "port": None}
        assert cw.unread(md) == []
    split_edge = getattr(cw, "split_edge", None)
    assert callable(split_edge), "split_edge helper is missing"
    assert split_edge("fn -> [Data: A->B]") == ("fn", "[Data: A->B]")


def test_edge_nested_index_brackets_and_field():
    """R-CW340-002: entity with nested index brackets and .field stays intact (T-49, T-60)."""
    for arrow in ("->", "──▶"):
        md = _minimal_graph(
            entities_body="[Data: items[0]]\ndesc: slot zero",
            edges_body=(
                f"[Data: items[0]] {arrow} fn\n"
                f"[Data: items[0]].v {arrow} fn\n"
                f"fn {arrow} [Data: items[0]].v"
            ),
        )
        edges = cw.parse_edges(md, ["fn"])
        assert len(edges) == 3
        assert edges[0]["src"] == {"entity": "[Data: items[0]]", "field": None, "node": None, "port": None}
        assert edges[1]["src"] == {"entity": "[Data: items[0]]", "field": "v", "node": None, "port": None}
        assert edges[2]["dst"] == {"entity": "[Data: items[0]]", "field": "v", "node": None, "port": None}
        assert cw.unread(md) == []
    split_edge = getattr(cw, "split_edge", None)
    assert callable(split_edge), "split_edge helper is missing"
    assert split_edge("[Data: items[0]] -> fn") == ("[Data: items[0]]", "fn")
    bad_field_md = _minimal_graph(
        entities_body="[Data: items[0]]\ndesc: slot zero",
        edges_body="[Data: items[0]] bad -> fn",
    )
    assert cw.unread(bad_field_md) != []


# ---------- R-CW340-003 ----------

def test_malformed_edge_empty_endpoints_omitted_and_unread():
    """R-CW340-003: empty source or destination edge endpoints are omitted and unread (T-54)."""
    for bad in ("-> b", "a ->", "──▶ b", "a ──▶", "--> b", "a -->", "→ b", "a →"):
        md = _minimal_graph(edges_body=bad)
        assert cw.parse_edges(md, ["a", "b"]) == [], f"emitted edge for {bad!r}"
        unread_lines = {u["line"] for u in cw.unread(md)}
        assert _line_no(md, bad) in unread_lines, f"missing unread for {bad!r}"


def test_malformed_edge_multiple_outer_arrows_omitted_and_unread():
    """R-CW340-003: multiple outer arrows on an edge line are omitted and unread (T-50, T-76)."""
    for bad in ("a -> b -> c", "a ──▶ b ──▶ c", "a -> b ──▶ c", "a --> b → c"):
        md = _minimal_graph(edges_body=bad)
        assert cw.parse_edges(md, ["a", "b", "c"]) == [], f"emitted edge for {bad!r}"
        unread_lines = {u["line"] for u in cw.unread(md)}
        assert _line_no(md, bad) in unread_lines, f"missing unread for {bad!r}"


def test_malformed_edge_hostile_arrows_omitted_and_unread():
    """R-CW340-003: hostile arrow tokens in ## Edges are omitted and unread (T-51..T-53, T-76)."""
    for hostile in HOSTILE_ARROWS:
        bad = f"a {hostile} b"
        md = _minimal_graph(edges_body=bad)
        assert cw.parse_edges(md, ["a", "b"]) == [], f"emitted edge for hostile {bad!r}"
        unread_lines = {u["line"] for u in cw.unread(md)}
        assert _line_no(md, bad) in unread_lines, f"missing unread for hostile {bad!r}"


def test_malformed_edge_unbalanced_brackets_omitted_and_unread():
    """R-CW340-003: unbalanced square brackets in edge endpoints are omitted and unread (T-55, T-56)."""
    cases = (
        "a] -> b",
        "fn -> [Data: x",
        "] [Data: x -> fn",
        "fn ──▶ [Data: x",
        "[Data: x ──▶ fn",
        "[Data: a[0] -> fn",
        "[Data: x]] -> fn",
    )
    for bad in cases:
        md = _minimal_graph(edges_body=bad)
        assert cw.parse_edges(md, ["a", "b", "fn"]) == [], f"emitted edge for {bad!r}"
        unread_lines = {u["line"] for u in cw.unread(md)}
        assert _line_no(md, bad) in unread_lines, f"missing unread for {bad!r}"


def test_when_after_malformed_edge_does_not_attach_and_is_unread():
    """R-CW340-003: when: after a malformed edge does not attach to earlier edge and is unread (T-59)."""
    for bad_line in ("bad_line", "a -> b -> c", "a ---> b", "fn -> [Data: broken"):
        md = _minimal_graph(
            entities_body="[Data: x]\ndesc: state",
            edges_body=f"[Data: x] ──▶ fn\n{bad_line}\nwhen: ready",
        )
        edges = cw.parse_edges(md, ["fn"])
        assert len(edges) == 1
        assert edges[0]["when"] is None, f"when: attached past malformed line {bad_line!r}"
        unread_lines = {u["line"] for u in cw.unread(md)}
        assert _line_no(md, bad_line) in unread_lines
        assert _line_no(md, "when: ready") in unread_lines


def test_split_edge_returns_none_for_malformed_lines():
    """R-CW340-003: split_edge returns None on all malformed edge forms (T-50..T-56)."""
    split_edge = getattr(cw, "split_edge", None)
    assert callable(split_edge), "split_edge helper is missing"
    bad_cases = (
        "-> b",
        "a ->",
        "a -> b -> c",
        "a ---> b",
        "a <-> b",
        "a <--> b",
        "a ->> b",
        "a ───▶ b",
        "a ──▶▶ b",
        "a] -> b",
        "fn -> [Data: x",
        "] [Data: x -> fn",
    )
    for bad in bad_cases:
        assert split_edge(bad) is None, f"split_edge accepted malformed line {bad!r}"


# ---------- R-CW340-004 ----------

def test_entity_offers_four_arrow_tokens_parse_cleanly():
    """R-CW340-004: entity offers: with and without source parse identically across all four arrows (T-72, T-75)."""
    for arrow in ARROWS:
        md = _minimal_graph(
            entities_body=(
                "[Interface: help line]\n"
                "desc: keys\n"
                f'offers: (T-8, step 2) "a Add" {arrow} LogStore.push_line\n'
                f'offers: "q" {arrow} quit'
            ),
        )
        ents = cw.parse_entity_blocks(md)
        assert len(ents) == 1
        assert ents[0]["offers"] == [
            {
                "source": {"thread": "T-8", "step": "step 2", "root": None},
                "control": "a Add",
                "node": "LogStore.push_line",
            },
            {
                "source": None,
                "control": "q",
                "node": "quit",
            },
        ], f"offers parse mismatch for arrow {arrow!r}"
        assert cw.unread(md) == [], f"unexpected unread for offers arrow {arrow!r}: {cw.unread(md)!r}"


def test_entity_offers_hostile_arrows_rejected_as_unread():
    """R-CW340-004: hostile arrow prefixes and sequences in offers: are rejected and unread (T-77)."""
    hostile_offers = (
        'offers: "q" ->->quit',
        'offers: "q" →->quit',
        'offers: "q" ->>quit',
        'offers: "q" ──▶▶quit',
        'offers: "q" ---> quit',
        'offers: "q" <-> quit',
        'offers: "q" <--> quit',
        'offers: "q" ───▶ quit',
        'offers: "q" -> quit->other',
        'offers: "q" -> quit--->',
        'offers: "q" -> quit>>',
    )
    for bad_offer in hostile_offers:
        md = _minimal_graph(entities_body=f"[Interface: help]\ndesc: keys\n{bad_offer}")
        ents = cw.parse_entity_blocks(md)
        assert ents[0]["offers"] == [], f"accepted hostile offer {bad_offer!r}"
        unread_lines = {u["line"] for u in cw.unread(md)}
        assert _line_no(md, bad_offer) in unread_lines, f"missing unread for hostile offer {bad_offer!r}"


# ---------- R-CW340-005 ----------

def test_entity_sequence_four_arrow_tokens_parse_in_order():
    """R-CW340-005: sequence: steps separated by all four arrow tokens parse in order with zero unread (T-61, T-73)."""
    for arrow in ARROWS:
        md = _minimal_graph(
            entities_body=(
                "[Data: stack_a]\n"
                "desc: lines\n"
                "sequence:\n"
                f"  logOpen: LogStore.clear {arrow} LogStore.push_line wins {arrow} write_alarms"
            ),
        )
        ents = cw.parse_entity_blocks(md)
        assert ents[0]["sequence"] == [
            {
                "event": "logOpen",
                "steps": [
                    {"node": "LogStore.clear", "wins": False, "early": False},
                    {"node": "LogStore.push_line", "wins": True, "early": False},
                    {"node": "write_alarms", "wins": False, "early": False},
                ],
            }
        ], f"sequence parse mismatch for arrow {arrow!r}"
        assert cw.unread(md) == [], f"unexpected unread for sequence arrow {arrow!r}"


def test_entity_sequence_preserves_arrows_inside_parens():
    """R-CW340-005: arrows inside balanced parenthetical notes do not split sequence steps (T-62)."""
    for inner_arrow, outer_arrow in (("->", "->"), ("→", "→"), ("──▶", "──▶"), ("-->", "->")):
        md = _minimal_graph(
            entities_body=(
                "[Data: stack_a]\n"
                "desc: lines\n"
                "sequence:\n"
                f"  ev: f (maps a{inner_arrow}b) {outer_arrow} g"
            ),
        )
        ents = cw.parse_entity_blocks(md)
        assert ents[0]["sequence"] == [
            {
                "event": "ev",
                "steps": [
                    {"node": "f", "wins": False, "early": False},
                    {"node": "g", "wins": False, "early": False},
                ],
            }
        ]
        assert cw.unread(md) == []


def test_entity_sequence_empty_step_and_empty_tail_unread_no_crash():
    """R-CW340-005: empty step or empty sequence tail is unread and parse_text never raises (T-63, T-74, T-78)."""
    step_cases = (
        ("  reload: write_alarms -> ", [{"node": "write_alarms", "wins": False, "early": False}]),
        ("  reload: write_alarms → ", [{"node": "write_alarms", "wins": False, "early": False}]),
        ("  reload: -> write_alarms", [{"node": "write_alarms", "wins": False, "early": False}]),
        ("  reload: a -> -> b", [
            {"node": "a", "wins": False, "early": False},
            {"node": "b", "wins": False, "early": False},
        ]),
    )
    for seq_line, expected_steps in step_cases:
        md = _minimal_graph(
            entities_body=f"[Data: stack_a]\ndesc: lines\nsequence:\n{seq_line}",
        )
        parsed = cw.parse_text(md)
        assert parsed["entities"][0]["sequence"][0]["steps"] == expected_steps
        unread_lines = {u["line"] for u in parsed["unread"]}
        assert _line_no(md, seq_line) in unread_lines, f"missing unread for {seq_line!r}"

    for tail_line in ("  reload:", "  reload:   "):
        md = _minimal_graph(
            entities_body=f"[Data: stack_a]\ndesc: lines\nsequence:\n{tail_line}",
        )
        parsed = cw.parse_text(md)
        seq = parsed["entities"][0]["sequence"]
        assert seq in ([], [{"event": "reload", "steps": []}])
        unread_lines = {u["line"] for u in parsed["unread"]}
        assert _line_no(md, tail_line) in unread_lines, f"missing unread for {tail_line!r}"


def test_entity_sequence_unbalanced_parens_and_hostile_arrows_unread():
    """R-CW340-005: unbalanced parens and hostile arrows in sequence: are unread without raising (T-78)."""
    bad_lines = (
        "  reload: f (unclosed -> g",
        "  reload: f ) -> g",
        "  reload: f (a -> b)) -> g",
        "  reload: a ---> b",
        "  reload: a <-> b",
        "  reload: a <--> b",
        "  reload: a ->> b",
        "  reload: a ───▶ b",
        "  reload: a ──▶▶ b",
    )
    for seq_line in bad_lines:
        md = _minimal_graph(
            entities_body=f"[Data: stack_a]\ndesc: lines\nsequence:\n{seq_line}",
        )
        parsed = cw.parse_text(md)
        unread_lines = {u["line"] for u in parsed["unread"]}
        assert _line_no(md, seq_line) in unread_lines, f"missing unread for {seq_line!r}"


def test_split_sequence_helper_behavior():
    """R-CW340-005: split_sequence splits outer arrows outside parens and keeps empty segments (T-61..T-63)."""
    split_sequence = getattr(cw, "split_sequence", None)
    assert callable(split_sequence), "split_sequence helper is missing"
    assert split_sequence("clear -> push wins -> write") == ["clear", "push wins", "write"]
    assert split_sequence("clear --> push wins ──▶ write → done") == ["clear", "push wins", "write", "done"]
    assert split_sequence("f (maps a->b) -> g") == ["f (maps a->b)", "g"]
    assert split_sequence("a -> ") == ["a", ""]


# ---------- R-CW340-006 ----------

def test_parse_step_early_read_and_symbolic_marker():
    """R-CW340-006: early-read and (!) both set early=True with wins=False (T-64, T-65)."""
    assert cw.parse_step("write_alarms early-read") == {"node": "write_alarms", "wins": False, "early": True}
    assert cw.parse_step("write_alarms (!)") == {"node": "write_alarms", "wins": False, "early": True}
    assert cw.parse_step("write_alarms (!) (stale)") == {"node": "write_alarms", "wins": False, "early": True}
    assert cw.parse_step("write_alarms early-read (stale)") == {"node": "write_alarms", "wins": False, "early": True}


def test_parse_step_wins_and_early_both_orders_with_prose():
    """R-CW340-006: early-read or (!) with wins in either order and optional prose (T-66..T-69)."""
    cases = (
        "write_alarms early-read wins",
        "write_alarms wins early-read",
        "write_alarms early-read wins (stale)",
        "write_alarms wins early-read (stale)",
        "write_alarms (!) wins",
        "write_alarms wins (!)",
        "write_alarms (!) wins (stale)",
        "write_alarms wins (!) (stale)",
    )
    for raw in cases:
        assert cw.parse_step(raw) == {"node": "write_alarms", "wins": True, "early": True}, raw
    md = _minimal_graph(
        entities_body=(
            "[Data: stack_a]\n"
            "desc: lines\n"
            "sequence:\n"
            "  reload: write_alarms early-read -> LogStore.load wins"
        ),
    )
    steps = cw.parse_entity_blocks(md)[0]["sequence"][0]["steps"]
    assert steps == [
        {"node": "write_alarms", "wins": False, "early": True},
        {"node": "LogStore.load", "wins": True, "early": False},
    ]


def test_parse_step_ignores_flags_in_prose_and_identifier():
    """R-CW340-006: flag words inside trailing prose or joined to a node name are ignored (T-70)."""
    assert cw.parse_step("LogStore.load (replaces early-read)") == {
        "node": "LogStore.load",
        "wins": False,
        "early": False,
    }
    assert cw.parse_step("LogStore.load (replaces wins)") == {
        "node": "LogStore.load",
        "wins": False,
        "early": False,
    }
    assert cw.parse_step("LogStore.load (note (!))") == {
        "node": "LogStore.load",
        "wins": False,
        "early": False,
    }
    assert cw.parse_step("my_early-read") == {
        "node": "my_early-read",
        "wins": False,
        "early": False,
    }
    assert cw.parse_step("my_wins") == {
        "node": "my_wins",
        "wins": False,
        "early": False,
    }


def test_parse_step_empty_input_no_crash():
    """R-CW340-006: empty or whitespace step input returns empty node without raising (T-71)."""
    assert cw.parse_step("") == {"node": "", "wins": False, "early": False}
    assert cw.parse_step("   ") == {"node": "", "wins": False, "early": False}


# ---------- R-CW340-007 ----------

def _example_node(example_line: str) -> list[dict]:
    md = (
        "## Nodes\n\n"
        "write_alarms\n"
        "req: R-12\n"
        "in: list[str] alarms\n"
        "out: str status\n"
        "module: logtool/store.py\n"
        f"examples: {example_line}\n"
    )
    return cw.parse_graph(md)


def test_expect_none_four_arrow_tokens_ok_and_drift():
    """R-CW340-007: end-anchored expect none works across all four arrow tokens for 0 and 1 calls (T-86..T-89)."""
    trace_zero = {"P": {"_steps": ["P2"], "write_alarms": []}}
    trace_one = {"P": {"_steps": ["P2"], "write_alarms": [{"step": "P2", "out": "ok"}]}}
    for arrow in ARROWS:
        nodes = _example_node(f"(P, P2) no alarms {arrow} expect none")
        rows_zero = ce.check(nodes, trace_zero)
        assert len(rows_zero) == 1
        assert rows_zero[0][2] == "ok", f"expected ok for 0 calls with {arrow!r}, got {rows_zero[0]!r}"
        rows_one = ce.check(nodes, trace_one)
        assert len(rows_one) == 1
        assert rows_one[0][2] == "drift", f"expected drift for 1 call with {arrow!r}, got {rows_one[0]!r}"
        assert "1 time(s)" in rows_one[0][3]


def test_expect_none_ignores_mid_line_occurrence():
    """R-CW340-007: mid-line arrow + expect none is not treated as expect-none (T-90)."""
    for arrow in ("->", "→"):
        line = f'(P, P2) note "a {arrow} expect none" {arrow} status "ok"'
        nodes = _example_node(line)
        trace = {
            "P": {
                "_steps": ["P2"],
                "write_alarms": [{"step": "P2", "in": {"note": f"a {arrow} expect none"}, "out": "ok"}],
            }
        }
        rows = ce.check(nodes, trace)
        assert len(rows) == 1
        assert rows[0][2] == "ok", f"mid-line expect none misclassified for {arrow!r}: {rows[0]!r}"


def test_expect_none_rejects_hostile_arrows():
    """R-CW340-007: hostile arrows before expect none are not matched as expect-none (T-91)."""
    trace_zero = {"P": {"_steps": ["P2"], "write_alarms": []}}
    trace_one = {"P": {"_steps": ["P2"], "write_alarms": [{"step": "P2", "out": "ok"}]}}
    for hostile in HOSTILE_ARROWS:
        nodes = _example_node(f"(P, P2) no alarms {hostile} expect none")
        rows_zero = ce.check(nodes, trace_zero)
        assert rows_zero[0][2] != "ok", f"hostile {hostile!r} matched expect none on zero calls"
        rows_one = ce.check(nodes, trace_one)
        assert rows_one[0][2] == "no_anchor", (
            f"hostile {hostile!r} should fall through to no_anchor, got {rows_one[0]!r}"
        )


# ---------- R-CW340-008 ----------

def test_split_top_respects_quotes_and_escapes():
    """R-CW340-008: split_top ignores separators and brackets inside quoted strings (T-01..T-03)."""
    assert cw.split_top('str sep=";"; int n=1', ";") == ['str sep=";"', "int n=1"]
    assert cw.split_top('str sep="["; int n=1', ";") == ['str sep="["', "int n=1"]
    assert cw.split_top('Literal["a]b,c"], int', ",") == ['Literal["a]b,c"]', "int"]
    assert cw.split_top(r'str sep="\";"; int n=1', ";") == [r'str sep="\";"', "int n=1"]
    assert cw.split_top("str sep=';'; int n=1", ";") == ["str sep=';'", "int n=1"]
    assert cw.in_items('str sep=";"; str open="["; int n=1') == ['str sep=";"', 'str open="["', "int n=1"]


def test_parse_decl_four_default_spacing_forms_and_callable():
    """R-CW340-008: all four default spacing forms and callable defaults match spaced defaults (T-07..T-10, T-18, T-19)."""
    expected = {"kind": "value", "type": "int", "name": "x", "default": "0"}
    for raw in ("int x=0", "int x = 0", "int x= 0", "int x =0"):
        assert cw.parse_decl(raw) == expected, f"parse_decl mismatch for {raw!r}"
    assert cw.parse_decl("(Callable) int->bool fn=None") == {
        "kind": "callable",
        "type": "Callable[[int], bool]",
        "name": "fn",
        "default": "None",
    }
    split_default = getattr(cw, "split_default", None)
    assert callable(split_default), "split_default helper is missing"
    for raw in ("int x=0", "int x = 0", "int x= 0", "int x =0"):
        assert split_default(raw) == ("int x", "0")


def test_parse_decl_ignores_equals_inside_brackets_and_quotes():
    """R-CW340-008: = inside brackets, quotes, or escaped quotes is not split as default separator (T-11, T-12)."""
    assert cw.parse_decl('Literal["a=b"] mode=\'a=b\'') == {
        "kind": "value",
        "type": 'Literal["a=b"]',
        "name": "mode",
        "default": "'a=b'",
    }
    assert cw.parse_decl(r'str s="a\"=b"') == {
        "kind": "value",
        "type": "str",
        "name": "s",
        "default": r'"a\"=b"',
    }
    split_default = getattr(cw, "split_default", None)
    assert callable(split_default), "split_default helper is missing"
    assert split_default('Literal["a=b"] mode=\'a=b\'') == ('Literal["a=b"] mode', "'a=b'")
    assert split_default(r'str s="a\"=b"') == ("str s", r'"a\"=b"')


def test_split_default_ignores_comparison_and_walrus_operators():
    """R-CW340-008: comparison operators and walrus operator are never split as defaults (T-15, T-16)."""
    split_default = getattr(cw, "split_default", None)
    assert callable(split_default), "split_default helper is missing"
    for op in ("==", "!=", "<=", ">=", ":="):
        raw = f"int x{op}0"
        assert split_default(raw) == (raw, None), f"split_default split on {op!r}"
        assert cw.parse_decl(raw)["default"] is None, f"parse_decl split on {op!r}"


# ---------- R-CW340-009 ----------

def test_parse_out_bracketed_tuple_unnamed_trailing_variadic_empty():
    """R-CW340-009: bracketed tuple/Tuple unnamed, trailing name, variadic, empty, and None (T-28..T-30, T-32, T-33)."""
    assert cw.parse_out("tuple[int, str]") == {"type": "tuple[int, str]", "names": [], "raw": "tuple[int, str]"}
    assert cw.parse_out("Tuple[int, str]") == {"type": "tuple[int, str]", "names": [], "raw": "Tuple[int, str]"}
    assert cw.parse_out("tuple[int, str] pair") == {
        "type": "tuple[int, str]",
        "names": ["pair"],
        "raw": "tuple[int, str] pair",
    }
    assert cw.parse_out("tuple[int, ...]") == {"type": "tuple[int, ...]", "names": [], "raw": "tuple[int, ...]"}
    assert cw.parse_out("tuple[()]") == {"type": "tuple[()]", "names": [], "raw": "tuple[()]"}
    assert cw.parse_out("None") == {"type": "None", "names": [], "raw": "None"}


def test_parse_out_all_named_bracketed_and_legacy_parenthesized_tuple():
    """R-CW340-009: all-named bracketed tuple and legacy parenthesized tuple extract types and names (T-31, T-38)."""
    assert cw.parse_out("tuple[int count, str? label]") == {
        "type": "tuple[int, Optional[str]]",
        "names": ["count", "label"],
        "raw": "tuple[int count, str? label]",
    }
    assert cw.parse_out("tuple(list[int] values, str? note)") == {
        "type": "tuple[list[int], Optional[str]]",
        "names": ["values", "note"],
        "raw": "tuple(list[int] values, str? note)",
    }
    md = (
        "## Nodes\n\n"
        "fn\n"
        "req: R-1\n"
        "in: int x\n"
        "out: tuple[int count, str? label]\n"
        "volatile: count, label\n"
        "module: app/mod.py\n"
    )
    assert cw.unread(md) == []


def test_parse_out_optional_and_none_union_tuple_forms():
    """R-CW340-009: optional ? and PEP 604 | None suffixes with and without trailing name (T-34..T-37)."""
    assert cw.parse_out("tuple[int, str]?") == {
        "type": "Optional[tuple[int, str]]",
        "names": [],
        "raw": "tuple[int, str]?",
    }
    assert cw.parse_out("tuple[int, str]? pair") == {
        "type": "Optional[tuple[int, str]]",
        "names": ["pair"],
        "raw": "tuple[int, str]? pair",
    }
    assert cw.parse_out("tuple[int, str] | None") == {
        "type": "Optional[tuple[int, str]]",
        "names": [],
        "raw": "tuple[int, str] | None",
    }
    assert cw.parse_out("tuple[int, str] | None pair") == {
        "type": "Optional[tuple[int, str]]",
        "names": ["pair"],
        "raw": "tuple[int, str] | None pair",
    }


def test_parse_out_partial_naming_drops_names():
    """R-CW340-009: partial inner naming inside tuple[...] drops names to avoid index corruption (T-39)."""
    assert cw.parse_out("tuple[int, float took]") == {
        "type": "tuple[int, float]",
        "names": [],
        "raw": "tuple[int, float took]",
    }
    assert cw.parse_out("tuple[int count, float]") == {
        "type": "tuple[int, float]",
        "names": [],
        "raw": "tuple[int count, float]",
    }


def test_parse_tuple_elem_all_element_forms():
    """R-CW340-009: parse_tuple_elem parses bare, generic, union, optional, and callable elements (T-22..T-27)."""
    parse_tuple_elem = getattr(cw, "parse_tuple_elem", None)
    assert callable(parse_tuple_elem), "parse_tuple_elem helper is missing"
    assert parse_tuple_elem("int") == ("int", None)
    assert parse_tuple_elem("dict[str, int] counts") == ("dict[str, int]", "counts")
    assert parse_tuple_elem("int | None") == ("int | None", None)
    assert parse_tuple_elem("str? label") == ("Optional[str]", "label")
    assert parse_tuple_elem("(Callable) int->str fn") == ("Callable[[int], str]", "fn")
    assert parse_tuple_elem("int -> str") == ("Callable[[int], str]", None)


def test_norm_type_nested_none_union_and_preserves_three_way_union():
    """R-CW340-009: norm_type rewrites nested and multi-member None unions consistently with Optional[...] (T-80, T-81)."""
    assert cw.norm_type("tuple[int | None, str]") == "tuple[Optional[int],str]"
    assert cw.norm_type("tuple[None | int, str]") == "tuple[Optional[int],str]"
    assert cw.norm_type("tuple[int | None, str]") == cw.norm_type("tuple[Optional[int], str]")
    assert cw.norm_type("None | int") == "Optional[int]"
    assert cw.norm_type("tuple[int | str | None, bool]") == "tuple[Optional[int|str],bool]"
    assert cw.norm_type("int | str | None") == "Optional[int|str]"
    assert cw.type_match(cw.graph_type("(int | str)?"), "int | str | None") == "exact"
    assert cw.type_match("int | str | None", "Optional[int | str]") == "exact"
    parsed_nested = cw.parse_out("tuple[int | None, str]")
    assert parsed_nested["names"] == []
    assert cw.type_match(parsed_nested["type"], "tuple[Optional[int], str]") == "exact"


# ---------- R-CW340-010 ----------

def test_unbalanced_brackets_do_not_raise_in_type_helpers():
    """R-CW340-010: unbalanced brackets and deep nesting never raise in type helpers (T-04..T-06, T-82..T-84)."""
    assert cw.nested_optional("Sequence[int?]?") == "Optional[Sequence[Optional[int]]]"
    out_nested_1 = cw.nested_optional("int]?")
    out_nested_2 = cw.nested_optional("list[int]]?")
    assert isinstance(out_nested_1, str) and out_nested_1
    assert isinstance(out_nested_2, str) and out_nested_2
    assert cw.erase_dict_params("list[dict[str,Any]]") == "list[dict]"
    assert cw.erase_dict_params("dict[str,int") == "dict[str,int"
    assert cw.norm_type("dict[str, int") == "dict[str,int"
    assert cw.type_match("dict[str, int", "dict[str, int]") == "mismatch"
    deep = "list[" * 600 + "int" + "]" * 600
    assert isinstance(cw.norm_type(deep), str)


def test_malformed_decl_empty_sides_and_unclosed_bracket():
    """R-CW340-010: empty default, empty lhs, or unclosed/mismatched bracket keeps default None and preserves token (T-13, T-14, T-17, T-20, T-21)."""
    assert cw.parse_decl("int x=") == {"kind": "value", "type": "int", "name": "x=", "default": None}
    assert cw.parse_decl("=0") == {"kind": "untyped", "type": None, "name": "=0", "default": None}
    assert cw.parse_decl("dict[str, int x=0") == {
        "kind": "untyped",
        "type": None,
        "name": "dict[str, int x=0",
        "default": None,
    }
    assert cw.parse_decl("dict[str, int) x=0") == {
        "kind": "untyped",
        "type": None,
        "name": "dict[str, int) x=0",
        "default": None,
    }
    assert cw.parse_decl("int x = [1, 2)") == {
        "kind": "untyped",
        "type": None,
        "name": "int x = [1, 2)",
        "default": None,
    }
    split_default = getattr(cw, "split_default", None)
    assert callable(split_default), "split_default helper is missing"
    assert split_default("int x=") == ("int x=", None)
    assert split_default("=0") == ("=0", None)
    assert split_default("dict[str, int x=0") == ("dict[str, int x=0", None)
    assert split_default("dict[str, int]] x=0") == ("dict[str, int]] x=0", None)
    assert split_default("dict[str, int) x=0") == ("dict[str, int) x=0", None)
    assert split_default("int x = [1, 2)") == ("int x = [1, 2)", None)


def test_malformed_tuple_outputs_preserve_non_none_type():
    """R-CW340-010: malformed bracketed and legacy parenthesized tuple outputs keep non-None type, empty names, and surface in diff (T-40..T-42)."""
    for bad in (
        "tuple[int, str",
        "tuple[]",
        "tuple[int a, str b] pair",
        "tuple(int a, str b))",
        "tuple(dict[str, int a)",
        "tuple(int a, str b) (note)",
    ):
        parsed = cw.parse_out(bad)
        assert parsed["type"] == bad, f"lost raw type on {bad!r}: {parsed!r}"
        assert parsed["names"] == [], f"leaked names on {bad!r}: {parsed!r}"
    marks = [{
        "name": "fn",
        "reqs": ["R-1"],
        "file": "app/mod.py",
        "line": 1,
        "def": {"qualname": "fn", "line": 2, "params": [], "returns": "tuple[int, str]"},
    }]
    gnode = cw.parse_graph("## Nodes\n\nfn\nreq: R-1\nin: (none)\nout: tuple[int, str\nmodule: app/mod.py\nexamples: (T) -> `1`\n")
    findings, _ = cw.diff(marks, gnode, {}, {})
    assert any(f["kind"] == "output_type_mismatch" for f in findings)


def test_unread_flags_unbalanced_declaration_brackets():
    """R-CW340-010: unread reports unbalanced brackets in node in:/out: while accepting quoted brackets (T-79)."""
    bad_out = (
        "## Nodes\n\n"
        "fn\n"
        "req: R-1\n"
        "in: int x\n"
        "out: tuple[int, str\n"
        "module: app/mod.py\n"
    )
    assert _line_no(bad_out, "out: tuple[int, str") in {u["line"] for u in cw.unread(bad_out)}

    bad_in = (
        "## Nodes\n\n"
        "fn\n"
        "req: R-1\n"
        "in: dict[str, int x=0\n"
        "out: int y\n"
        "module: app/mod.py\n"
    )
    assert _line_no(bad_in, "in: dict[str, int x=0") in {u["line"] for u in cw.unread(bad_in)}

    extra_close = (
        "## Nodes\n\n"
        "fn\n"
        "req: R-1\n"
        "in: list[int]] xs\n"
        "out: int y\n"
        "module: app/mod.py\n"
    )
    assert _line_no(extra_close, "in: list[int]] xs") in {u["line"] for u in cw.unread(extra_close)}

    quoted_bracket = (
        "## Nodes\n\n"
        "fn\n"
        "req: R-1\n"
        'in: str open="["; int n=1\n'
        "out: tuple[int, str]\n"
        "module: app/mod.py\n"
    )
    assert cw.unread(quoted_bracket) == []


# ---------- R-CW340-011 ----------

LEGACY_UNICODE_GRAPH = """\
## Nodes

write_alarms
req: R-12
in: list[str] alarms; str path = "logs/alarms.txt"
out: tuple(int count, str? note)
func: writes alarm lines
module: logtool/store.py
examples: (T-8) alarms "A 10:02" → count `1`

## Entities

[Data: stack_a]
in: list[str]
desc: active alarms
sequence:
  reload: write_alarms (!) → LogStore.load wins

[Interface: help line]
desc: keys
offers: (T-8, step 2) "a Add" → write_alarms

## Edges

[Data: stack_a] ──▶ write_alarms
when: mode is active

## Findings

finding H-1 stale read
anchor: write_alarms
seen: old lines
cause: early read
effect: wrong output
decision: reorder
"""

PURE_ASCII_GRAPH = """\
## Nodes

write_alarms
req: R-12
in: list[str] alarms; str path="logs/alarms.txt"
out: tuple[int count, str? note]
func: writes alarm lines
module: logtool/store.py
examples: (T-8) alarms "A 10:02" -> count `1`

## Entities

[Data: stack_a]
in: list[str]
desc: active alarms
sequence:
  reload: write_alarms early-read -> LogStore.load wins

[Interface: help line]
desc: keys
offers: (T-8, step 2) "a Add" --> write_alarms

## Edges

[Data: stack_a] -> write_alarms
when: mode -> active

## Findings

finding H-1 stale read
anchor: write_alarms
seen: old lines
cause: early read
effect: wrong output
decision: reorder
"""


def test_backwards_compat_arrow_constant_and_legacy_unicode_graph():
    """R-CW340-011: ARROW constant, exact 5 JSON keys, decl sub-keys, and legacy Unicode parse stay intact."""
    assert cw.ARROW == "──▶"
    parsed = cw.parse_text(LEGACY_UNICODE_GRAPH)
    assert set(parsed.keys()) == {"nodes", "entities", "edges", "findings", "unread"}
    assert parsed["unread"] == []
    assert len(parsed["nodes"]) == 1
    for decl in parsed["nodes"][0]["in"]:
        assert set(decl.keys()) == {"kind", "type", "name", "default"}
    assert parsed["nodes"][0]["in"][1] == {
        "kind": "value",
        "type": "str",
        "name": "path",
        "default": '"logs/alarms.txt"',
    }
    assert parsed["nodes"][0]["out"]["type"] == "tuple[int, Optional[str]]"
    assert parsed["nodes"][0]["out"]["names"] == ["count", "note"]
    assert parsed["entities"][0]["sequence"][0]["steps"] == [
        {"node": "write_alarms", "wins": False, "early": True},
        {"node": "LogStore.load", "wins": True, "early": False},
    ]
    assert parsed["entities"][1]["offers"][0]["node"] == "write_alarms"
    assert len(parsed["edges"]) == 1
    assert parsed["edges"][0]["when"] == "mode is active"
    assert len(parsed["findings"]) == 1
    mod_graph = (
        "## Nodes\n\nfn\nreq: R-1\nin: str user's; int n\nout: None\n"
        "modify: [Data: user's store] (replace); [Data: x] (clear)\nmodule: m.py\n"
    )
    assert cw.unread(mod_graph) == []
    assert cw.parse_graph(mod_graph)[0]["modify"] == ["[Data: user's store]", "[Data: x]"]
    assert cw.type_match("int | str | None", "Optional[int | str]") == "exact"


def test_lint_main_json_pure_ascii_graph_exits_zero_with_schema(tmp_path, monkeypatch):
    """R-CW340-011: lint.main --json on a pure-ASCII graph exits 0 with exact 5-key schema and decl sub-keys."""
    graph_file = tmp_path / "ascii.md"
    json_file = tmp_path / "parse.json"
    graph_file.write_text(PURE_ASCII_GRAPH, encoding="utf-8")
    buf = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(buf, encoding="utf-8"))
    rc = lint.main([str(graph_file), "--json", str(json_file)])
    assert rc == 0
    data = json.loads(json_file.read_text(encoding="utf-8"))
    assert set(data.keys()) == {"nodes", "entities", "edges", "findings", "unread"}
    assert data["unread"] == []
    assert len(data["nodes"]) == 1
    for decl in data["nodes"][0]["in"]:
        assert set(decl.keys()) == {"kind", "type", "name", "default"}
    assert data["nodes"][0]["in"][1]["default"] == '"logs/alarms.txt"'
    assert data["nodes"][0]["out"]["type"] == "tuple[int, Optional[str]]"
    assert data["nodes"][0]["out"]["names"] == ["count", "note"]
    assert data["entities"][0]["sequence"][0]["steps"] == [
        {"node": "write_alarms", "wins": False, "early": True},
        {"node": "LogStore.load", "wins": True, "early": False},
    ]
    assert data["entities"][1]["offers"][0]["node"] == "write_alarms"
    assert len(data["edges"]) == 1
    assert data["edges"][0]["when"] == "mode -> active"


# ---------- R-CW340-012 ----------

def test_render_report_mentions_bracketed_tuple_alongside_legacy():
    """R-CW340-012: render_report documents bracketed tuple[...] alongside legacy tuple(A a, B b) (T-85)."""
    report = cw.render_report([], [], [], [], {}, 0, [])
    norm_lines = [line for line in report.splitlines() if line.startswith("Type normalisation:")]
    assert len(norm_lines) == 1
    norm_line = norm_lines[0]
    assert "tuple(A a, B b)" in norm_line
    assert "tuple[A, B]" in norm_line
    base_only_phrase = "graph `tuple(A a, B b)` -> `tuple[A, B]`"
    assert norm_line.lower().count("tuple[") >= 2 or base_only_phrase not in norm_line


def test_notation_grammar_doc_aligned_and_examples_parse_cleanly():
    """R-CW340-012: docs/Notation-Grammar.md documents cw1 notation and all code-wire examples parse cleanly."""
    doc = (ROOT / "docs" / "Notation-Grammar.md").read_text(encoding="utf-8")
    sec3 = cw.section(doc, "3. Nodes")
    sec4 = cw.section(doc, "4. Entities")
    sec5 = cw.section(doc, "5. Edges")
    sec8 = cw.section(doc, "8. Lines that the parser does not read")

    assert "->" in sec5 and "-->" in sec5, "§5 Edges must document plain-ASCII arrows -> and -->"
    assert "──▶" in sec5, "§5 Edges must preserve legacy Unicode edge arrow"
    assert "early-read" in sec4, "§4 Entities must document early-read label"
    assert "->" in sec4, "§4 Entities must document ASCII arrow for sequence/offers"
    assert "tuple[" in sec3, "§3 Nodes must document bracketed tuple[...] output syntax"
    assert (
        re.search(r"[A-Za-z_]\w*=(?!=)\S", sec3)
        or "no-space" in sec3.lower()
        or "without spaces" in sec3.lower()
    ), "§3 Nodes must document no-space defaults"
    sec3_1 = sec3.split("### 3.1", 1)[1] if "### 3.1" in sec3 else sec3
    assert any(tok in sec3_1.lower() for tok in ("-> expect none", "--> expect none", "->`")), (
        "§3.1 must document ASCII arrow support specifically for expect none"
    )
    assert "sequence" in sec8.lower(), "§8 must document malformed sequence unread rule"
    assert any(tok in sec8.lower() for tok in ("bracket", "unbalanced", "unclosed")), (
        "§8 must document unbalanced bracket unread rule"
    )

    examples = re.findall(r"^```code-wire\n(.*?)^```", doc, re.S | re.M)
    assert len(examples) >= 1
    has_ascii_example = False
    for idx, md in enumerate(examples, start=1):
        nodes, edges, entities, conflicts = cw.load_graphs([md])
        assert not conflicts, f"example-{idx} had graph conflicts: {conflicts!r}"
        assert cw.unread(md) == [], f"example-{idx} had unread lines: {cw.unread(md)!r}"
        assert len(nodes) >= 1
        if "->" in md and "early-read" in md and "tuple[" in md and re.search(r'\w+="', md):
            has_ascii_example = True
    assert has_ascii_example, "Notation-Grammar.md must include an executable plain-ASCII code-wire example"
