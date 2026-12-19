# Diagnostic Evaluation Scripts (ARBOR v17)

This directory contains the controlled diagnostic scripts and frozen summary outputs
used to generate Tables 2, 3, and 4 and the programmatic verification checks in the paper.

## Files

- `e1_solver_swap.py` & `e1_summary.py`: Solver-swapped control (`EDMONDS` vs. `ARGMAX` vs. `ROOT`)
  from an identical pure-extraction start state (`frozen-0802`), producing Table 2.
- `a1_reassignment.py`: Semantic reassignment counter (fixed vs. broken parents relative to
  greedy voting on the strict expert-confirmed gold subset), producing Tables 3 and 4.
- `verify_parent_metric_blindness.py`: Programmatic proof that errata-closure `parent_precision`
  is invariant to reassigning gold-correct nodes (99.25% floor).
- `verify_w4_counterexamples.py`: Unit verification of root-edge injection and guarded
  fixpoint cycle repair on the frozen resolver.
- `outputs/e1-frozen-0802/SUMMARY.md` & `outputs/a1-frozen-0802/A1-SUMMARY.md`:
  Exact tabular outputs matching the manuscript.

## Usage

Run from the repository root (or set `ARV2_BACKEND=/path/to/backend`):

```bash
python3 verify_parent_metric_blindness.py ./backend
python3 verify_w4_counterexamples.py .
python3 e1_solver_swap.py
python3 a1_reassignment.py
```
