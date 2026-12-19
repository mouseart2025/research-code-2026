#!/usr/bin/env python3
"""A1 - what does the pipeline change relative to greedy voting, and are those
changes right?  (Quantifies semantic fixed vs. broken parents on expert-confirmed gold.)

  Diagnostic question: "valid structure sometimes does not mean it is semantically correct ...
  If an original relation was correct, then reassigning them might corrupt the
  semantics ... it deserves to report whether the structure change does not
  include wrong edited relations."

Standard
  The gold files (backend/data/hierarchy_validation/<slug>_errata_gold.json,
  annotated 2026-04-05/06, byte-identical in the current and the frozen tree)
  record, for every node, the parent the system output at annotation time and a
  per-dimension verdict. The expected parent of a node is the corrected parent
  named in its errata text if there is one, else the recorded parent.

  Two scopes:
    strict - nodes with verdict "correct": the annotator confirmed the node,
             parent included.  Primary.
    all    - every node with an expected parent.  Reference only.

  Five pipeline outputs, all produced by e1_solver_swap.py:
    pure.EDMONDS / pure.ARGMAX / pure.ROOT  - from the pure-extraction start state
    steady.EDMONDS / steady.ARGMAX           - from the stored start state
    (the stored-state run is the one whose structure reproduces the paper's
    numbers; comparing the two start states tells whether a low agreement rate
    reflects the pipeline or the start state)

Sets (E = expected parent, V = greedy-voting parent, F = pipeline parent)
  R  reassigned   - voting gave a parent and the pipeline gave one for the same node
                    -> unchanged (was right / was wrong), changed for the better
                       (voting wrong, pipeline right), changed for the worse
                       (voting right, pipeline wrong), wrong to a different wrong
  N  newly assigned - voting gave none, the pipeline did -> right / wrong
  G  gone           - voting gave one, the pipeline has no entry for the node

Caveat that must travel with every number: the gold parents are the annotator's
confirmation of the output of an EARLIER version (v0.69.0) of the pipeline. They
are an independent human judgement, but of a different run.

Controls (the counting logic must pass them before its numbers are read)
  identity   F := V on R        -> nothing changed: 0 better, 0 worse
  oracle     F := E on R        -> better = number of voting errors, 0 worse
  saboteur   F := E + "#" on R  -> worse = number of voting hits,
                                   wrong_to_other_wrong = number of voting errors

Usage:  <backend venv python> a1_reassignment.py <e1-out subdir>
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = Path(os.environ.get(
    "ARV2_BACKEND", "./backend"))
sys.path.insert(0, str(BACKEND))
from src.services.hierarchy_validator import parse_errata_correction  # noqa: E402

GOLD_DIR = BACKEND / "data" / "hierarchy_validation"
ORDER = ["xiyouji", "honglou", "shuihu", "sanguo", "fengshen"]
PURE = ("pure.EDMONDS", "pure.ARGMAX", "pure.ROOT")
STEADY = ("steady.EDMONDS", "steady.ARGMAX")
KEYS = ("unchanged_right", "unchanged_wrong", "better", "worse", "wrong_to_other_wrong",
        "R", "N_right", "N_wrong", "G", "V_right", "V_scored", "F_right", "F_scored", "U")


def expected_parents(slug: str) -> tuple[dict, dict]:
    """(expected parent, verdict) for every gold node that has an expected parent.
    Same rule as the 2026-07-22 accuracy script: a parent known to be wrong with
    no replacement recorded leaves no expected parent."""
    raw = json.load(open(GOLD_DIR / f"{slug}_errata_gold.json", encoding="utf-8"))
    exp: dict = {}
    verdict: dict = {}
    for name, node in raw["nodes"].items():
        e = parse_errata_correction(node.get("reasons", "") or "").get("parent_to")
        has_d = any(t.startswith("D-") for t in node.get("error_types", []))
        if e is None:
            if has_d and node.get("verdict") == "错误":
                continue
            e = node.get("parent") or None
        if e:
            exp[name] = e
            verdict[name] = node["verdict"]
    return exp, verdict


def tally(V: dict, F: dict, E: dict) -> dict:
    c = dict.fromkeys(KEYS, 0)
    c["U"] = len(E)
    for n, e in E.items():
        v, f = V.get(n), F.get(n)
        if v is not None:
            c["V_scored"] += 1
            c["V_right"] += v == e
        if f is not None:
            c["F_scored"] += 1
            c["F_right"] += f == e
        if v is not None and f is not None:
            c["R"] += 1
            if v == f:
                c["unchanged_right" if v == e else "unchanged_wrong"] += 1
            elif f == e:
                c["better"] += 1
            elif v == e:
                c["worse"] += 1
            else:
                c["wrong_to_other_wrong"] += 1
        elif f is not None:
            c["N_right" if f == e else "N_wrong"] += 1
        elif v is not None:
            c["G"] += 1
    return c


def controls(V: dict, F: dict, E: dict) -> dict:
    """Three checks on the counting logic on this novel's data."""
    R = [n for n in E if n in V and n in F]
    ident = tally(V, {n: V[n] if n in V else F.get(n) for n in set(V) | set(F)}, E)
    oracle = tally(V, {**F, **{n: E[n] for n in R}}, E)
    sab = tally(V, {**F, **{n: (E[n] + "#") for n in R}}, E)
    n_v_wrong = sum(1 for n in R if V[n] != E[n])
    n_v_right = len(R) - n_v_wrong
    return {
        "identity": ident["better"] == 0 and ident["worse"] == 0
        and ident["wrong_to_other_wrong"] == 0,
        "oracle": oracle["worse"] == 0 and oracle["wrong_to_other_wrong"] == 0
        and oracle["better"] == n_v_wrong,
        "saboteur": sab["better"] == 0 and sab["worse"] == n_v_right
        and sab["wrong_to_other_wrong"] == n_v_wrong,
    }


