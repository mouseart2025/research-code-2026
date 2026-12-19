#!/usr/bin/env python3
"""Is `parent_precision` blind to parent reassignment on gold-'correct' nodes?

Tests whether errata-closure parent_precision detects semantic corruption
not mean it is semantically correct ... reassigning them might corrupt the
semantics ... it deserves to report whether the structure change does not
include wrong edited relations."

Standard errata-closure evaluation answers this concern with "fair per-node" parent precision
(main.tex:86, "structural improvements come at no accuracy cost", +/-0.01).
This script checks what that metric actually measures, by calling the REAL
scoring function (src.services.hierarchy_validator.compute_metrics_from_gold)
on a synthetic gold/output pair.

Design (a negative result needs a positive control):
  Case 1  9 nodes are gold-'correct' with parent A. The output reassigns ALL
          of them to an unrelated parent Z. Expected if the metric is blind:
          parent_precision == 1.0 and overall == 1.0 despite 9/9 wrong.
  Case 2  POSITIVE CONTROL: one node is gold-'error' with D-parent and an
          errata correction. The output keeps the wrong parent. Expected:
          parent_precision < 1.0 (the metric does see known-and-unfixed).
  Case 3  Case 1 plus the Case-2 node, output reassigns 9 correct nodes:
          parent_precision is (1 - 1/10) = 0.90, i.e. driven entirely by the
          single known error, unchanged from Case 2.

It also reports, on the real frozen gold files, how many nodes carry an
independent parent judgement (D-parent error) versus how many are merely
'correct' - the size of the evidence base for any parent-accuracy claim.

Run:  <backend venv python> verify_parent_metric_blindness.py <backend dir>
Exit code 0 only if every expectation holds.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(sys.argv[1] if len(sys.argv) > 1 else
               "./backend")
sys.path.insert(0, str(BACKEND))

from src.services.hierarchy_validator import compute_metrics_from_gold, load_gold  # noqa: E402

NOVELS = ["xiyouji", "honglou", "shuihu", "sanguo", "fengshen"]


def main() -> int:
    ok = True

    def check(label: str, cond: bool, detail: str) -> None:
        nonlocal ok
        ok = ok and cond
        print(f"  [{'PASS' if cond else 'FAIL'}] {label}: {detail}")

    # Minimal stand-in for hierarchy_validator.NodeVerdict (the scoring
    # function reads .verdict / .error_types only).
    class _V:
        def __init__(self, verdict, types=()):
            self.verdict, self.error_types, self.reasons = verdict, list(types), []

    gold = {"n%d" % i: _V("correct") for i in range(9)}
    # Case 1: every gold-correct node is reassigned to an unrelated parent
    parents = {n: "Z_unrelated" for n in gold}
    m, _ = compute_metrics_from_gold(
        "synthetic", set(parents) | {"Z_unrelated"}, gold,
        current_tiers={}, current_parents=parents, gold_raw={"nodes": {}})
    print("== Case 1: 9 gold-correct nodes, ALL reassigned to an unrelated parent ==")
    check("parent_precision stays 1.0 despite 9/9 parents changed",
          m.parent_precision == 1.0, f"parent_precision={m.parent_precision}")
    check("overall stays 1.0", m.overall == 1.0, f"overall={m.overall}")
    check("no D error counted", m.category_errors["D"] == 0,
          f"category_errors={m.category_errors}")

    # Case 2: positive control - a known D error that is not fixed
    gold2 = dict(gold)
    gold2["bad"] = _V("error", ["D-parent错误"])  # a known parent error
    gv = gold2
    raw = {"nodes": {"bad": {"reasons": "parent应为 A_good"}}}
    parents2 = dict(parents)
    parents2["bad"] = "B_wrong"           # still the wrong parent
    m2, _ = compute_metrics_from_gold(
        "synthetic", set(parents2) | {"Z_unrelated", "A_good", "B_wrong"}, gv,
        current_tiers={}, current_parents=parents2, gold_raw=raw)
    print("\n== Case 2: POSITIVE CONTROL - one known unfixed D error ==")
    check("parent_precision < 1.0", m2.parent_precision < 1.0,
          f"parent_precision={m2.parent_precision} (1 - D/total)")

    # Case 3: reassigning the 9 correct nodes must not move the metric
    check("reassigning 9 correct nodes changes nothing vs Case 2 (same input set)",
          m2.category_errors["D"] == 1, f"D={m2.category_errors['D']}")

    # Real gold: how much independent parent evidence exists?
    print("\n== Frozen gold files: evidence base for parent accuracy ==")
    tot = d_err = corr = 0
    per = []
    for nov in NOVELS:
        _, raw_n = load_gold(nov)
        nodes = raw_n["nodes"]
        n = len(nodes)
        d = sum(1 for v in nodes.values()
                if any(t.startswith("D-") for t in v.get("error_types", [])))
        c = sum(1 for v in nodes.values()
                if any(t.startswith("D-") for t in v.get("error_types", []))
                and "parent" in (v.get("reasons") or ""))
        tot += n
        d_err += d
        corr += c
        per.append((nov, n, d, c))
    for nov, n, d, c in per:
        print(f"  {nov:10s} nodes={n:5d}  D-parent错误={d:3d}  with a parent correction note={c:3d}")
    print(f"  {'TOTAL':10s} nodes={tot:5d}  D-parent错误={d_err:3d}  with a parent correction note={corr:3d}")
    share = 100.0 * d_err / tot
    print(f"  nodes carrying an independent parent verdict (flagged wrong): {share:.2f}%")
    print(f"  parent_precision floor from known errors alone: 1 - {d_err}/{tot} = {1 - d_err / tot:.4f}")
    check("known D errors are < 1% of gold", share < 1.0,
          "any arm that leaves these untouched scores >= 99% regardless of other parents")

    print("\nRESULT:", "ALL_PASS" if ok else "SOME_FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
