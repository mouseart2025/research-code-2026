#!/usr/bin/env python3
"""E1 - Solver-swap control for ARBOR hierarchy aggregation evaluation (frozen-0802).

Question (three reviewers, independently):
  Diagnostic design: "test on the same extraction output and the same postprocessing,
             compare voting, pure MWA, and hybrid algorithms"
             contributions of MWA optimization and each post-processing step"
  R-Dahy W2: "The experiments only partially isolate the effects of key
             methodological choices"

Design
  The deployed pipeline (build_default_orchestrator) is run three times from an
  identical start state. The ONLY difference between runs is the function that
  solves the arborescence, swapped by patching
  networkx.maximum_spanning_arborescence (its single call site in the repo is
  edmonds_resolver.py). Everything else - base assignment, name-containment and
  prior overrides, cycle repair, phantom lift, degree balancing, auditor, suffix
  normalisation, entity purification - is the production code path, untouched.

      ROOT      every node placed under the uber-root
      ARGMAX    each node takes its single highest-weighted incoming edge
                (no global solving; may contain cycles, which the deployed
                cycle repair must then fix)
      EDMONDS   the real Chu-Liu/Edmonds solver

Start state
  The pipeline's v0 parents are read from world_structures, which normally hold
  the PREVIOUS pipeline output. Starting from there would bake earlier Edmonds
  results into the base and bias the comparison towards "no difference". So for
  the main experiment the scratch copy's world_structures.location_parents is
  replaced by the greedy-voting output (VoteResolver, the paper's voting
  baseline: parents decided by LLM extraction votes only). This matches the
  paper's description of the algorithm ("preserves LLM-extracted parents as a
  base assignment and applies Chu-Liu/Edmonds surgically to fill structural
  gaps"). As a supplementary condition the same arms are also run from the
  stored world_structures state ("steady state"), which answers a different
  question: what does the solver still change once the system has converged.

Built-in validity check (a prediction that must hold if the setup is sound)
  For a node with NO outgoing edge in the candidate graph, choosing any parent
  cannot create a cycle, so the Edmonds solution must pick that node's
  highest-weighted incoming edge - i.e. EDMONDS == ARGMAX for every such node.
  Any violation means the harness is wrong, not the theory.

Safety
  - Runs on a scratch COPY of the database (AI_READER_DATA_DIR is set before
    any src import and asserted against config.DB_PATH).
  - LLM access is disabled: get_llm_client raises. The five benchmark novels use
    hardcoded knowledge priors and never need an LLM.
  - No production file is modified. Nothing under paper/evaluation is written.

Usage (with the backend venv; PYTHONHASHSEED is pinned for run-to-run
determinism of set iteration order):
  PYTHONHASHSEED=0 .venv/bin/python <this file> [--only slug ...] [--no-steady]

Environment
  ARV2_BACKEND    backend/ of the code tree under test
  E1_SCRATCH_DIR  directory holding the scratch data.db (never the live one)
  E1_OUT_SUBDIR   results go to e1-out/<this>/
  E1_CODE_LABEL   commit label when ARV2_BACKEND is an exported snapshot

Two code/data combinations are run and kept apart:
  frozen  - 2026-08-02 code (the anonymous-repository freeze) on the 2026-04-22
            extraction data. This is the system the paper describes; its
            voting baseline must reproduce the 2026-07-22 anchors.
  current - the current release on the current live-store snapshot. Reported
            only as a supplementary observation, because upstream changes made
            after the evaluation (tier backfill, a re-extraction of one novel,
            a vote builder that now assigns parents to most former orphans)
            mean it is no longer the evaluated system.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

# ── Isolation: must precede every src.* import ──────────────────────────────
BACKEND = Path(
    os.environ.get("ARV2_BACKEND", "./backend")
)
SCRATCH_DIR = Path(os.environ.get("E1_SCRATCH_DIR", "/tmp/arv2-e1"))
OUT_DIR = Path(__file__).resolve().parent / "e1-out"
SCRATCH_DB = SCRATCH_DIR / "data.db"
OUT_DIR = (Path(__file__).resolve().parent / "e1-out"
           / os.environ.get("E1_OUT_SUBDIR", "unlabelled"))
if not SCRATCH_DB.exists():
    sys.exit(f"FATAL: scratch DB not found at {SCRATCH_DB}")
os.environ["AI_READER_DATA_DIR"] = str(SCRATCH_DIR)
os.environ.pop("EVOLVE_PARAMS_JSON", None)  # edge weights = code defaults
sys.path.insert(0, str(BACKEND))

import inspect  # noqa: E402

import networkx as nx  # noqa: E402

import src.infra.llm_client as _llm_module  # noqa: E402
from src.infra.config import DB_PATH  # noqa: E402
from src.db.sqlite_db import get_connection  # noqa: E402
import src.services.geo_skills.orchestrator as _orch_module  # noqa: E402
from src.services.geo_skills.orchestrator import GeoOrchestrator  # noqa: E402
from src.services.geo_skills.edmonds_resolver import EdmondsResolver  # noqa: E402
from src.services.geo_skills.snapshot import HierarchyMetrics  # noqa: E402
from src.services.geo_skills.snapshot_store import SnapshotStore  # noqa: E402
from src.services.geo_skills.tier_classifier import TierClassifier  # noqa: E402
from src.services.geo_skills.vote_builder import VoteBuilder  # noqa: E402
from src.services.geo_skills.vote_resolver import VoteResolver  # noqa: E402

if Path(DB_PATH).resolve() != SCRATCH_DB.resolve():
    sys.exit(f"FATAL: refusing to run - DB_PATH={DB_PATH} is not the scratch copy")
_CODE_FILE = Path(_orch_module.__file__).resolve()
if not _CODE_FILE.is_relative_to(BACKEND.resolve()):
    sys.exit(f"FATAL: imported geo_skills from {_CODE_FILE}, not from {BACKEND}")


def _no_llm(*_args, **_kwargs):
    raise RuntimeError("E1: LLM access is disabled in this experiment")


_llm_module.get_llm_client = _no_llm

# Do not silence the geo pipeline: GeoSkill.run() reports a swallowed skill
# failure only as a WARNING, and that line is the evidence when a step is
# skipped. Other src modules stay quiet.
logging.basicConfig(level=logging.WARNING, stream=sys.stderr,
                    format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("src").setLevel(logging.ERROR)
logging.getLogger("src.services.geo_skills").setLevel(logging.WARNING)

NOVELS = [  # (slug, title, novel_id) - the five benchmark novels
    ("xiyouji", "西游记", "3b2ef56c-1a55-466a-a7d1-34272446a198"),
    ("honglou", "红楼梦", "c384901a-8b71-437a-af35-b5ec1c56c696"),
    ("shuihu", "水浒传", "4ac43c73-f67b-427c-8d6d-e766a1423977"),
    ("sanguo", "三国演义", "b1287ef6-c215-4bd2-842c-cb04aec5eb70"),
    ("fengshen", "封神演义", "53013970-effd-4f50-aef7-728ca13de69a"),
]
ARMS = ("EDMONDS", "ARGMAX", "ROOT")
_ORIG_MSA = nx.maximum_spanning_arborescence


# ── Small structural helpers (same definitions as the paper's scripts) ──────
def count_cycles(parents: dict) -> int:
    done: set = set()
    cycles = 0
    for start in parents:
        if start in done:
            continue
        pos: dict = {}
        node = start
        while node in parents and node not in done and node not in pos:
            pos[node] = len(pos)
            node = parents[node]
        if node in pos and node not in done:
            cycles += 1
        done.update(pos)
    return cycles


def map_metrics(parents: dict, universe: set, exclude: set | None = None) -> dict:
    """max_children / roots / cycles on a raw parent map.

    max_children follows HierarchyMetrics.compute (largest child count over
    parent values). roots = nodes of the universe with no parent at all
    (several roots are expected for the voting baseline). `exclude` leaves the
    uber-root out of the root count, as the July 2026 scripts did.
    """
    parents = {k: v for k, v in parents.items() if v}
    universe = {n for n in universe if n} - (exclude or set())
    ch = Counter(parents.values())
    top = ch.most_common(1)
    return {
        "nodes": len(universe),
        "parents": len(parents),
        "max_children": top[0][1] if top else 0,
        "max_children_node": top[0][0] if top else "",
        "roots": sum(1 for n in universe if n not in parents),
        "cycles": count_cycles(parents),
    }


def hier_metrics(snapshot) -> dict:
    m = HierarchyMetrics.compute(snapshot)
    return {
        "avg_depth": round(m.avg_depth, 4),
        "max_depth": m.max_depth,
        "root_count": m.root_count,
        "max_children": m.max_children,
        "max_children_node": m.max_children_node,
        "total_locations": m.total_locations,
        "total_parents": m.total_parents,
    }


def parent_diff(a: dict, b: dict) -> dict:
    """Where do two parent maps disagree (nodes present in both)?"""
    common = sorted(set(a) & set(b))
    diff = [n for n in common if a[n] != b[n]]
    return {"common": len(common), "only_a": len(set(a) - set(b)),
            "only_b": len(set(b) - set(a)), "diff": len(diff)}


# ── Taps ────────────────────────────────────────────────────────────────────
class SolverTap:
    """Stands in for nx.maximum_spanning_arborescence. Records G and T."""

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.calls = 0
        self.G: nx.DiGraph | None = None
        self.parents: dict = {}
        self.diag: dict = {}
        self.root: str | None = None

    def __call__(self, G, *args, **kwargs):
        self.calls += 1
        self.G = G
        # The root is whatever EdmondsResolver.execute decided (its local
        # `uber_root`), read straight from the caller's frame. It cannot be
        # inferred as "the node with no incoming edge": on some novels edges
        # do point at it (a chapter may extract a larger place containing it).
        caller = sys._getframe(1)
        root = caller.f_locals.get("uber_root")
        if not root:
            raise RuntimeError(f"{self.mode}: cannot read uber_root from the caller's frame")
        self.root = root
        sinks = [n for n in G.nodes if G.in_degree(n) == 0]
        self.diag_pre = {
            "root": root,
            "n_nodes": G.number_of_nodes(),
            "n_edges": G.number_of_edges(),
            "n_out_edges_total": int(sum(G.out_degree(n) for n in G.nodes)),
            "root_has_incoming_edge": G.in_degree(root) > 0,
            "n_sinks": len(sinks),
        }
        if self.mode == "EDMONDS":
            T = _ORIG_MSA(G, *args, **kwargs)
        elif self.mode == "ROOT":
            T = nx.DiGraph()
            T.add_nodes_from(G.nodes)
            for v in G.nodes:
                if v != root:
                    # a reachable node need not have a DIRECT root edge
                    w = G[root][v]["weight"] if G.has_edge(root, v) else 0.0
                    T.add_edge(root, v, weight=w)
        elif self.mode == "ARGMAX":
            T = nx.DiGraph()
            T.add_nodes_from(G.nodes)
            for v in sorted(G.nodes):
                if v == root:
                    continue
                u, _, d = max(
                    G.in_edges(v, data=True),
                    key=lambda e: (e[2].get("weight", 1.0), e[0]),
                )
                T.add_edge(u, v, **d)
        else:
            raise ValueError(self.mode)
        self.parents = {v: u for u, v in T.edges()}
        t_roots = sorted(n for n in T.nodes if T.in_degree(n) == 0)
        self.diag = {
            **self.diag_pre,
            "solver_out_edges": T.number_of_edges(),
            "solver_out_cycles": count_cycles(self.parents),
            "solver_out_components": int(nx.number_weakly_connected_components(T)),
            "solver_roots": t_roots[:5],
            # the production call passes no root: the library picks one
            "solver_root_is_uber_root": t_roots == [root],
            "weight_sum": round(sum(d.get("weight", 0) for _, _, d in T.edges(data=True)), 4),
        }
        return T


class LocalsTap:
    """Captures EdmondsResolver.execute's local variables when it returns.

    execute is an async def with no await inside, so its coroutine frame
    returns exactly once. Read via sys.setprofile: no production change.
    """

    KEYS_DICT = ("base_parents", "edmonds_parents", "parents")
    KEYS_LIST = ("orphans", "dropped_children", "unreachable", "protected")
    KEYS_SCALAR = (
        "uber_root", "name_contain_applied", "prior_applied", "bare_dropped",
        "inversions_flipped", "orphans_filled", "cycles_broken",
        "phantoms_lifted", "final_cycles_broken", "unreachable",
    )

    def __init__(self) -> None:
        self.captured: dict | None = None
        self.n_returns = 0
        self._code = EdmondsResolver.execute.__code__

    def install(self) -> None:
        sys.setprofile(self._hook)

    def uninstall(self) -> None:
        sys.setprofile(None)

    def _hook(self, frame, event, arg) -> None:
        if event != "return" or frame.f_code is not self._code:
            return
        self.n_returns += 1
        loc = frame.f_locals
        out: dict = {}
        for k in self.KEYS_DICT:
            if isinstance(loc.get(k), dict):
                out[k] = dict(loc[k])
        for k in self.KEYS_LIST:
            v = loc.get(k)
            if isinstance(v, (list, set, frozenset)):
                out[k] = sorted(v)
        for k in self.KEYS_SCALAR:
            if k in loc and not isinstance(loc[k], (dict, list, set, frozenset)):
                out[k] = loc[k]
        # keep the LAST complete return (guards against any partial event)
        if "parents" in out:
            self.captured = out


class StageTap:
    """Records EdmondsResolver's internal phase boundaries by wrapping its
    three static post-passes. The wrapped functions call the originals, so
    behaviour is unchanged."""

    NAMES = ("_break_cycles_fixpoint", "_lift_phantom_parent_children",
             "_balance_degrees")

    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []
        self._orig: dict = {}

    def install(self) -> None:
        # On Python >= 3.10, getattr(cls, name) on a staticmethod already
        # returns the underlying function, so there is no __func__ to unwrap.
        # Restore MUST re-wrap in staticmethod(): setattr(cls, name, fn) would
        # leave a plain function that binds as an instance method.
        tap = self
        cls = EdmondsResolver
        for n in self.NAMES:
            self._orig[n] = getattr(cls, n)
        f_fix = self._orig["_break_cycles_fixpoint"]
        f_lift = self._orig["_lift_phantom_parent_children"]
        f_bal = self._orig["_balance_degrees"]

        def fix(parents, votes, edmonds_parents, uber_root):
            tap.events.append(("cycle_repair_in", dict(parents)))
            out, n = f_fix(parents, votes, edmonds_parents, uber_root)
            tap.events.append(("cycle_repair_out", dict(out)))
            return out, n

        def lift(parents, *a, **k):
            tap.events.append(("phantom_lift_in", dict(parents)))
            out = f_lift(parents, *a, **k)
            tap.events.append(("phantom_lift_out", dict(out[0])))
            return out

        def balance(parents, *a, **k):
            tap.events.append(("degree_balance_in", dict(parents)))
            out = f_bal(parents, *a, **k)
            tap.events.append(("degree_balance_out", dict(out)))
            return out

        cls._break_cycles_fixpoint = staticmethod(fix)
        cls._lift_phantom_parent_children = staticmethod(lift)
        cls._balance_degrees = staticmethod(balance)

    def uninstall(self) -> None:
        for n, o in self._orig.items():
            setattr(EdmondsResolver, n, staticmethod(o))
        self._orig.clear()


# ── DB helpers (scratch only) ───────────────────────────────────────────────
def _ws_row(novel_id: str) -> str:
    con = sqlite3.connect(str(SCRATCH_DB))
    try:
        row = con.execute(
            "SELECT structure_json FROM world_structures WHERE novel_id=?", (novel_id,)
        ).fetchone()
    finally:
        con.close()
    if row is None:
        raise RuntimeError(f"no world_structures row for {novel_id}")
    return row[0]


def _ws_write(novel_id: str, structure_json: str) -> None:
    con = sqlite3.connect(str(SCRATCH_DB))
    try:
        con.execute(
            "UPDATE world_structures SET structure_json=? WHERE novel_id=?",
            (structure_json, novel_id),
        )
        con.commit()
    finally:
        con.close()


async def _clear_snapshots(novel_id: str) -> None:
    conn = await get_connection()
    try:
        await conn.execute("DELETE FROM hierarchy_snapshots WHERE novel_id=?", (novel_id,))
        await conn.commit()
    finally:
        await conn.close()


async def _ws_parents(novel_id: str) -> dict:
    from src.db import world_structure_store

    ws = await world_structure_store.load(novel_id)
    return dict(ws.location_parents) if ws else {}


# ── Runs ────────────────────────────────────────────────────────────────────
class CapturingVoteResolver(VoteResolver):
    def __init__(self) -> None:
        self.captured: dict = {}

    async def execute(self, snapshot):
        result = await super().execute(snapshot)
        self.captured = {k: v for k, v in result.parent_overrides.items() if v}
        return result


def build_pipeline(novel_id: str, title: str) -> GeoOrchestrator:
    """The deployed pipeline of whichever code tree is on sys.path.

    Current tree: build_default_orchestrator (its single source of truth).
    Frozen tree (2026-08-02): tier -> votes -> prior -> edmonds -> suffix, in
    the order the rebuild endpoint assembled it inline
    (backend/src/api/routes/world_structure.py, analysis_service.py)."""
    builder = getattr(_orch_module, "build_default_orchestrator", None)
    if builder is not None:
        return builder(novel_id, title)
    from src.services.geo_skills.knowledge_prior import KnowledgePrior
    from src.services.geo_skills.suffix_normalizer import SuffixNormalizer

    orch = GeoOrchestrator(novel_id)
    orch.add_skill("tier", TierClassifier(novel_id))
    orch.add_skill("votes", VoteBuilder(novel_id))
    orch.add_skill("prior", KnowledgePrior(novel_title=title))
    orch.add_skill("edmonds", EdmondsResolver())
    orch.add_skill("suffix", SuffixNormalizer())
    return orch


async def _run(orch: GeoOrchestrator, novel_id: str) -> list:
    """Run from the stored world_structure, never from a leftover snapshot.

    The current tree has run(fresh=True). The frozen tree has no `fresh` flag:
    its run() resumes from the latest stored snapshot if one exists, so this
    clears this novel's snapshots first - which makes it start from
    world_structures exactly like fresh=True."""
    await _clear_snapshots(novel_id)
    if "fresh" in inspect.signature(orch.run).parameters:
        agen = orch.run(fresh=True)
    else:
        agen = orch.run()
    events: list = []
    async for ev in agen:
        events.append([ev.stage, ev.message[:160]])
    return events


async def _final(orch: GeoOrchestrator, novel_id: str):
    snap = getattr(orch, "_last_run_snapshot", None)  # absent in the frozen tree
    return snap if snap is not None else await orch.store.load_latest(novel_id)


def _uber_root(voting_parents: dict, tiers: dict) -> str:
    root = EdmondsResolver._find_uber_root(voting_parents)
    if not root:
        root = next((n for n, t in tiers.items() if t == "world"), "")
    return root or "天下"


async def run_voting(novel_id: str) -> dict:
    """The paper's greedy-voting baseline: tier -> votes -> voting."""
    voting = CapturingVoteResolver()
    orch = GeoOrchestrator(novel_id)
    orch.add_skill("tier", TierClassifier(novel_id))
    orch.add_skill("votes", VoteBuilder(novel_id))
    orch.add_skill("voting", voting)
    await _run(orch, novel_id)
    snap = await _final(orch, novel_id)
    universe = set(snap.location_tiers) | set(snap.parent_votes)
    return {
        "parents": dict(voting.captured),
        "universe": sorted(universe),
        "uber_root": _uber_root(voting.captured, snap.location_tiers),
    }


