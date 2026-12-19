#!/usr/bin/env python3
"""E1 summary - reads e1-out/<sub>/e1-<slug>.json and prints/writes the
cross-novel tables. Pure reporting: every count (including pooled totals) is
computed here from the stored parent maps, never hand-added."""
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARMS = ("EDMONDS", "ARGMAX", "ROOT")
PAPER_V071_MAX_CH = {"xiyouji": 63, "honglou": 76, "shuihu": 47, "sanguo": 64,
                     "fengshen": 31}
ORDER = ["xiyouji", "honglou", "shuihu", "sanguo", "fengshen"]
STAGES = ["tier", "votes", "prior", "edmonds", "suffix"]


def count_cycles(parents: dict) -> int:
    p = {k: v for k, v in parents.items() if v}
    done: set = set()
    cycles = 0
    for start in p:
        if start in done:
            continue
        pos: dict = {}
        node = start
        while node in p and node not in done and node not in pos:
            pos[node] = len(pos)
            node = p[node]
        if node in pos and node not in done:
            cycles += 1
        done.update(pos)
    return cycles


def max_ch(parents: dict) -> int:
    c = Counter(v for v in parents.values() if v)
    return max(c.values()) if c else 0


def pct(a: int, b: int) -> str:
    return f"{100.0 * a / b:.1f}%" if b else "-"


