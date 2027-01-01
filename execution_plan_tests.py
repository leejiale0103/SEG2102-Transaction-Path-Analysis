"""Capture read-only execution plans and current environment for SEG2102."""
import json
import os
import platform
import subprocess
from pathlib import Path

import pandas as pd
import psycopg
from neo4j import GraphDatabase, READ_ACCESS
from benchmark import sql, cypher

out = Path("results") / "execution_plans"
out.mkdir(parents=True, exist_ok=True)
df = pd.read_csv("results/runs.csv")
# Choose the largest-output (nonempty) three-hop, seven-day query at 100,000 transfers.
cases = df[(df["size"] == 100000) & (df["depth"] == 3)
           & (df["window_minutes"] == 10080)]
case = cases.sort_values(["rows", "seed_account"], ascending=[False, True]).iloc[0]
assert int(case["rows"]) > 0
params = {"start": int(case["seed_account"]), "lo": 0, "hi": 10080}
depth = 3
expected = int(case["rows"])

def save(name, value):
    (out / name).write_text(json.dumps(value, indent=2, default=str) + "\n")

def command(*args):
    try:
        return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT,
                                       timeout=20).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Unavailable: {type(exc).__name__}"

meta = {
    "note": "Collected after the timing benchmark; not historical resource measurements.",
    "platform": platform.platform(),
    "python": platform.python_version(),
    "host_ram_bytes": command("sysctl", "-n", "hw.memsize"),
    "host_cpu": command("sysctl", "-n", "machdep.cpu.brand_string"),
    "host_logical_cpus": os.cpu_count(),
    "docker_engine_resources": command("docker", "info", "--format",
                                       "CPUs={{.NCPU}} MemoryBytes={{.MemTotal}}"),
    "containers": {
        name: command("docker", "inspect", "--format",
                      "MemoryLimitBytes={{.HostConfig.Memory}} NanoCPUs={{.HostConfig.NanoCpus}} Image={{.Image}}",
                      name)
        for name in ("seg2102-postgres", "seg2102-neo4j")
    },
    "case": {"dataset_size": 100000, "depth": depth, "expected_rows": expected,
             "params": params}
}
save("plan_environment.json", meta)

with psycopg.connect(os.environ["PG_DSN"], autocommit=True) as pg:
    pg.execute("SET default_transaction_read_only = on")
    assert pg.execute("SELECT count(*) FROM transactions").fetchone()[0] == 100000
    for method in ("late", "early"):
        query = sql(depth, method == "early")
        rows = pg.execute(query, params).fetchall()
        assert len(rows) == expected
        plan = pg.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query,
                          params).fetchone()[0]
        save(f"postgresql_{method}.json", {"query": query, "params": params, "plan": plan})
        print("Saved PostgreSQL", method, "plan", flush=True)

with GraphDatabase.driver(os.getenv("NEO_URI", "bolt://localhost:7687"),
                          auth=(os.getenv("NEO_USER", "neo4j"), os.environ["NEO_PASSWORD"])) as driver:
    with driver.session(database=os.getenv("NEO_DATABASE", "neo4j"),
                        default_access_mode=READ_ACCESS) as session:
        assert session.run("MATCH ()-[r:TRANSFER]->() RETURN count(r) AS n").single()["n"] == 100000
        for method in ("late", "early"):
            query = cypher(depth, method == "early")
            result = session.run("PROFILE " + query, **params)
            rows = list(result)
            summary = result.consume()
            assert len(rows) == expected
            save(f"neo4j_{method}.json", {"query": query, "params": params,
                                          "plan": summary.profile})
            print("Saved Neo4j", method, "plan", flush=True)

print("Execution plans saved to", out)