# Voting-baseline anchors recorded on 2026-07-22 in
# paper/evaluation/v071/baselines/m5-no-edmonds.json ("voting_clean"). The
# frozen environment (2026-08-02 code + 2026-04-22 extraction data) should
# reproduce them; a mismatch means the setup is NOT the paper's system.
VOTING_ANCHOR_0722 = {
    "xiyouji": {"nodes": 968, "parents": 684, "max_children": 266, "roots": 283},
    "honglou": {"nodes": 852, "parents": 562, "max_children": 143, "roots": 289},
    "shuihu": {"nodes": 1750, "parents": 1288, "max_children": 167, "roots": 461},
    "sanguo": {"nodes": 1319, "parents": 840, "max_children": 96, "roots": 478},
    "fengshen": {"nodes": 600, "parents": 438, "max_children": 135, "roots": 161},
}


def anchor_check(slug: str, voting: dict) -> dict:
    m = voting["metrics"]
    got = {k: m[k] for k in ("nodes", "parents", "max_children", "roots")}
    want = VOTING_ANCHOR_0722[slug]
    return {"got": got, "anchor_2026_07_22": want,
            "mismatching_fields": [k for k in want if want[k] != got[k]]}


async def run_arm(novel_id: str, title: str, mode: str) -> dict:
    solver = SolverTap(mode)
    stage = StageTap()
    loc = LocalsTap()
    nx.maximum_spanning_arborescence = solver
    stage.install()
    loc.install()
    t0 = time.perf_counter()
    try:
        orch = build_pipeline(novel_id, title)
        events = await _run(orch, novel_id)
        final = await _final(orch, novel_id)
        versions = await orch.store.list_versions(novel_id)
        per_tag: dict = {}
        for v in versions:
            s = await orch.store.load_version(novel_id, v["version"])
            if s is not None:
                per_tag[v["tag"]] = dict(s.location_parents)
    finally:
        nx.maximum_spanning_arborescence = _ORIG_MSA
        stage.uninstall()
        loc.uninstall()
    for n in StageTap.NAMES:
        if not isinstance(vars(EdmondsResolver).get(n), staticmethod):
            raise RuntimeError(f"restore failed: EdmondsResolver.{n} is not a staticmethod")
    # Fail loud. GeoSkill.run() swallows every exception and lets the pipeline
    # continue, so a broken solver would otherwise yield three identical arms
    # that look like "the solver makes no difference".
    if solver.calls != 1 or not solver.diag:
        step = [m for s, m in events if s == "edmonds"]
        raise RuntimeError(
            f"{mode}: solver was called {solver.calls} time(s), expected exactly 1; "
            f"edmonds step events: {step}")
    elapsed = round(time.perf_counter() - t0, 2)

    stage_parents = {}
    for name, p in stage.events:
        stage_parents[name] = p  # repeated names: last one wins (the final pass)
    order = [name for name, _ in stage.events]
    L = loc.captured or {}
    return {
        "mode": mode,
        "elapsed_s": elapsed,
        "events": events,
        # Was the knowledge-prior step actually applied? The frozen tree has
        # hardcoded priors for four novels only; the fifth falls back to an LLM
        # call, which is disabled here, so its prior step is skipped.
        "prior_skill": next((m for s, m in events if s == "prior"), "absent"),
        "stage_order": order,
        "stage_parents": stage_parents,
        "locals": L,
        "locals_n_returns": loc.n_returns,
        "solver": solver.diag,
        "solver_calls": solver.calls,
        "T_parents": solver.parents,
        "G_edges": [[u, v, d.get("weight", 0.0)] for u, v, d in solver.G.edges(data=True)]
        if mode == "EDMONDS" else None,
        "per_tag_parents": per_tag,
        "final_parents": dict(final.location_parents),
        "final_tiers": dict(final.location_tiers),
        "metrics_final": hier_metrics(final),
    }


