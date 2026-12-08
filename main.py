#!/usr/bin/env python3
"""Exact 0/1 knapsack solver (Python 3.13, standard library only).

Reads every batch in MAKEFUN_INPUT_DIR (default /input) and writes the
matching answers to MAKEFUN_OUTPUT_DIR (default /output): for each
`<id>.in` file it writes `<id>.out` with one line per case, the maximum
total value of a set of items, each taken at most once, whose total
weight is at most the capacity W. Every answer is the exact optimum.

Input format per file: first line T (number of cases); per case a line
`N W`, then N lines `weight value`. Numbers are decimal integers.

Method, picked per case by estimated cost (all exact, all deterministic):
  * all fit: total usable weight <= W -> the total value.
  * DP over capacities, SWAR packed-field: one Python bigint holds one
    lane per weight 0..W; lane c is the best value with weight at most c
    (prefix-max, so the answer is lane W). Lane width is
    bit_length((min(n, W) + 1) * max_value) + 1: value bits plus one
    guard bit. Every lane stores value + K (K = max value of one item),
    so a lane the item cannot reach (weight < w) reads v after the
    shift-and-add while the stored lane reads >= K >= v, and the
    lane-wise max keeps the stored lane with no per-weight mask. Per
    item the bigint is shifted left by w lanes, v is added in every
    lane, then a lane-wise max with the old dp via the guard-bit trick:
    t = (added | H) - dp has its guard bit set exactly where added >=
    dp (no borrow can cross a lane, because every lane difference is
    >= 1); M = ge - (ge >> (L-1)) expands one guard bit per lane into
    a full-lane mask in two ops; dp += t & M; dp is masked back to
    lanes 0..W. About 10 bigint ops per item, all in C.
  * DP over values, SWAR packed-field (mirror image): lane v is the
    minimum weight reaching value exactly v (INF = 2**B, B =
    bit_length(total weight), one spare bit plus guard, so INF + w never
    sets the guard bit). Per item: shift by v lanes, OR in INF below v,
    add w in every lane, lane-wise min by the same guard trick. The
    answer is the largest v whose lane is <= W, read off the topmost
    guard bit in O(1).
  * Meet in the middle (n <= 32): Pareto-pruned subset lists per half,
    combined with binary search.
  * Pareto frontier (last resort): the non-dominated (weight, value)
    list built item by item.
  * Grouped DP over capacities: when many items share few weights
    (n >= 1000, W <= 1000, and the grouped update count is far below
    n), items are grouped by weight; per class the values are sorted
    descending and prefix-summed, and one SWAR update per (class, j)
    is computed from the dp snapshot before the class. Lanes below
    j*w are masked out (a prefix sum can exceed the single-item bias,
    so the bias trick does not apply here).

No randomness, no wall-clock dependence, no dict/set iteration order in
any result: the same input always produces the same output bytes.
"""

import os

_INF_COST = float("inf")


def _prune(pairs):
    """Pareto-prune (weight, -value) pairs sorted by weight asc, value desc.

    Keeps only pairs no other pair beats: strictly increasing value as
    weight grows. Input must already be sorted by (weight, -value).
    """
    out = []
    best_neg = None
    for w, nv in pairs:
        if best_neg is None or nv < best_neg:
            out.append((w, nv))
            best_neg = nv
    return out


def _frontier(items, W):
    """Non-dominated (weight, -value) subset list for items, weight <= W."""
    cur = [(0, 0)]
    for w, v in items:
        new = [(tw + w, tnv - v) for tw, tnv in cur if tw + w <= W]
        cur = _prune(sorted(cur + new))
    return cur


