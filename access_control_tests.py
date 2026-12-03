"""Local SEG2102 access-control experiment; temporary users and rolled-back writes."""
import csv
import os
import secrets
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from neo4j import GraphDatabase
from neo4j.exceptions import Neo4jError

DSN = os.environ['PG_DSN']
URI = os.environ['NEO_URI']
NEO_AUTH = (os.environ['NEO_USER'], os.environ['NEO_PASSWORD'])
DB = os.getenv('NEO_DATABASE', 'neo4j')
# Do not create accounts on any other database.
info = conninfo_to_dict(DSN)
if info.get('host') not in ('localhost', '127.0.0.1') or info.get('dbname') != 'seg2102' or URI not in ('bolt://localhost:7687', 'bolt://127.0.0.1:7687') or DB != 'neo4j':
    raise RuntimeError('Use the dedicated local SEG2102 databases only.')
user = 'seg2102_test_' + secrets.token_hex(5)
password = secrets.token_urlsafe(24)
results = []

def record(engine, test, outcome, code=''):
    results.append((engine, test, outcome, code))
    print(f'{engine:12} {test:35} {outcome} {code}')

def pg_test(conn, name, query):
    try:
        value = conn.execute(query).fetchone()
        record('PostgreSQL', name, 'Allowed' if value else 'No row')
    except psycopg.Error as exc:
        record('PostgreSQL', name, 'Denied' if exc.sqlstate == '42501' else 'Unexpected error', exc.sqlstate or '')
    finally:
        conn.rollback()

def neo_test(driver, name, query):
    with driver.session(database=DB) as session:
        tx = session.begin_transaction()
        try:
            value = tx.run(query).single()
            record('Neo4j', name, 'Allowed' if value else 'No row')
        except Neo4jError as exc:
            code = exc.code or ''
            record('Neo4j', name, 'Denied' if 'Forbidden' in code or 'Unauthorized' in code else 'Unexpected error', code)
        finally:
            tx.rollback()

with psycopg.connect(DSN, autocommit=True) as admin, GraphDatabase.driver(URI, auth=NEO_AUTH) as neo_admin:
    with neo_admin.session(database=DB) as session:
        count = session.run('MATCH ()-[r:TRANSFER]->() RETURN count(r) AS n').single()['n']
        edition = session.run('CALL dbms.components() YIELD edition RETURN edition').single()['edition']
    if count != 100000 or admin.execute('SELECT count(*) FROM transactions').fetchone()[0] != 100000:
        raise RuntimeError('Expected the final 100,000 transaction dataset in both systems.')
    print('Neo4j edition:', edition)
    if edition.lower() != 'community':
        raise RuntimeError('This test is designed for Neo4j Community Edition.')
    ident = sql.Identifier(user)
    # PostgreSQL: create a genuinely restricted login and test real permissions.
    admin.execute(sql.SQL('CREATE ROLE {} LOGIN PASSWORD {}').format(ident, sql.Literal(password)))
    try:
        admin.execute(sql.SQL('GRANT CONNECT ON DATABASE seg2102 TO {}').format(ident))
        admin.execute(sql.SQL('GRANT USAGE ON SCHEMA public TO {}').format(ident))
        admin.execute(sql.SQL('GRANT SELECT ON public.transactions TO {}').format(ident))
        with psycopg.connect(DSN, user=user, password=password) as reader:
            record('PostgreSQL', 'Valid credentials', 'Allowed')
            pg_test(reader, 'Reader SELECT', 'SELECT id FROM public.transactions WHERE id=1')
            pg_test(reader, 'Reader UPDATE', 'UPDATE public.transactions SET amount_cents=amount_cents WHERE id=1 RETURNING id')
            pg_test(reader, 'Reader DELETE', 'DELETE FROM public.transactions WHERE id=1 RETURNING id')
        try:
            with psycopg.connect(DSN, user=user, password=password+'wrong', connect_timeout=5):
                record('PostgreSQL', 'Invalid credentials', 'Allowed')
        except psycopg.OperationalError as exc:
            msg = str(exc).lower()
            record('PostgreSQL', 'Invalid credentials', 'Denied' if 'password authentication failed' in msg or exc.sqlstate == '28P01' else 'Unexpected error', exc.sqlstate or ('password authentication failed' if 'password authentication failed' in msg else 'connection error'))
        with psycopg.connect(DSN) as writer:
            pg_test(writer, 'Admin UPDATE (control)', 'UPDATE public.transactions SET amount_cents=amount_cents WHERE id=1 RETURNING id')
    finally:
        admin.execute(sql.SQL('DROP OWNED BY {}').format(ident))
        admin.execute(sql.SQL('DROP ROLE {}').format(ident))

    # Neo4j: attempt a reader role assignment; test actual privileges, not assumptions.
    with neo_admin.session(database='system') as system:
        system.run(f'CREATE USER `{user}` SET PASSWORD $pw CHANGE NOT REQUIRED', pw=password).consume()
        try:
            try:
                system.run(f'GRANT ROLE reader TO `{user}`').consume()
                record('Neo4j', 'Assign reader role', 'Allowed')
            except Neo4jError as exc:
                record('Neo4j', 'Assign reader role', 'Rejected', exc.code or '')
            with GraphDatabase.driver(URI, auth=(user,password)) as reader:
                reader.verify_connectivity()
                record('Neo4j', 'Valid credentials', 'Allowed')
                neo_test(reader, 'Test user READ', 'MATCH ()-[r:TRANSFER {id:1}]->() RETURN r.id AS id')
                neo_test(reader, 'Test user UPDATE', 'MATCH ()-[r:TRANSFER {id:1}]->() SET r.amount_cents=r.amount_cents RETURN r.id AS id')
                neo_test(reader, 'Test user DELETE', 'MATCH ()-[r:TRANSFER {id:1}]->() WITH r,r.id AS id DELETE r RETURN id')
            try:
                with GraphDatabase.driver(URI, auth=(user,password+'wrong')) as wrong:
                    wrong.verify_connectivity()
                    record('Neo4j', 'Invalid credentials', 'Allowed')
            except Neo4jError as exc:
                code = exc.code or ''
                record('Neo4j', 'Invalid credentials', 'Denied' if 'Unauthorized' in code else 'Unexpected error', code)
            neo_test(neo_admin, 'Admin UPDATE (control)', 'MATCH ()-[r:TRANSFER {id:1}]->() SET r.amount_cents=r.amount_cents RETURN r.id AS id')
        finally:
            system.run(f'DROP USER `{user}`').consume()
    # Check that the rolled-back operations preserved the benchmark data.
    assert admin.execute('SELECT count(*) FROM transactions').fetchone()[0] == 100000
    with neo_admin.session(database=DB) as session:
        assert session.run('MATCH ()-[r:TRANSFER]->() RETURN count(r) AS n').single()['n'] == 100000

out = Path('results/access_control_tests.csv')
out.parent.mkdir(exist_ok=True)
with out.open('w', newline='') as f:
    writer = csv.writer(f)
    writer.writerow(['engine','test','outcome','error_code'])
    writer.writerows(results)
print('Temporary users removed; transaction counts unchanged.')
print('Saved:', out)