def ratio(a: int, b: int) -> str:
    return f"{a} / {b} ({100.0 * a / b:.1f}%)" if b else "-"


def main() -> int:
    sub = sys.argv[1] if len(sys.argv) > 1 else "frozen-0802"
    src = HERE / "e1-out" / sub
    out_dir = HERE / "a1-out" / sub
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---- load and count (every total is accumulated here, never hand-added)
    tot = {sc: {o: dict.fromkeys(KEYS, 0) for o in (*PURE, *STEADY)}
           for sc in ("strict", "all")}
    gold_n = {sc: 0 for sc in ("strict", "all")}
    per_novel, novels, gold_info = [], [], {}
    for slug in ORDER:
        f = src / f"e1-{slug}.json"
        if not f.exists():
            continue
        r = json.load(open(f, encoding="utf-8"))
        E_all, verdict = expected_parents(slug)
        scopes = {"strict": {n: e for n, e in E_all.items() if verdict[n] == "正确"},
                  "all": E_all}
        outputs = {"pure." + m: r["pure_extraction"][m]["final_parents"] for m in
                   ("EDMONDS", "ARGMAX", "ROOT")}
        if r.get("steady_state"):
            for m in ("EDMONDS", "ARGMAX"):
                outputs["steady." + m] = r["steady_state"]["arms"][m]["final_parents"]
        gp = GOLD_DIR / f"{slug}_errata_gold.json"
        gold_info[slug] = {"sha256_16": hashlib.sha256(gp.read_bytes()).hexdigest()[:16],
                           "gold_nodes": len(verdict)}
        for sc in tot:
            gold_n[sc] += len(scopes[sc])
        V = r["voting_parents"]
        novels.append({"slug": slug, "title": r["title"], "scopes": scopes, "V": V})
        for sc, E in scopes.items():
            for o, F in outputs.items():
                c = tally(V, F, E)
                ctl = controls(V, F, E)
                if not all(ctl.values()):
                    msg = f"!! CONTROLS FAILED for {slug}/{sc}/{o}: {ctl}"
                    print(msg)
                    (out_dir / "FAILED.txt").write_text(msg, encoding="utf-8")
                    return 1
                for k in KEYS:
                    tot[sc][o][k] += c[k]
                per_novel.append({"novel": slug, "title": r["title"], "scope": sc,
                                  "output": o, **c})

    def main_row(scope: str, output: str, label: str) -> str:
        t = tot[scope][output]
        return (f"| {label} | {t['U']} | {t['R']} | {t['unchanged_right']} "
                f"| {t['unchanged_wrong']} | **{t['better']}** | **{t['worse']}** "
                f"| {t['wrong_to_other_wrong']} | {t['N_right'] + t['N_wrong']} "
                f"| {t['N_right']} | {t['N_wrong']} | {t['G']} |")

    HEAD = ("| 小说 | 金标可评 | R | 不变·原本对 | 不变·原本错 | 改对 | 改坏 "
            "| 错→另一个错 | N | 对 | 错 | 丢失 |\n"
            "|---|---|---|---|---|---|---|---|---|---|---|---|")
    L: list = []
    P = L.append
    P(f"# A1 · 重指派的改对 / 改坏计数 · `{sub}`")
    P("")
    P("R = 重指派（voting 与管线都给了父节点）；N = 新增指派（voting 没给、管线给了）；"
      "丢失 = voting 给了、管线里没有该节点。全部合计由脚本相加。")
    P("")
    P("## 主表 · 严格口径（只用金标里 `verdict = 正确` 的节点）· 从纯抽取起点出发的完整管线")
    P("")
    P(HEAD)
    for n in novels:
        row = next(x for x in per_novel
                  if x["novel"] == n["slug"] and x["scope"] == "strict"
                  and x["output"] == "pure.EDMONDS")
        P(f"| {n['title']} | {row['U']} | {row['R']} | {row['unchanged_right']} "
          f"| {row['unchanged_wrong']} | **{row['better']}** | **{row['worse']}** "
          f"| {row['wrong_to_other_wrong']} | {row['N_right'] + row['N_wrong']} "
          f"| {row['N_right']} | {row['N_wrong']} | {row['G']} |")
    P(main_row("strict", "pure.EDMONDS", "**五本合计**"))
    P("")
    P("## 一致率：管线父节点与人工确认父节点相同的比例（严格口径）")
    P("")
    P("| 输出 | 起点状态 | 一致率 | 其中 R：改对 / 改坏 | 其中 N：对 / 错 |")
    P("|---|---|---|---|---|")
    P(f"| greedy voting | — | {ratio(tot['strict']['pure.EDMONDS']['V_right'], tot['strict']['pure.EDMONDS']['V_scored'])} "
      f"| — | — |")
    for o in PURE:
        x = tot["strict"][o]
        P(f"| {o.split('.')[1]} | 纯抽取 | {ratio(x['F_right'], x['F_scored'])} "
          f"| {x['better']} / {x['worse']} | {x['N_right']} / {x['N_wrong']} |")
    for o in STEADY:
        x = tot["strict"][o]
        P(f"| {o.split('.')[1]} | 库当前状态 | {ratio(x['F_right'], x['F_scored'])} "
          f"| {x['better']} / {x['worse']} | {x['N_right']} / {x['N_wrong']} |")
    P("")
    P("## 参考口径（全部金标可评节点）· 一致率")
    P("")
    P("| 输出 | 起点状态 | 一致率 | R：改对 / 改坏 | N：对 / 错 |")
    P("|---|---|---|---|---|")
    for o in (*PURE, *STEADY):
        x = tot["all"][o]
        P(f"| {o.split('.')[1]} | {'纯抽取' if o.startswith('pure') else '库当前状态'} "
          f"| {ratio(x['F_right'], x['F_scored'])} | {x['better']} / {x['worse']} "
          f"| {x['N_right']} / {x['N_wrong']} |")
    P("")
    P("## 计数逻辑的对照（每本、每口径、每个输出都通过才出数）")
    P("")
    P("| 对照 | 构造 | 应观察到 |")
    P("|---|---|---|")
    P("| identity | 管线输出在 R 上 := voting | 改对 = 改坏 = 错→另一个错 = 0 |")
    P("| oracle | 管线输出在 R 上 := 金标 | 改对 = voting 错的节点数，改坏 = 0 |")
    P("| saboteur | 管线输出在 R 上 := 金标 + 后缀 | 改坏 = voting 对的节点数，改对 = 0 |")
    P("")
    P(f"通过：{len(per_novel)} 组（{len(novels)} 本 × 2 口径 × {len(PURE) + len(STEADY)} 个输出）。")
    P("")
    P("## 读这些数字时必须带着的限定")
    P("")
    P("金标的父节点是对**更早一版**管线输出（v0.69.0，4 月）的人工确认——独立的人类判断，但针对的是另一次运行。")
    P("一致率低有两种可能的原因，本文件不能单独区分：管线把父节点放错了；或者起点状态不同导致这是另一次运行。"
      "「库当前状态」那两行是专门用来区分它们的。")
    P("后缀归一会改变节点名，金标里已不存在的节点不计入。")
    text = "\n".join(L)
    print(text)
    (out_dir / "A1-SUMMARY.md").write_text(text, encoding="utf-8")
    (out_dir / "a1.json").write_text(
        json.dumps({"_source_e1": sub, "_gold": gold_info, "per_novel": per_novel,
                    "totals": tot, "gold_nodes": gold_n}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
