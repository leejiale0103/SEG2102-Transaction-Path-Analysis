# Time-Filtered Transaction Path Retrieval in Financial Transaction Networks

SEG2102 Database Management Systems — comparative study of PostgreSQL 16 (relational) and Neo4j 5 Community Edition (NoSQL graph). Motivation: retrieving short transfer paths inside a time window, as an investigative aid for tracing money-mule account networks.

## Scope
This experiment compares early and late fixed time-window filtering for directed paths of exactly one, two or three transfers. The data are deterministic synthetic records, not real banking records or verified mule-account labels. A path is not proof of chronological fund movement or money laundering.

## Repository contents
- `benchmark.py`: synthetic dataset generation, schema creation, queries, correctness oracle, timing and graphs.
- `integrity_tests.py`: constraint tests with rollback.
- `access_control_tests.py`: temporary users and permission tests.
- `execution_plan_tests.py`: query plans for the largest-output 100,000-transfer, three-hop, seven-day case, plus machine configuration.
- `analysis_stats.py`: origin-cluster bootstrap 95% confidence intervals (15 clusters = dataset size x origin account, because cases sharing an origin are correlated), paired one-sided Wilcoxon tests on the 15 cluster means, and dataset-regeneration checks (no database needed).
- `make_report_figures.py`: regenerates the report figures in `figures/` from `results/` (no database needed).
- `requirements.txt`: Python dependency ranges.
- `results/`: original measurements, synthetic CSV datasets, summary, graphs, integrity/access tests, PostgreSQL relation sizes, execution plans, `confidence_intervals.csv` and `reproducibility_checks.txt`.
- `figures/`: figures used in the report.

## Reproduction
Tested on macOS ARM64, Python 3.13.2, PostgreSQL 16.16 and Neo4j 5.26.34 Community. Docker can be used to start both engines. Exact measured environment is in `results/environment.json`; hardware and Docker resource information collected after benchmarking is in `results/execution_plans/plan_environment.json`.

**Warning:** The benchmark drops PostgreSQL accounts/transactions tables and deletes all Neo4j nodes. Use fresh, dedicated, disposable local databases only. Bind database ports to loopback and use your own local test credentials. The access-control tests require administrative privileges and create and remove temporary users. Preserve the included original results before rerunning.

Create a PostgreSQL database named `seg2102` and a dedicated Neo4j instance. In a terminal from the repository directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export PG_DSN='postgresql://USER:PASSWORD@localhost:5432/seg2102'
export NEO_URI='bolt://localhost:7687'
export NEO_USER='neo4j'
export NEO_PASSWORD='YOUR_LOCAL_PASSWORD'
python benchmark.py self-test
python benchmark.py run --repeats 1 --allow-reset --out pilot_results
python benchmark.py run --repeats 10 --allow-reset --out results
python benchmark.py summarize --out results
python integrity_tests.py
python access_control_tests.py
python execution_plan_tests.py
# analysis of the recorded results (no databases required)
python analysis_stats.py
python make_report_figures.py   # run analysis_stats.py first: Fig. 2 reads results/confidence_intervals.csv
```

Replace credential placeholders locally. Do not commit actual passwords or private data. To reproduce the hardware metadata commands exactly, use Docker container names `seg2102-postgres` and `seg2102-neo4j` on macOS. The profiling script expects the final 100,000-transaction dataset to remain loaded.

## Recorded results
The original benchmark contains 3,600 timed queries and all matched the independent Python reference. Mean client-observed latency was approximately 0.455 ms (PostgreSQL early), 4.567 ms (PostgreSQL late), 1.807 ms (Neo4j early) and 2.758 ms (Neo4j late). These results are specific to the recorded workload and environment. Sequential QPS is estimated from timings, not concurrent throughput. Execution plans profile one case (the largest-output three-hop query at 100,000 transfers with a seven-day window) and should not be interpreted as aggregate benchmark results.

Integrity and access-control results describe the tested schemas and database editions, not all configurations. Neo4j Community has edition-specific authorization limitations. PostgreSQL relation sizes do not establish a cross-engine storage comparison. Historical CPU and memory utilization were not recorded.

Review all code and results as a group before submission and follow university academic integrity requirements.
