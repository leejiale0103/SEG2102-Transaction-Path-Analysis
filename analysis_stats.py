"""Statistical summary of the recorded benchmark (no database needed).

Reads results/runs.csv and writes results/confidence_intervals.csv and
results/reproducibility_checks.txt.

Independence: the ten repetitions of one query case are not independent, and the
six cases (3 depths x 2 windows) that share an origin account on the same
network are correlated too. The unit of resampling and testing is therefore the
origin cluster (dataset size, origin account): 15 clusters of 6 cases each.
Case-level counts are reported only as descriptive statistics.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import wilcoxon

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import generate, oracle  # noqa: E402

RES = Path("results")
B = 10_000
rng = np.random.default_rng(2102)
runs = pd.read_csv(RES / "runs.csv")
assert runs.correct.astype(str).str.lower().eq("true").all()

case_keys = ["size", "depth", "window_minutes", "seed_account"]
case = (runs.groupby(case_keys + ["engine", "method"]).latency_ms.mean()
        .unstack(["engine", "method"]))
# One row per origin cluster: mean over its 6 cases (balanced, so the mean of
# cluster means equals the pooled case mean).
clus = case.groupby(["size", "seed_account"]).mean()
assert (case.groupby(["size", "seed_account"]).size() == 6).all()
variants = {"PG early": ("postgresql", "early"), "PG late": ("postgresql", "late"),
            "Neo4j early": ("neo4j", "early"), "Neo4j late": ("neo4j", "late")}


def boot(stat, n):
    idx = rng.integers(0, n, size=(B, n))
    return stat(idx)


rows = []
n = len(clus)
for name, col in variants.items():
    v = clus[col].to_numpy()
    d = boot(lambda i: v[i].mean(axis=1), n)
    rows.append((f"mean latency, {name} (ms)", v.mean(), *np.percentile(d, [2.5, 97.5])))
for eng, label in (("postgresql", "PostgreSQL"), ("neo4j", "Neo4j")):
    late, early = clus[(eng, "late")].to_numpy(), clus[(eng, "early")].to_numpy()
    red = boot(lambda i: 100 * (late[i].mean(axis=1) - early[i].mean(axis=1)) / late[i].mean(axis=1), n)
    rows.append((f"reduction by early filtering, {label} (%)",
                 100 * (late.mean() - early.mean()) / late.mean(), *np.percentile(red, [2.5, 97.5])))
    p = wilcoxon(late, early, alternative="greater").pvalue
    rows.append((f"Wilcoxon signed-rank p (late > early), {label}, {n} paired origin clusters", p, np.nan, np.nan))
    rows.append((f"origin clusters where early < late, {label} (of {n})", int((early < late).sum()), np.nan, np.nan))
pe, ne = clus[("postgresql", "early")].to_numpy(), clus[("neo4j", "early")].to_numpy()
ratio = boot(lambda i: ne[i].mean(axis=1) / pe[i].mean(axis=1), n)
rows.append(("Neo4j early / PostgreSQL early mean-latency ratio", ne.mean() / pe.mean(), *np.percentile(ratio, [2.5, 97.5])))
out = pd.DataFrame(rows, columns=["quantity", "estimate", "ci95_low", "ci95_high"])
out.to_csv(RES / "confidence_intervals.csv", index=False, float_format="%.6g")
print(out.to_string(index=False))

# Reproducibility checks: stored datasets equal regenerated ones; plan case
lines = []
for size in (10_000, 50_000, 100_000):
    _, gen = generate(size)
    stored = pd.read_csv(RES / f"transactions_{size}.csv")
    ok = [tuple(r) for r in stored.itertuples(index=False, name=None)] == gen
    lines.append(f"transactions_{size}.csv equals regenerated seed-2102 dataset: {ok}")
    assert ok
_, gen = generate(100_000)
sel = runs[(runs["size"] == 100_000) & (runs.depth == 3) & (runs.window_minutes == 10080)]
top = sel.sort_values(["rows", "seed_account"], ascending=[False, True]).iloc[0]
exp = len(oracle(gen, int(top.seed_account), 0, 10080, 3))
lines.append(f"largest-output 100k/3-hop/7-day case: origin {int(top.seed_account)}, "
             f"recorded rows {int(top.rows)}, oracle rows {exp}")
(RES / "reproducibility_checks.txt").write_text("\n".join(lines) + "\n")
print("\n".join(lines))