def compare_arms(arms: dict, voting: dict) -> dict:
    """Cross-arm comparisons at three levels: solver output (T), the
    EdmondsResolver output (per_tag['edmonds']), and the final pipeline."""
    out: dict = {"T": {}, "edmonds_skill": {}, "final": {}}
    for lvl, get in (
        ("T", lambda a: a["T_parents"]),
        ("edmonds_skill", lambda a: a["per_tag_parents"].get("edmonds", {})),
        ("final", lambda a: a["final_parents"]),
    ):
        for x, y in (("EDMONDS", "ARGMAX"), ("EDMONDS", "ROOT"), ("ARGMAX", "ROOT")):
            out[lvl][f"{x}_vs_{y}"] = parent_diff(get(arms[x]), get(arms[y]))
        out[lvl]["final_vs_voting"] = parent_diff(get(arms["EDMONDS"]), voting["parents"])

    # Which solver-level differences survive the post-passes?
    t_diff = {n for n in arms["EDMONDS"]["T_parents"]
              if n in arms["ARGMAX"]["T_parents"]
              and arms["EDMONDS"]["T_parents"][n] != arms["ARGMAX"]["T_parents"][n]}
    fE, fA = arms["EDMONDS"]["final_parents"], arms["ARGMAX"]["final_parents"]
    out["solver_diff_nodes"] = {
        "n_T_EDMONDS_ne_ARGMAX": len(t_diff),
        "n_still_different_after_pipeline": sum(1 for n in t_diff if fE.get(n) != fA.get(n)),
        "n_same_after_pipeline": sum(1 for n in t_diff if fE.get(n) == fA.get(n)),
    }

    # Structural effect of the solver alone, before any post-pass
    out["solver_only_metrics"] = {
        m: map_metrics(arms[m]["T_parents"], set(arms[m]["T_parents"]) | set(arms[m]["T_parents"].values()))
        for m in ARMS
    }
    return out