def main() -> int:
    sub = sys.argv[1] if len(sys.argv) > 1 else "frozen-0802"
    d = HERE / "e1-out" / sub
    rows = []
    for slug in ORDER:
        f = d / f"e1-{slug}.json"
        if not f.exists():
            continue
        r = json.load(open(f, encoding="utf-8"))
        pe = r["pure_extraction"]
        ev = pe["EDMONDS"]["events"]
        row = {
            "slug": slug, "title": r["title"],
            "voting": r["voting_baseline"]["metrics"],
            "anchor_mismatch": r["setup_gate_vs_2026_07_22"]["mismatching_fields"],
            "prior_step": ("SKIPPED" if any("跳过" in m for s, m in ev if s == "prior")
                            else "applied"),
            "arms": {},
        }
        for m in ARMS:
            a = pe[m]
            fp = a["final_parents"]
            pt = a["per_tag_parents"]
            row["arms"][m] = {
                "max_ch": a["metrics_final"]["max_children"],
                "max_ch_node": a["metrics_final"]["max_children_node"],
                "depth": a["metrics_final"]["avg_depth"],
                "n_final": len(fp),
                "cycles_execute_return": count_cycles(a["locals"].get("parents", {})),
                "cycles_snapshot_edmonds": count_cycles(pt.get("edmonds", {})),
                "cycles_final": count_cycles(fp),
                "solver_root_is_uber_root": a["solver"]["solver_root_is_uber_root"],
                "root_has_incoming_edge": a["solver"]["root_has_incoming_edge"],
                "solver_out_cycles": a["solver"]["solver_out_cycles"],
                "solver_out_components": a["solver"]["solver_out_components"],
            }
        L = pe["EDMONDS"]["locals"]
        row["base"] = len(L.get("base_parents", {}))
        row["orphans"] = len(L.get("orphans", []))
        c = r["compare"]
        row["common_T"] = c["T"]["EDMONDS_vs_ARGMAX"]["common"]
        row["d_T_EA"] = c["T"]["EDMONDS_vs_ARGMAX"]["diff"]
        row["d_T_ER"] = c["T"]["EDMONDS_vs_ROOT"]["diff"]
        row["d_skill_EA"] = c["edmonds_skill"]["EDMONDS_vs_ARGMAX"]["diff"]
        row["d_final_EA"] = c["final"]["EDMONDS_vs_ARGMAX"]["diff"]
        row["d_final_ER"] = c["final"]["EDMONDS_vs_ROOT"]["diff"]
        row["d_final_AR"] = c["final"]["ARGMAX_vs_ROOT"]["diff"]
        row["common_final"] = c["final"]["EDMONDS_vs_ARGMAX"]["common"]
        row["validity"] = r["validity"]
        row["determinism"] = r["determinism"]["bit_identical_final_parents"]
        if r.get("steady_state"):
            sc = r["steady_state"]["compare"]
            sa = r["steady_state"]["arms"]["EDMONDS"]
            row["steady"] = {
                "EDMONDS_max_ch": sa["metrics_final"]["max_children"],
                "diff_T": sc["T"]["diff"], "common_T": sc["T"]["common"],
                "diff_final": sc["final"]["diff"], "common_final": sc["final"]["common"],
            }
        # stored state (after the apply layer), from the saved original
        so = d / f"ws-original-{slug}.json"
        if so.exists():
            row["stored_cycles"] = count_cycles(
                json.load(open(so, encoding="utf-8")).get("location_parents", {}))
        rows.append(row)

    T = Counter()
    for r in rows:
        T["common_T"] += r["common_T"]
        T["d_T_EA"] += r["d_T_EA"]
        T["d_T_ER"] += r["d_T_ER"]
        T["d_skill_EA"] += r["d_skill_EA"]
        T["d_final_EA"] += r["d_final_EA"]
        T["d_final_ER"] += r["d_final_ER"]
        T["d_final_AR"] += r["d_final_AR"]
        T["common_final"] += r["common_final"]
        T["base"] += r["base"]
        T["orphans"] += r["orphans"]
        for k in ("no_outgoing_edge", "has_outgoing_edge"):
            for f in ("n", "edmonds_below_max", "differ_only_by_tie_break"):
                T[f"{k}.{f}"] += r["validity"][k][f]
        if r.get("steady"):
            T["steady.common_final"] += r["steady"]["common_final"]
            T["steady.diff_final"] += r["steady"]["diff_final"]

    out = []
    P = out.append
    P(f"# E1 · Solver-swap control · `{sub}`")
    P("")
    P("The deployed pipeline is run three times from an identical start state. The only thing")
    P("swapped is the arborescence solver: **EDMONDS** (Chu-Liu/Edmonds) / **ARGMAX** (each node")
    P("takes its best incoming edge; no global solving) / **ROOT** (every unattached node goes under")
    P("the uber-root). All totals below are computed by this script from the stored parent maps.")
    P("")
    P("## Setup gate - voting baseline vs the 2026-07-22 record")
    P("")
    P("| novel | nodes | parents | max children | roots | fields differing from 2026-07-22 | prior step |")
    P("|---|---|---|---|---|---|---|")
    for r in rows:
        v = r["voting"]
        P(f"| {r['title']} | {v['nodes']} | {v['parents']} | {v['max_children']} | {v['roots']} "
          f"| {', '.join(r['anchor_mismatch']) or 'none'} | {r['prior_step']} |")
    P("")
    P("## Final output from the pure-extraction start state (main experiment)")
    P("")
    P("| novel | arm | max children (node) | depth | cycles: execute return / stored snapshot / final | solver root = root chosen by code |")
    P("|---|---|---|---|---|---|")
    for r in rows:
        for m in ARMS:
            a = r["arms"][m]
            P(f"| {r['title']} | {m} | {a['max_ch']} ({a['max_ch_node']}) | {a['depth']} "
              f"| {a['cycles_execute_return']} / {a['cycles_snapshot_edmonds']} / {a['cycles_final']} "
              f"| {'yes' if a['solver_root_is_uber_root'] else 'NO'} |")
    if all("stored_cycles" in r for r in rows):
        P("")
        P("Cycles in the state as stored after the apply layer: "
          + ", ".join(f"{r['title']} {r['stored_cycles']}" for r in rows))
    P("")
    P("## How many parents differ between arms")
    P("")
    P("| novel | base | orphans | solver output E-A | after Edmonds step E-A | final E-A | final E-R | final A-R |")
    P("|---|---|---|---|---|---|---|---|")
    for r in rows:
        P(f"| {r['title']} | {r['base']} | {r['orphans']} "
          f"| {r['d_T_EA']} ({pct(r['d_T_EA'], r['common_T'])} of {r['common_T']}) "
          f"| {r['d_skill_EA']} "
          f"| {r['d_final_EA']} ({pct(r['d_final_EA'], r['common_final'])}) "
          f"| {r['d_final_ER']} ({pct(r['d_final_ER'], r['common_final'])}) "
          f"| {r['d_final_AR']} |")
    P(f"| **all five** | {T['base']} | {T['orphans']} "
      f"| **{T['d_T_EA']}** ({pct(T['d_T_EA'], T['common_T'])} of {T['common_T']}) "
      f"| {T['d_skill_EA']} "
      f"| **{T['d_final_EA']}** ({pct(T['d_final_EA'], T['common_final'])} of {T['common_final']}) "
      f"| **{T['d_final_ER']}** ({pct(T['d_final_ER'], T['common_final'])}) "
      f"| {T['d_final_AR']} |")
    P("")
    P("E = EDMONDS, A = ARGMAX, R = ROOT. 'solver output' = what the solver returned;")
    P("'final' = after the whole pipeline, before the apply layer.")
    P("")
    P("## Built-in validity check and determinism")
    P("")
    P("Prediction: a node with no outgoing edge cannot close a cycle, so Edmonds must give it its")
    P("highest-weighted incoming edge - i.e. EDMONDS == ARGMAX for every such node.")
    P("")
    P("| novel | no-out-edge nodes: E below max (tie-only) | has-out-edge nodes: n / E below max | PASS | graph identical | rerun identical |")
    P("|---|---|---|---|---|---|")
    for r in rows:
        v = r["validity"]
        P(f"| {r['title']} | {v['no_outgoing_edge']['edmonds_below_max']} of {v['no_outgoing_edge']['n']} "
          f"({v['no_outgoing_edge']['differ_only_by_tie_break']}) "
          f"| {v['has_outgoing_edge']['n']} / {v['has_outgoing_edge']['edmonds_below_max']} "
          f"| {'yes' if v['PASS'] else 'NO'} | {'yes' if v['arms_share_identical_graph'] else 'NO'} "
          f"| {'yes' if r['determinism'] else 'NO'} |")
    P(f"| **all five** | **{T['no_outgoing_edge.edmonds_below_max']} of {T['no_outgoing_edge.n']}** "
      f"({T['no_outgoing_edge.differ_only_by_tie_break']}) "
      f"| {T['has_outgoing_edge.n']} / {T['has_outgoing_edge.edmonds_below_max']} |  |  |  |")
    P("")
    if all(r.get("steady") for r in rows):
        P("## Supplementary: the same two arms from the stored (steady) start state")
        P("")
        P("| novel | EDMONDS max children | paper v0.71 | pure-extraction max children | parents differing E-A (final) |")
        P("|---|---|---|---|---|")
        for r in rows:
            s = r["steady"]
            P(f"| {r['title']} | {s['EDMONDS_max_ch']} | {PAPER_V071_MAX_CH[r['slug']]} "
              f"| {r['arms']['EDMONDS']['max_ch']} | {s['diff_final']} of {s['common_final']} |")
        P(f"| **all five** | | | | **{T['steady.diff_final']} of {T['steady.common_final']}** |")
        P("")
    text = "\n".join(out)
    print(text)
    (d / "SUMMARY.md").write_text(text, encoding="utf-8")
    (d / "summary-table.json").write_text(
        json.dumps({"per_novel": rows, "totals": dict(T)}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
