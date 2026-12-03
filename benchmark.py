"""Disposable local database benchmark. Never use a production database."""
import argparse, csv, json, os, platform, random, statistics, time
from collections import defaultdict
from pathlib import Path

SEED=2102
SIZES=(10000,50000,100000)

def generate(n):
    rng=random.Random(SEED); accounts=max(1000,n//20)
    rows=[(1,0,1,10,100),(2,1,2,20,100),(3,2,3,30,100),(4,0,4,1440,100)]
    for i in range(5,n+1):
        a=rng.randrange(accounts); b=rng.randrange(accounts-1); b+=b>=a
        rows.append((i,a,b,rng.randrange(43200),rng.randint(1,100000)))
    return accounts,rows

def oracle(rows,start,lo,hi,depth):
    adj=defaultdict(list)
    for tid,a,b,ts,_ in rows:
        if lo<=ts<hi: adj[a].append((tid,b))
    paths=[(start,())]
    for _ in range(depth):
        paths=[(b,p+(tid,)) for a,p in paths for tid,b in adj[a] if tid not in p]
    return sorted(p for _,p in paths)

def sql(depth,early):
    pred=' AND t.ts >= %(lo)s AND t.ts < %(hi)s' if early else ''
    late='' if early else ' AND NOT EXISTS (SELECT 1 FROM unnest(w.times) AS x(v) WHERE v < %(lo)s OR v >= %(hi)s)'
    return f'''WITH RECURSIVE w(last_id,ids,times,d) AS (
      SELECT t.dst,ARRAY[t.id],ARRAY[t.ts],1 FROM transactions t WHERE t.src=%(start)s{pred}
      UNION ALL SELECT t.dst,w.ids||t.id,w.times||t.ts,w.d+1 FROM w
      JOIN transactions t ON t.src=w.last_id WHERE w.d < {depth} AND NOT (t.id=ANY(w.ids)){pred})
      SELECT ids FROM w WHERE d={depth}{late} ORDER BY ids'''

def cypher(depth,early):
    # Use same fixed hop count, with inline predicates vs a path-wide predicate.
    pattern='(a:Account {id:$start})'
    for i in range(1,depth+1):
        pred=f' WHERE r{i}.ts >= $lo AND r{i}.ts < $hi' if early else ''
        pattern+=f'-[r{i}:TRANSFER{pred}]->(:Account)'
    late='' if early else ' WHERE all(r IN relationships(p) WHERE r.ts >= $lo AND r.ts < $hi)'
    return f'MATCH p={pattern}{late} RETURN [r IN relationships(p) | r.id] AS ids ORDER BY ids'

def self_test():
    _,r=generate(1000); assert (1,2,3) in oracle(r,0,0,60,3)
    assert (4,) not in oracle(r,0,0,1440,1)
    assert (4,) in oracle(r,0,1440,1441,1)
    print('Python reference checks passed. Database engines not tested by this command.')

def run(out,repeats):
    import psycopg
    from neo4j import GraphDatabase
    out.mkdir(parents=True,exist_ok=True)
    pg=psycopg.connect(os.environ['PG_DSN'],autocommit=True)
    driver=GraphDatabase.driver(os.getenv('NEO_URI','bolt://localhost:7687'),auth=(os.getenv('NEO_USER','neo4j'),os.environ['NEO_PASSWORD']))
    neo_db=os.getenv('NEO_DATABASE','neo4j')
    def neo(q,**params):
        with driver.session(database=neo_db) as s: return [dict(x) for x in s.run(q,**params)]
    meta={'seed':SEED,'platform':platform.platform(),'python':platform.python_version(),'postgresql':pg.execute('SELECT version()').fetchone()[0], 'neo4j':neo('CALL dbms.components() YIELD name, versions, edition RETURN name, versions, edition'),'repeats':repeats}
    (out/'environment.json').write_text(json.dumps(meta,indent=2))
    fields=['size','depth','window_minutes','seed_account','engine','method','repeat','latency_ms','rows','correct']
    with (out/'runs.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        for n in SIZES:
            a,rows=generate(n)
            with (out/f'transactions_{n}.csv').open('w',newline='') as df:
                w=csv.writer(df);w.writerow(['id','src','dst','ts','amount_cents']);w.writerows(rows)
            # Dedicated benchmark DB only; all records from previous scale are deleted.
            pg.execute('DROP TABLE IF EXISTS transactions, accounts CASCADE')
            pg.execute('CREATE TABLE accounts(id bigint PRIMARY KEY)')
            pg.execute('CREATE TABLE transactions(id bigint PRIMARY KEY, src bigint NOT NULL REFERENCES accounts(id), dst bigint NOT NULL REFERENCES accounts(id), ts integer NOT NULL CHECK(ts>=0), amount_cents bigint NOT NULL CHECK(amount_cents>0), CHECK(src<>dst))')
            with pg.cursor() as c:
                with c.copy('COPY accounts(id) FROM STDIN') as cp:
                    for i in range(a): cp.write_row((i,))
                with c.copy('COPY transactions FROM STDIN') as cp:
                    for r in rows: cp.write_row(r)
            pg.execute('CREATE INDEX tx_src_ts ON transactions(src,ts)'); pg.execute('ANALYZE transactions')
            neo('MATCH (n) DETACH DELETE n')
            neo('CREATE CONSTRAINT account_id IF NOT EXISTS FOR (a:Account) REQUIRE a.id IS UNIQUE')
            neo('CREATE CONSTRAINT transfer_id IF NOT EXISTS FOR ()-[r:TRANSFER]-() REQUIRE r.id IS UNIQUE')
            neo('UNWIND $ids AS id CREATE (:Account {id:id})',ids=list(range(a)))
            for start in range(0,n,2000):
                batch=[dict(zip(['id','src','dst','ts','amount_cents'],r)) for r in rows[start:start+2000]]
                neo('UNWIND $batch AS x MATCH (a:Account {id:x.src}),(b:Account {id:x.dst}) CREATE (a)-[:TRANSFER {id:x.id,ts:x.ts,amount_cents:x.amount_cents}]->(b)',batch=batch)
            neo('CALL db.awaitIndexes(300)')
            assert pg.execute('SELECT count(*) FROM transactions').fetchone()[0]==n
            assert neo('MATCH ()-[r:TRANSFER]->() RETURN count(r) AS n')[0]['n']==n
            # Five deterministic seed accounts; two windows; exactly 1–3 edges.
            seeds=[0,*random.Random(SEED+n).sample(range(1,a),4)]
            configs=[(d,window,s) for d in (1,2,3) for window in (1440,10080) for s in seeds]
            random.Random(SEED+n).shuffle(configs)
            for depth,window,seed in configs:
                params={'start':seed,'lo':0,'hi':window};expected=oracle(rows,seed,0,window,depth)
                variants=[(e,m) for e in ('postgresql','neo4j') for m in ('late','early')]
                def execute(e,m):
                    if e=='postgresql': return [tuple(r[0]) for r in pg.execute(sql(depth,m=='early'),params).fetchall()]
                    return [tuple(r['ids']) for r in neo(cypher(depth,m=='early'),**params)]
                for e,m in variants:
                    execute(e,m)  # one warm-up, excluded
                for rep in range(repeats):
                    random.Random(SEED+n+rep+seed+depth+window).shuffle(variants)
                    for e,m in variants:
                        start=time.perf_counter_ns(); actual=execute(e,m); elapsed=(time.perf_counter_ns()-start)/1e6
                        correct=sorted(actual)==expected
                        writer.writerow(dict(size=n,depth=depth,window_minutes=window,seed_account=seed,engine=e,method=m,repeat=rep,latency_ms=elapsed,rows=len(actual),correct=correct));f.flush()
                        if not correct: raise RuntimeError(f'Mismatch: {n} {depth} {window} {seed} {e} {m}')
            # Logical PostgreSQL relation size; graph store must be measured separately from actual store files.
            (out/f'postgresql_size_{n}.txt').write_text(str(pg.execute("SELECT pg_total_relation_size('accounts')+pg_total_relation_size('transactions')").fetchone()[0]))
    driver.close(); pg.close()

def summarize(out):
    import pandas as pd
    import matplotlib.pyplot as plt
    df=pd.read_csv(out/'runs.csv'); assert df.correct.astype(str).str.lower().eq('true').all()
    keys=['size','depth','window_minutes','engine','method']
    s=df.groupby(keys).latency_ms.agg(n='count',median_ms='median',mean_ms='mean',p95_ms=lambda x:x.quantile(.95),total_ms='sum').reset_index()
    s['sequential_qps']=1000*s.n/s.total_ms
    s.to_csv(out/'summary.csv',index=False)
    for window in sorted(s.window_minutes.unique()):
        for depth in (1,2,3):
            sub=s[(s.window_minutes==window)&(s.depth==depth)]
            fig,ax=plt.subplots(figsize=(6,4))
            for (e,m),g in sub.groupby(['engine','method']): ax.plot(g['size'],g['median_ms'],marker='o',label=f'{e} / {m}')
            ax.set(xlabel='Transactions',ylabel='Median end-to-end latency (ms)',title=f'{depth} hop(s), {window} minutes');ax.legend();fig.tight_layout();fig.savefig(out/f'latency_{depth}_{window}.png',dpi=200);plt.close(fig)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['self-test','run','summarize']);p.add_argument('--out',type=Path,default=Path('results'));p.add_argument('--repeats',type=int,default=10);p.add_argument('--allow-reset',action='store_true',help='Confirm both databases are disposable');a=p.parse_args()
    if a.action=='self-test': self_test()
    elif a.action=='run':
        if not a.allow_reset: p.error('Run deletes existing benchmark data. Confirm disposable databases with --allow-reset.')
        run(a.out,a.repeats)
    else: summarize(a.out)