def _dp_cap(W, items, n, max_v):
    """SWAR packed-field DP over capacities. Returns max value, weight <= W.

    Bias trick: every lane stores value + K (K = max_v), so a lane the
    item cannot reach (weight < w) reads v after the shift-and-add while
    the stored lane reads >= K >= v, and the lane-wise max keeps the
    stored lane without any per-weight mask. The stored dp is masked back
    to lanes 0..W after each item so the bigint never grows past W lanes.
    """
    cap = (min(n, W) + 1) * max_v
    L = cap.bit_length() + 1          # value bits + guard bit
    lane_mask = (1 << L) - 1
    rep = ((1 << ((W + 1) * L)) - 1) // lane_mask   # 1 in every lane
    guard = rep << (L - 1)            # guard bit of every lane
    full = (1 << ((W + 1) * L)) - 1
    bias = max_v
    dp = bias * rep                    # every lane starts at 0 + K
    vrep_cache = {}
    for w, v in items:
        vrep = vrep_cache.get(v)
        if vrep is None:
            vrep = v * rep
            if len(vrep_cache) < 2048:
                vrep_cache[v] = vrep
        added = (dp << (w * L)) + vrep
        t = (added | guard) - dp
        ge = t & guard
        m = ge - (ge >> (L - 1))
        dp += t & m
        dp &= full
    return ((dp >> (W * L)) & lane_mask) - bias


