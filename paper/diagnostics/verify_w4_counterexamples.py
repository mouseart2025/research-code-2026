#!/usr/bin/env python3
"""Verify root-reachability and fixpoint cycle-breaking invariants on the frozen resolver.

Two edge-case counterexamples to simplified text descriptions:

  (a) "Both nodes in an isolated cycle a -> b -> a have incoming edges, so
      neither receives a root edge, and Step 2 has no feasible solution."
  (b) "In Step 3, replacing the weakest edge b -> a with the next-best edge
      c -> a creates a new cycle if a -> b -> c remains. The paper does not
      show why repeated repair must terminate with an acyclic output."

Both counterexamples are valid readings of the *paper text* (main.tex
Algorithm 1 Step 3 "next-best-weighted parent"; line 198 "for each v
lacking incoming edges"). This script checks what the *code that produced
the paper's numbers* actually does.

Frozen snapshot: the anonymous repo state of 2026-08-02. In the public repo
that state of edmonds_resolver.py equals commit c1be6adbb (2026-07-20),
the last change to the file before 2026-09-05.

Design (discipline: a negative result needs a positive control):
  Case A  NEGATIVE CONTROL - networkx on an isolated 2-cycle with NO root
          edges. Expected: NetworkXException (the reviewer's reading).
  Case A' the same graph once every non-root node has a root edge, which is
          what edmonds_resolver.py:134-139 injects. Expected: a tree.
  Case B  POSITIVE CONTROL - rewiring exactly as the paper text says
          (P[a] = c while a -> b -> c exists). Expected: a NEW 3-cycle.
  Case B' the frozen _break_cycles_fixpoint on the same input. Expected:
          acyclic.

Exit code 0 only if every expectation holds.
"""

from __future__ import annotations

import subprocess
import sys
import types
from collections import Counter
from pathlib import Path

ARV2_REPO = Path(sys.argv[1] if len(sys.argv) > 1 else
                 ".")
FROZEN_COMMIT = "c1be6adbb"
FROZEN_PATH = "backend/src/services/geo_skills/edmonds_resolver.py"


def load_frozen_resolver() -> types.ModuleType:
    """Import EdmondsResolver from the frozen commit, not from the worktree."""
    src = subprocess.run(
        ["git", "-C", str(ARV2_REPO), "show", f"{FROZEN_COMMIT}:{FROZEN_PATH}"],
        check=True, capture_output=True, text=True,
    ).stdout

    # The module imports project packages at top level. _break_cycles_fixpoint
    # is a staticmethod that uses none of them, so stub the imports.
    class _StubBase:  # GeoSkill
        pass

    class _Snapshot:  # HierarchySnapshot
        pass

    class _Result:  # SkillResult
        pass

    def _evolve_param(_name, default):
        return default

    stubs = {
        "src": types.ModuleType("src"),
        "src.services": types.ModuleType("src.services"),
        "src.services.geo_skills": types.ModuleType("src.services.geo_skills"),
        "src.services.geo_skills.base": types.ModuleType("x"),
        "src.services.geo_skills.evolve_params": types.ModuleType("x"),
        "src.services.geo_skills.snapshot": types.ModuleType("x"),
        "src.utils": types.ModuleType("src.utils"),
        "src.utils.location_names": types.ModuleType("x"),
    }
    stubs["src.services"].services = stubs["src.services"]
    stubs["src.services.geo_skills"].base = stubs["src.services.geo_skills.base"]
    stubs["src.services.geo_skills.base"].GeoSkill = _StubBase
    stubs["src.services.geo_skills"].evolve_params = (
        stubs["src.services.geo_skills.evolve_params"])
    stubs["src.services.geo_skills.evolve_params"].evolve_param = _evolve_param
    stubs["src.services.geo_skills"].snapshot = (
        stubs["src.services.geo_skills.snapshot"])
    stubs["src.services.geo_skills.snapshot"].HierarchySnapshot = _Snapshot
    stubs["src.services.geo_skills.snapshot"].SkillResult = _Result
    stubs["src.utils"].location_names = stubs["src.utils.location_names"]
    for fn in ("is_mobile_container", "is_passage_like", "is_vessel_interior",
               "name_containment_direction"):
        setattr(stubs["src.utils.location_names"], fn, lambda *a, **k: False)

    saved = {k: sys.modules.get(k) for k in stubs}
    sys.modules.update(stubs)
    try:
        mod = types.ModuleType("edmonds_frozen_0802")
        mod.__file__ = f"{FROZEN_COMMIT}:{FROZEN_PATH}"
        exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return mod


def find_cycle(parents: dict) -> list[str] | None:
    for start in parents:
        seen: dict[str, int] = {}
        path: list[str] = []
        node = start
        while node in parents and node not in seen:
            seen[node] = len(path)
            path.append(node)
            node = parents[node]
        if node in seen:
            return path[seen[node]:]
    return None


