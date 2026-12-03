"""Run only against the dedicated SEG2102 databases. Every test rolls back."""
import csv
import os
from pathlib import Path

import psycopg
from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError

# IDs 0, 1 and transaction 1 exist in the benchmark dataset.
new_id = 999999999
tests = [
    ("Duplicate account ID",
     "INSERT INTO accounts VALUES (0) RETURNING id",
     "CREATE (a:Account {id:0}) RETURN a.id AS id"),
    ("Duplicate transaction ID",
     "INSERT INTO transactions VALUES (1,0,1,10,100) RETURNING id",
     "MATCH (a:Account {id:0}),(b:Account {id:1}) CREATE (a)-[r:TRANSFER {id:1,ts:10,amount_cents:100}]->(b) RETURN r.id AS id"),
    ("Negative amount",
     f"INSERT INTO transactions VALUES ({new_id},0,1,10,-100) RETURNING id",
     f"MATCH (a:Account {{id:0}}),(b:Account {{id:1}}) CREATE (a)-[r:TRANSFER {{id:{new_id},ts:10,amount_cents:-100}}]->(b) RETURN r.id AS id"),
    ("Negative timestamp",
     f"INSERT INTO transactions VALUES ({new_id},0,1,-1,100) RETURNING id",
     f"MATCH (a:Account {{id:0}}),(b:Account {{id:1}}) CREATE (a)-[r:TRANSFER {{id:{new_id},ts:-1,amount_cents:100}}]->(b) RETURN r.id AS id"),
    ("Self-transfer",
     f"INSERT INTO transactions VALUES ({new_id},0,0,10,100) RETURNING id",
     f"MATCH (a:Account {{id:0}}) CREATE (a)-[r:TRANSFER {{id:{new_id},ts:10,amount_cents:100}}]->(a) RETURN r.id AS id"),
    ("Missing amount",
     f"INSERT INTO transactions VALUES ({new_id},0,1,10,NULL) RETURNING id",
     f"MATCH (a:Account {{id:0}}),(b:Account {{id:1}}) CREATE (a)-[r:TRANSFER {{id:{new_id},ts:10}}]->(b) RETURN r.id AS id"),
    ("Valid transaction (control)",
     f"INSERT INTO transactions VALUES ({new_id},0,1,10,100) RETURNING id",
     f"MATCH (a:Account {{id:0}}),(b:Account {{id:1}}) CREATE (a)-[r:TRANSFER {{id:{new_id},ts:10,amount_cents:100}}]->(b) RETURN r.id AS id"),
]

records = []
with psycopg.connect(os.environ["PG_DSN"]) as pg, GraphDatabase.driver(
    os.environ["NEO_URI"], auth=(os.environ["NEO_USER"], os.environ["NEO_PASSWORD"])
) as driver:
    if pg.execute("SELECT count(*) FROM transactions").fetchone()[0] != 100000:
        raise RuntimeError("Expected the final 100,000-transaction benchmark dataset.")
    pg.rollback()
    with driver.session(database=os.getenv("NEO_DATABASE", "neo4j")) as neo:
        if neo.run("MATCH ()-[r:TRANSFER]->() RETURN count(r) AS n").single()["n"] != 100000:
            raise RuntimeError("Expected the final 100,000-transaction benchmark dataset.")
        for name, sql, cypher in tests:
            try:
                row = pg.execute(sql).fetchone()
                status, code = ("Accepted", "") if row else ("No row", "")
            except psycopg.IntegrityError as exc:
                status, code = "Rejected by constraint", exc.sqlstate
            except psycopg.Error as exc:
                status, code = "Unexpected error", str(exc)
            finally:
                pg.rollback()
            records.append((name, "PostgreSQL", status, code))

            tx = neo.begin_transaction()
            try:
                row = tx.run(cypher).single()
                status, code = ("Accepted", "") if row else ("No row", "")
            except Neo4jError as exc:
                code = exc.code or str(exc)
                status = "Rejected by constraint" if "Constraint" in code else "Unexpected error"
            finally:
                tx.rollback()
            records.append((name, "Neo4j", status, code))

        assert pg.execute("SELECT count(*) FROM transactions").fetchone()[0] == 100000
        assert neo.run("MATCH ()-[r:TRANSFER]->() RETURN count(r) AS n").single()["n"] == 100000

out = Path("results") / "integrity_tests.csv"
with out.open("w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["test", "engine", "outcome", "error_code"])
    w.writerows(records)
for name, engine, status, code in records:
    print(f"{name:28} {engine:12} {status}")
print(f"Saved: {out}")