def _dp_cap_grouped(W, items, n, max_v):
    """SWAR DP over capacities, grouped by weight class.

    Items sharing a weight w form one class: sort the class values
    descending, prefix sums p[j]; taking j of them is worth p[j] at
    weight j*w. One SWAR update per (class, j), all computed from the dp
    snapshot before the class, so each item is counted at most once.
    Wins when many items share few distinct weights (e.g. W=60 with
    20,000 items): the number of updates is sum over classes of
    min(class size, W // w), far below n. Lanes below j*w are masked
    out (a prefix sum can exceed the single-item bias K, so the bias
    trick does not apply here); lanes above W are masked by the same
    mask, so the bigint never grows past W lanes.
    """
    by_w = {}
    for w, v in items:
        bucket = by_w.get(w)
        if bucket is None:
            by_w[w] = [v]
        else:
            bucket.append(v)
    cap = min(n, W) * max_v
    L = cap.bit_length() + 1          # value bits + guard bit
    lane_mask = (1 << L) - 1
    rep = ((1 << ((W + 1) * L)) - 1) // lane_mask   # 1 in every lane
    guard = rep << (L - 1)            # guard bit of every lane
    full = (1 << ((W + 1) * L)) - 1
    dp = 0
    himask_cache = {}
    for w, vals in by_w.items():
        vals.sort(reverse=True)
        prefs = []
        s = 0
        for v in vals:
            s += v
            prefs.append(s)
        base = dp
        maxj = min(len(vals), W // w)
        for j in range(1, maxj + 1):
            sh = j * w * L
            himask = himask_cache.get(sh)
            if himask is None:
                himask = full ^ ((1 << sh) - 1)
                himask_cache[sh] = himask
            added = (base << sh) + prefs[j - 1] * rep
            added &= himask
            t = (added | guard) - dp
            ge = t & guard
            m = ge - (ge >> (L - 1))
            dp += t & m
    return (dp >> (W * L)) & lane_mask


def _dp_val(W, items, total_w, total_v):
    """SWAR packed-field DP over values. Returns max value, weight <= W."""
    B = total_w.bit_length()
    L = B + 2                          # value bits + spare bit + guard bit
    lane_mask = (1 << L) - 1
    inf = 1 << B                       # larger than any real weight
    rep = ((1 << ((total_v + 1) * L)) - 1) // lane_mask
    guard = rep << (L - 1)
    full = (1 << ((total_v + 1) * L)) - 1
    inf_pat = inf * rep                # INF in every lane
    dp = inf_pat - inf                 # lane 0 = 0, the rest INF
    wrep_cache = {}
    lowinf_cache = {}
    for w, v in items:
        wrep = wrep_cache.get(w)
        if wrep is None:
            wrep = w * rep
            if len(wrep_cache) < 2048:
                wrep_cache[w] = wrep
        lowinf = lowinf_cache.get(v)
        if lowinf is None:
            lowinf = inf_pat & ((1 << (v * L)) - 1)
            if len(lowinf_cache) < 2048:
                lowinf_cache[v] = lowinf
        shifted = (dp << (v * L)) | lowinf
        added = shifted + wrep
        added &= full
        t = (dp | guard) - added
        ge = t & guard
        m = ge - (ge >> (L - 1))
        dp -= t & m
    wc = W if W < inf else inf - 1     # lanes only hold weights < inf
    t = ((wc * rep) | guard) - dp
    ge = t & guard
    top = (ge.bit_length() - 1 - (L - 1)) // L
    return top


def _mitm(W, items):
    """Meet in the middle for n <= 32. Returns max value, weight <= W."""
    half = len(items) // 2
    left = _frontier(items[:half], W)
    right = _frontier(items[half:], W)
    rweights = [w for w, _ in right]
    rvalues = [-nv for _, nv in right]   # strictly increasing already
    best = 0
    import bisect
    for w, nv in left:
        room = W - w
        i = bisect.bisect_right(rweights, room) - 1
        if i >= 0:
            val = -nv + rvalues[i]
            if val > best:
                best = val
    return best


def _pareto(W, items):
    """Pareto-frontier DP (last resort). Returns max value, weight <= W."""
    front = _frontier(items, W)
    return -min(nv for _, nv in front)


def solve_case(W, ws, vs):
    """Exact optimum for one case: capacity W, weights ws, values vs."""
    items = []
    total_w = 0
    total_v = 0
    max_v = 0
    for w, v in zip(ws, vs):
        if w <= W and v:
            items.append((w, v))
            total_w += w
            total_v += v
            if v > max_v:
                max_v = v
    n = len(items)
    if n == 0:
        return 0
    if total_w <= W:
        return total_v
    # Estimated cost in abstract units: 1 bigint word-op ~ 1, 1 Python
    # loop iteration ~ 100. Pick the cheapest exact method.
    cap_bits = (min(n, W) * max_v).bit_length() + 1
    cap_mem = (W + 1) * cap_bits // 8
    cap_cost = n * (W + 1) * cap_bits // 64 * 11 + n * 1100
    if cap_mem > 256 * 1024 * 1024:
        cap_cost = _INF_COST
    val_bits = total_w.bit_length() + 2
    val_mem = (total_v + 1) * val_bits // 8
    val_cost = n * (total_v + 1) * val_bits // 64 * 10 + n * 1100
    if val_mem > 256 * 1024 * 1024:
        val_cost = _INF_COST
    if n <= 32:
        mitm_cost = ((1 << ((n + 1) // 2)) + (1 << (n // 2))) * 100
    else:
        mitm_cost = _INF_COST
    pareto_cost = n * min(W + 1, 2048) * 100
    best = min(cap_cost, val_cost, mitm_cost, pareto_cost)
    if best == cap_cost:
        # Grouped by weight class when many items share few weights:
        # one SWAR update per (class, j) instead of one per item.
        if n >= 1000 and W <= 1000:
            by_w = {}
            for w, v in items:
                bucket = by_w.get(w)
                if bucket is None:
                    by_w[w] = 1
                else:
                    by_w[w] = bucket + 1
            grouped_updates = 0
            for w, k in by_w.items():
                grouped_updates += min(k, W // w)
            grouped_cost = (grouped_updates * ((W + 1) * cap_bits // 64 * 11 + 1100)
                            + n * 60)
            if grouped_cost < cap_cost * 0.7:
                return _dp_cap_grouped(W, items, n, max_v)
        return _dp_cap(W, items, n, max_v)
    if best == val_cost:
        return _dp_val(W, items, total_w, total_v)
    if best == mitm_cost:
        return _mitm(W, items)
    return _pareto(W, items)


def solve_all(data):
    """Solve every case in one input file's bytes; return output bytes."""
    nums = list(map(int, data.split()))
    if not nums:
        return b""
    t = nums[0]
    i = 1
    out = []
    for _ in range(t):
        n = nums[i]
        W = nums[i + 1]
        i += 2
        ws = nums[i:i + 2 * n:2]
        vs = nums[i + 1:i + 2 * n:2]
        i += 2 * n
        out.append(str(solve_case(W, ws, vs)))
    return ("\n".join(out) + "\n").encode() if out else b""


def main():
    inp = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    out = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out, exist_ok=True)
    for name in sorted(os.listdir(inp)):
        if not name.endswith(".in"):
            continue
        with open(os.path.join(inp, name), "rb") as f:
            data = f.read()
        res = solve_all(data)
        with open(os.path.join(out, name[:-3] + ".out"), "wb") as f:
            f.write(res)


if __name__ == "__main__":
    main()