def validity_check(arms: dict) -> dict:
    """Built-in check. Prediction: a node with no outgoing edge in the
    candidate graph gets the same parent under EDMONDS and under ARGMAX,
    because choosing a parent for it can never close a cycle.

    A difference only counts as a violation if Edmonds picked an incoming edge
    whose weight is BELOW the node's maximum (a genuine departure from the
    prediction). Edges that tie for the maximum may legitimately be broken
    differently by the two procedures and are counted separately."""
    G = nx.DiGraph()
    G.add_weighted_edges_from(arms["EDMONDS"]["G_edges"])
    tE, tA = arms["EDMONDS"]["T_parents"], arms["ARGMAX"]["T_parents"]
    res: dict = {}
    for label, has_out in (("no_outgoing_edge", False), ("has_outgoing_edge", True)):
        n_nodes = same = tied = below = 0
        for n in G.nodes:
            if (G.out_degree(n) > 0) is not has_out or n not in tE or n not in tA:
                continue
            n_nodes += 1
            if tE[n] == tA[n]:
                same += 1
                continue
            w_max = max(d["weight"] for _, _, d in G.in_edges(n, data=True))
            w_e = G[tE[n]][n]["weight"]
            if abs(w_e - w_max) < 1e-12:
                tied += 1
            else:
                below += 1
        res[label] = {"n": n_nodes, "same_parent": same,
                      "differ_only_by_tie_break": tied,
                      "edmonds_below_max": below}
    res["PASS"] = res["no_outgoing_edge"]["edmonds_below_max"] == 0
    graphs = {(a["solver"]["n_nodes"], a["solver"]["n_edges"],
               a["solver"]["n_out_edges_total"]) for a in arms.values()}
    res["arms_share_identical_graph"] = len(graphs) == 1
    return res


