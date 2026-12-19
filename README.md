# Anonymous Submission

Code, frozen extraction snapshots, and diagnostic evaluation artifacts for an **anonymous submission** currently under double-blind review. Reviewers reach this repository via the URL embedded in the paper PDF.

All identifying information has been removed.

---

## Layout

```
backend/
  src/                       Python source (FastAPI + extraction & aggregation pipeline)
  scripts/                   Evaluation and baseline scripts
  tests/                     Automated test suite
  data/
    hierarchy_validation/    Per-novel errata gold (JSON, 4,941 nodes across 5 classical novels)
    review/                  Per-novel review artifacts
    zh_geonames.tsv          Chinese place name index
  pyproject.toml
frontend/
  src/                       React + TypeScript UI
  package.json
paper/
  latex/
    main.tex                 Current anonymized manuscript source
    references_v17.bib       Bibliography
  diagnostics/               Controlled diagnostic scripts & frozen outputs (Tables 2, 3, 4 & verification checks)
    e1_solver_swap.py        Solver-swapped control (EDMONDS vs. ARGMAX vs. ROOT)
    e1_summary.py            Summary aggregation for solver-swapped control
    a1_reassignment.py       Semantic reassignment counter (fixed vs. broken parents on strict gold)
    verify_parent_metric_blindness.py   Programmatic check of errata-closure 99.25% floor
    verify_w4_counterexamples.py        Unit check of root-edge injection & fixpoint cycle repair
    outputs/
      e1-frozen-0802/SUMMARY.md         Exact solver-swap tabular outputs (Table 2)
      a1-frozen-0802/A1-SUMMARY.md      Exact reassignment tabular outputs (Tables 3 & 4)
  data/
    frozen_extractions.db    Frozen chapter-level extractions (5 classical novels, SQLite)
  evaluation/v071/           Historical evaluation JSONs retained for provenance
LICENSE                      AGPL v3
```

---

## Quick Start

Environment: Python ≥ 3.9, Node.js ≥ 22, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com/) or an OpenAI-compatible API key.

```bash
cd backend && uv sync && uv run uvicorn src.api.main:app --reload
cd frontend && npm install && npm run dev
```

Backend: http://localhost:8000 · Frontend: http://localhost:5173

---

## Reproducing the Paper's Diagnostic Experiments

All primary diagnostic results in the manuscript are computed over the frozen chapter-level extractions (`paper/data/frozen_extractions.db`) and the five-novel errata gold (`backend/data/hierarchy_validation/*_errata_gold.json`).

### 1. Metric blindness & structural-mechanism verification (Section 4)

```bash
python3 paper/diagnostics/verify_parent_metric_blindness.py ./backend
python3 paper/diagnostics/verify_w4_counterexamples.py .
```

- `verify_parent_metric_blindness.py` verifies that only 37 / 4,941 (0.75%) gold nodes carry a `D-parent` verdict, creating an invariant 99.25% floor under errata-closure parent precision.
- `verify_w4_counterexamples.py` verifies root-edge injection and guarded fixpoint cycle repair on the resolver code.

### 2. Solver-swapped control & semantic reassignment diagnostics (Tables 2, 3, and 4)

```bash
# Controlled solver-swap (EDMONDS vs. ARGMAX vs. ROOT from identical pure-extraction start)
ARV2_BACKEND=$PWD/backend python3 paper/diagnostics/e1_solver_swap.py
python3 paper/diagnostics/e1_summary.py

# Semantic reassignment audit (fixed vs. broken parents on strict expert-confirmed gold)
ARV2_BACKEND=$PWD/backend python3 paper/diagnostics/a1_reassignment.py
```

Frozen tabular outputs matching the manuscript are archived in:
- `paper/diagnostics/outputs/e1-frozen-0802/SUMMARY.md` (Table 2)
- `paper/diagnostics/outputs/a1-frozen-0802/A1-SUMMARY.md` (Tables 3 and 4)

### 3. Test suite & full-pipeline pure-start re-derivation

```bash
cd backend
uv run pytest tests/ -x -q
VR_BASE_DB=$PWD/../paper/data/frozen_extractions.db VR_DATA_DIR=/tmp/arbor-pure-start \
  uv run python scripts/version_refresh_trialrun.py --pure-start --run
```

---

## Extraction Provenance

- **Five classical novels (diagnostic benchmark).** All primary diagnostic analyses use a single frozen chapter-level extraction snapshot (`paper/data/frozen_extractions.db`, 552 chapter records across five Chinese classical novels).
- **Gold artifacts.** Per-novel errata JSON files under `backend/data/hierarchy_validation/`:
  - `xiyouji_errata_gold.json`
  - `honglou_errata_gold.json`
  - `shuihu_errata_gold.json`
  - `sanguo_errata_gold.json`
  - `fengshen_errata_gold.json`

  Each node is annotated with entity validity, name accuracy, tier, parent, and structural-error categories.

---

## License

AGPL v3 (see `LICENSE`).
