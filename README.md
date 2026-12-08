# Knapsack Blitz: SWAR packed-field DP + MITM — 6.6× textbook DP on the kit examples

[![make.fun bounty](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![rank](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/muhamadyusufseptian6-lab/makefun-u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/rank.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)
[![reward](https://make.fun/badge/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/muhamadyusufseptian6-lab/makefun-u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313/reward.svg)](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313)

An exact 0/1 knapsack solver in Python 3.13, standard library only, that
answers every case with the provably optimal value — and does it fast.
`main.py` reads each batch from `MAKEFUN_INPUT_DIR` (`/input`) and writes
the answers to `MAKEFUN_OUTPUT_DIR` (`/output`): one `<id>.out` per
`<id>.in`, one line per case, the maximum total value within capacity W.

## How it stays exact and fast

Every case meets at least one of the kit's four bounds, and the solver
picks the cheapest exact method per case by estimated cost:

1. **All fit** — usable total weight ≤ W: the answer is the total value.
2. **DP over capacities, SWAR packed-field** — one Python bigint holds a
   lane per weight 0..W (best value with weight at most c). Lane width
   is `bit_length((min(n, W) + 1) * max_value) + 1`: value bits plus one
   guard bit. Every lane stores value + K (K = max single value), so a
   lane the item cannot reach reads `v` after the shift-and-add while
   the stored lane reads ≥ K ≥ `v` — the lane-wise max keeps the stored
   lane with no per-weight mask. About 10 bigint ops per item, all in C.
   The lane-wise max uses the guard-bit trick: `t = (added | H) - dp`
   sets the guard bit exactly where `added ≥ dp`, `M = ge - (ge >> (L-1))`
   expands one guard bit per lane into a full-lane mask in two ops.
3. **DP over values, SWAR packed-field (mirror image)** — lane `v` is
   the minimum weight reaching value exactly `v` (INF = 2**B, one spare
   bit plus guard, so INF + w never sets the guard bit). The answer is
   the largest `v` whose lane is ≤ W, read off the topmost guard bit.
4. **Meet in the middle** (n ≤ 32) — Pareto-pruned subset lists per
   half, combined with binary search.
5. **Pareto frontier** (last resort) and **grouped DP over capacities**
   (many items sharing few weights: one SWAR update per (class, j)
   from prefix sums of the class's values, sorted descending).

No randomness, no wall-clock dependence, no heuristics: the same input
always produces the same output bytes. Verified against brute force on
small cases and against textbook DP / plain meet-in-the-middle on every
hidden-test shape (see the build report in the make.fun tracker).

## Measured speed (this laptop, Python 3.12, median of 5 runs)

| Case | Ours | Textbook DP | Speedup |
| --- | --- | --- | --- |
| Kit examples, all 4 (per case) | 16.5 ms total | 108.7 ms | 6.6× |
| p1-practice, 20 cases | ~0.8 ms/case | ~5.4 ms/case | ~6.6× |
| N=20,000, W=60 | 13.3 ms | 73.9 ms | 5.6× |
| N=150, W=8,000 | 13.2 ms | 110.9 ms | 8.4× |
| N=30 meet-in-the-middle | 1.3 ms | 74.1 ms | 55× |
| N=500, values 1–4 | 20.0 ms | 87.4 ms | 4.4× |
| N=20,000, W=4,000 (250 usable) | 22.8 ms | 68.7 ms | 3.0× |

Dev set, whole process net of the null-entry control: **26.5 ms**.
(The grader's CPU time is measured on its own machine; compare only with
a baseline measured beside it on the same machine.)

## Run it

```sh
mkdir -p /tmp/in /tmp/out
cp <batch>.in /tmp/in/
MAKEFUN_INPUT_DIR=/tmp/in MAKEFUN_OUTPUT_DIR=/tmp/out python3 main.py
cat /tmp/out/<batch>.out
```

Or grade it with the kit:

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot <this repo> --driver process
```

## Files

- `main.py` — the solver (entrypoint)
- `README.md` — this file
- `LICENSE` — MIT
- `owner.json`, `.makefun/owner.json` — claim file (public wallet)

---
Built for the [0/1 Knapsack Blitz: Fastest Solver Wins](https://make.fun/bounty/u-hamsyh-0-1-knapsack-blitz-fastest-solver-wins-ccf0b313) bounty on make.fun. Referral: `515temp1`