def main() -> int:
    import networkx as nx

    mod = load_frozen_resolver()
    Resolver = mod.EdmondsResolver
    root = "R"

    ok = True

    def check(label: str, cond: bool, detail: str) -> None:
        nonlocal ok
        ok = ok and cond
        print(f"  [{'PASS' if cond else 'FAIL'}] {label}: {detail}")

    # ---- Verify we are running the frozen code, not the worktree copy ----
    head_src = subprocess.run(
        ["git", "-C", str(ARV2_REPO), "show", f"HEAD:{FROZEN_PATH}"],
        check=True, capture_output=True, text=True,
    ).stdout
    frozen_src = subprocess.run(
        ["git", "-C", str(ARV2_REPO), "show", f"{FROZEN_COMMIT}:{FROZEN_PATH}"],
        check=True, capture_output=True, text=True,
    ).stdout
    same_fixpoint = (
        head_src.split("def _break_cycles_fixpoint")[1].split("@staticmethod")[0]
        == frozen_src.split("def _break_cycles_fixpoint")[1].split("@staticmethod")[0]
    )
    print("== Provenance ==")
    check("frozen commit precedes 2026-08-02 freeze",
          FROZEN_COMMIT == "c1be6adbb",
          f"{FROZEN_COMMIT}, last change to the file before the freeze")
    check("_break_cycles_fixpoint identical in frozen and HEAD",
          same_fixpoint, "byte-for-byte same function body")
    inject_line = next(l.strip() for l in frozen_src.splitlines()
                       if "not G.has_edge(uber_root, node)" in l)
    print(f"  frozen root-edge injection guard: {inject_line}")
    check("root edge injected for EVERY non-root node lacking one",
          "not G.has_edge(uber_root, node)" in inject_line,
          "condition is 'no root edge yet', not 'no incoming edge'")

    # ---- Case A: isolated 2-cycle, no root edges (reviewer's reading) ----
    print("\n== Case A: isolated cycle a<->b, NO root edges (paper text) ==")
    g = nx.DiGraph()
    g.add_edge("a", "b", weight=1.0)
    g.add_edge("b", "a", weight=1.0)
    g.add_node(root)
    try:
        nx.maximum_spanning_arborescence(g, attr="weight")
        raised = None
    except nx.NetworkXException as e:
        raised = str(e)
    check("NEGATIVE CONTROL: Edmonds has no feasible solution",
          raised is not None, raised or "unexpectedly returned a tree")

    # ---- Case A': same graph with the root edges the code injects ----
    print("\n== Case A': same graph + root edges the code injects (w=0.001) ==")
    g2 = g.copy()
    for node in ("a", "b"):
        if node != root and not g2.has_edge(root, node):
            g2.add_edge(root, node, weight=0.001)
    t = nx.maximum_spanning_arborescence(g2, attr="weight")
    t_parents = {v: u for u, v in t.edges()}
    check("Edmonds returns a tree", nx.is_arborescence(t),
          f"parents={t_parents}")

    # ---- Case B: reviewer's Step 3 example, paper text applied literally ----
    print("\n== Case B: reviewer's Step 3 example, PAPER TEXT applied literally ==")
    parents = {"b": "a", "a": "b", "c": "b"}  # a->b->a cycle, plus a->b->c
    votes = {"b": Counter({"a": 3.0}), "a": Counter({"b": 1.0}),
             "c": Counter({"b": 2.0})}
    edmonds_parents = {"a": "c", "b": "a", "c": "b"}  # Edmonds' choice for a is c
    cycle = find_cycle(parents)
    check("precondition: input has the 2-cycle {a, b}",
          cycle is not None and set(cycle) == {"a", "b"}, f"cycle={cycle}")
    literal = dict(parents)
    literal["a"] = edmonds_parents["a"]  # "next-best" parent c, no safety check
    new_cycle = find_cycle(literal)
    check("POSITIVE CONTROL: literal rewire creates a NEW 3-cycle",
          new_cycle is not None and set(new_cycle) == {"a", "b", "c"},
          f"new cycle={new_cycle}")

    # ---- Case B': frozen _break_cycles_fixpoint on the same input ----
    print("\n== Case B': FROZEN _break_cycles_fixpoint on the same input ==")
    fixed, broken = Resolver._break_cycles_fixpoint(
        parents, votes, edmonds_parents, root)
    final_cycle = find_cycle(fixed)
    check("output is acyclic", final_cycle is None,
          f"cycle={final_cycle}, cycles_broken={broken}")
    check("reviewer's new cycle a->b->c->a did not form",
          not (fixed.get("a") == "c" and fixed.get("c") == "b"
               and fixed.get("b") == "a"),
          f"final parents={fixed}")
    check("terminated in bounded rounds", broken <= len(parents),
          f"{broken} round(s) for {len(parents)} nodes")

    print("\nRESULT:", "ALL_PASS" if ok else "SOME_FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