async def run_novel(slug: str, title: str, novel_id: str, steady: bool) -> dict:
    """Back up the stored start state, run, and ALWAYS put it back."""
    ws_original = _ws_row(novel_id)
    (OUT_DIR / f"ws-original-{slug}.json").write_text(ws_original, encoding="utf-8")
    try:
        return await _run_novel_inner(slug, title, novel_id, steady, ws_original)
    finally:
        _ws_write(novel_id, ws_original)


async def _run_novel_inner(slug: str, title: str, novel_id: str, steady: bool,
                           ws_original: str) -> dict:
    print(f"\n[E1] {title} ({slug})", flush=True)
    ws_original_parents = json.loads(ws_original).get("location_parents", {})

    # 1. voting baseline, read from the stored state
    voting = await run_voting(novel_id)
    vp = voting["parents"]
    root = voting["uber_root"]
    vm = map_metrics(vp, set(voting["universe"]), exclude={root})
    anchor = anchor_check(slug, {"metrics": vm})
    print(f"  voting baseline: {vm}  uber_root={root}", flush=True)
    print("  setup gate vs 2026-07-22 anchors: "
          + ("MATCH" if not anchor["mismatching_fields"] else f"MISMATCH {anchor}"),
          flush=True)

    # 2. main experiment from the pure-extraction start state
    d = json.loads(ws_original)
    d["location_parents"] = dict(vp)
    _ws_write(novel_id, json.dumps(d, ensure_ascii=False))
    readback = await _ws_parents(novel_id)
    if readback != vp:
        raise RuntimeError(f"{slug}: start-state write-back mismatch "
                           f"({len(readback)} vs {len(vp)})")
    arms: dict = {}
    for mode in ARMS:
        arms[mode] = await run_arm(novel_id, title, mode)
        print(f"  [{mode:<7}] {arms[mode]['metrics_final']}  "
              f"{arms[mode]['elapsed_s']}s", flush=True)
    again = await run_arm(novel_id, title, "EDMONDS")
    determinism = {
        "bit_identical_final_parents": again["final_parents"] == arms["EDMONDS"]["final_parents"],
        **parent_diff(again["final_parents"], arms["EDMONDS"]["final_parents"]),
    }

    result = {
        "novel": slug, "title": title, "novel_id": novel_id,
        "voting_baseline": {"n_parents": len(vp), "metrics": vm, "uber_root": root},
        "voting_parents": dict(vp),  # per-node greedy-voting parents (used by A1)
        "setup_gate_vs_2026_07_22": anchor,
        "start_state": {
            "kind": "world_structures.location_parents := greedy-voting output",
            "n_parents_written": len(vp),
            "n_parents_stored_before": len(ws_original_parents),
        },
        "steady_state_included": steady,
        "pure_extraction": {m: _slim(a) for m, a in arms.items()},
        "compare": compare_arms(arms, voting),
        "validity": validity_check(arms),
        "determinism": determinism,
    }

    # 3. supplementary: same arms from the stored (steady) state
    if steady:
        _ws_write(novel_id, ws_original)
        steady_arms = {m: await run_arm(novel_id, title, m) for m in ("EDMONDS", "ARGMAX")}
        for m, a in steady_arms.items():
            print(f"  [steady {m:<7}] {a['metrics_final']}", flush=True)
        result["steady_state"] = {
            "kind": "world_structures as stored",
            "arms": {m: _slim(a) for m, a in steady_arms.items()},
            "compare": {
                "T": parent_diff(
                    steady_arms["EDMONDS"]["T_parents"],
                    steady_arms["ARGMAX"]["T_parents"],
                ),
                "final": parent_diff(
                    steady_arms["EDMONDS"]["final_parents"],
                    steady_arms["ARGMAX"]["final_parents"],
                ),
            },
        }
    return result


