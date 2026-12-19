# E1 · Solver-swap control · `frozen-0802`

The deployed pipeline is run three times from an identical start state. The only thing
swapped is the arborescence solver: **EDMONDS** (Chu-Liu/Edmonds) / **ARGMAX** (each node
takes its best incoming edge; no global solving) / **ROOT** (every unattached node goes under
the uber-root). All totals below are computed by this script from the stored parent maps.

## Setup gate - voting baseline vs the 2026-07-22 record

| novel | nodes | parents | max children | roots | fields differing from 2026-07-22 | prior step |
|---|---|---|---|---|---|---|
| 西游记 | 967 | 684 | 266 | 283 | nodes | applied |
| 红楼梦 | 851 | 562 | 143 | 289 | nodes | applied |
| 水浒传 | 1749 | 1288 | 167 | 461 | nodes | applied |
| 三国演义 | 1318 | 840 | 96 | 478 | nodes | applied |
| 封神演义 | 597 | 436 | 135 | 161 | nodes, parents | SKIPPED |

## Final output from the pure-extraction start state (main experiment)

| novel | arm | max children (node) | depth | cycles: execute return / stored snapshot / final | solver root = root chosen by code |
|---|---|---|---|---|---|
| 西游记 | EDMONDS | 90 (西牛贺洲) | 2.84 | 0 / 0 / 0 | NO |
| 西游记 | ARGMAX | 91 (西牛贺洲) | 2.84 | 0 / 0 / 0 | yes |
| 西游记 | ROOT | 102 (西牛贺洲) | 2.79 | 0 / 0 / 0 | yes |
| 红楼梦 | EDMONDS | 79 (都中) | 3.43 | 0 / 0 / 1 | NO |
| 红楼梦 | ARGMAX | 77 (都中) | 3.43 | 0 / 0 / 1 | yes |
| 红楼梦 | ROOT | 79 (都中) | 3.27 | 0 / 0 / 1 | yes |
| 水浒传 | EDMONDS | 64 (山东) | 3.77 | 0 / 1 / 1 | NO |
| 水浒传 | ARGMAX | 66 (山东) | 5.25 | 0 / 1 / 1 | yes |
| 水浒传 | ROOT | 95 (山东) | 4.99 | 0 / 1 / 1 | yes |
| 三国演义 | EDMONDS | 51 (天下) | 3.06 | 0 / 0 / 0 | yes |
| 三国演义 | ARGMAX | 54 (天下) | 3.03 | 0 / 0 / 0 | yes |
| 三国演义 | ROOT | 99 (天下) | 2.6 | 0 / 0 / 0 | yes |
| 封神演义 | EDMONDS | 32 (天下) | 2.81 | 0 / 0 / 0 | yes |
| 封神演义 | ARGMAX | 32 (天下) | 2.81 | 0 / 0 / 0 | yes |
| 封神演义 | ROOT | 35 (天下) | 2.46 | 0 / 0 / 0 | yes |

Cycles in the state as stored after the apply layer: 西游记 0, 红楼梦 0, 水浒传 0, 三国演义 0, 封神演义 0

## How many parents differ between arms

| novel | base | orphans | solver output E-A | after Edmonds step E-A | final E-A | final E-R | final A-R |
|---|---|---|---|---|---|---|---|
| 西游记 | 725 | 189 | 7 (0.8% of 902) | 13 | 13 (1.4%) | 337 (36.9%) | 345 |
| 红楼梦 | 613 | 235 | 6 (0.7% of 839) | 43 | 43 (5.1%) | 407 (48.1%) | 407 |
| 水浒传 | 1410 | 331 | 14 (0.8% of 1729) | 219 | 218 (12.5%) | 596 (34.3%) | 586 |
| 三国演义 | 874 | 440 | 13 (1.0% of 1311) | 214 | 214 (16.3%) | 568 (43.2%) | 569 |
| 封神演义 | 447 | 104 | 8 (1.5% of 545) | 0 | 0 (0.0%) | 227 (41.2%) | 227 |
| **all five** | 4069 | 1299 | **48** (0.9% of 5326) | 489 | **488** (9.1% of 5365) | **2135** (39.8%) | 2134 |

E = EDMONDS, A = ARGMAX, R = ROOT. 'solver output' = what the solver returned;
'final' = after the whole pipeline, before the apply layer.

## Built-in validity check and determinism

Prediction: a node with no outgoing edge cannot close a cycle, so Edmonds must give it its
highest-weighted incoming edge - i.e. EDMONDS == ARGMAX for every such node.

| novel | no-out-edge nodes: E below max (tie-only) | has-out-edge nodes: n / E below max | PASS | graph identical | rerun identical |
|---|---|---|---|---|---|
| 西游记 | 0 of 638 (3) | 264 / 3 | yes | yes | yes |
| 红楼梦 | 0 of 615 (0) | 224 / 4 | yes | yes | yes |
| 水浒传 | 0 of 1228 (6) | 501 / 8 | yes | yes | yes |
| 三国演义 | 0 of 951 (2) | 360 / 10 | yes | yes | yes |
| 封神演义 | 0 of 386 (1) | 159 / 4 | yes | yes | yes |
| **all five** | **0 of 3818** (12) | 1508 / 29 |  |  |  |

## Supplementary: the same two arms from the stored (steady) start state

| novel | EDMONDS max children | paper v0.71 | pure-extraction max children | parents differing E-A (final) |
|---|---|---|---|---|
| 西游记 | 66 | 63 | 90 | 2 of 1045 |
| 红楼梦 | 76 | 76 | 79 | 0 of 859 |
| 水浒传 | 47 | 47 | 64 | 0 of 1750 |
| 三国演义 | 64 | 64 | 51 | 0 of 1321 |
| 封神演义 | 31 | 31 | 32 | 0 of 652 |
| **all five** | | | | **2 of 5627** |