def _slim(a: dict) -> dict:
    """Keep everything except the bulky stage_parents (final + T + locals
    already carry what downstream analysis needs); keep per-tag parents."""
    out = dict(a)
    sp = out.pop("stage_parents")
    out["stage_metrics"] = {k: map_metrics(p, set(p) | set(p.values())) for k, p in sp.items()}
    return out


async def main() -> int:
    only = set()
    steady = "--no-steady" not in sys.argv
    argv = sys.argv[1:]
    i = 0
    while i < len(argv):
        if argv[i] == "--only" and i + 1 < len(argv):
            only.add(argv[i + 1])
            i += 2
        else:
            i += 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    def _git(*args: str) -> str | None:
        r = subprocess.run(["git", "-C", str(BACKEND), *args], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    # An exported snapshot (git archive) is not a repository: label it explicitly.
    head = _git("rev-parse", "HEAD") or os.environ.get("E1_CODE_LABEL", "unknown")
    geo_status = _git("status", "--short", "--", "src/services/geo_skills")
    meta = {
        "code_dir": str(BACKEND),
        "backend_head": head,
        "imported_geo_skills_from": str(_CODE_FILE),
        "geo_skills_worktree": (geo_status or "clean") if geo_status is not None else "n/a (exported snapshot)",
        "python": platform.python_version(),
        "networkx": nx.__version__,
        "db_path": str(DB_PATH),
        "db_size": SCRATCH_DB.stat().st_size,
        "evolve_params_json": os.environ.get("EVOLVE_PARAMS_JSON"),
        "hash_seed_fixed": os.environ.get("PYTHONHASHSEED"),
    }
    print(f"[E1] meta: {meta}", flush=True)
    if geo_status:
        print("[E1] WARNING: geo_skills has uncommitted changes", flush=True)

    summary = {"_meta": meta, "per_novel": []}
    for slug, title, novel_id in NOVELS:
        if only and slug not in only:
            continue
        r = await run_novel(slug, title, novel_id, steady)
        (OUT_DIR / f"e1-{slug}.json").write_text(
            json.dumps(r, ensure_ascii=False), encoding="utf-8")
        summary["per_novel"].append(_summary_row(r))
    (OUT_DIR / ("summary.json" if not only else "summary-partial.json")).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n[E1] done ->", OUT_DIR, flush=True)
    return 0


def _summary_row(r: dict) -> dict:
    pe = r["pure_extraction"]
    return {
        "novel": r["novel"],
        "voting": r["voting_baseline"]["metrics"],
        "setup_gate_vs_2026_07_22": r["setup_gate_vs_2026_07_22"],
        "prior_skill_EDMONDS": pe["EDMONDS"]["prior_skill"],
        "solver_locals": {
            m: {k: (len(v) if isinstance(v, (list, dict)) else v)
                for k, v in pe[m]["locals"].items()
                if k in ("base_parents", "orphans", "uber_root", "name_contain_applied",
                         "prior_applied", "bare_dropped", "unreachable")}
            for m in ARMS
        },
        "start": r["start_state"],
        "final_metrics": {m: pe[m]["metrics_final"] for m in ARMS},
        "final_parent_diff": r["compare"]["final"],
        "T_parent_diff": r["compare"]["T"],
        "solver_only_metrics": r["compare"]["solver_only_metrics"],
        "solver_diff_nodes": r["compare"]["solver_diff_nodes"],
        "validity": r["validity"],
        "determinism": r["determinism"],
    }


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
