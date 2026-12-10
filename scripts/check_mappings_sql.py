"""Check that the mapping schema works as a Postgres database.

Usage: python scripts/check_mappings_sql.py [DATABASE_URL]

DATABASE_URL is a SQLAlchemy URL for a Postgres server; it defaults to the
MAPPINGS_DATABASE_URL environment variable. Needs psycopg2 (psycopg2-binary).

Covers schema/mappings.yaml only. For each example mapping set in
examples/mappings, the script creates the tables from the LinkML SQL generator's
Postgres DDL (what `gen-sqltables --dialect postgresql schema/mappings.yaml`
prints) in a scratch Postgres schema, writes the set through LinkML's SQL store,
reads it back and checks it matches the example. It then checks that Postgres
rejects rows the DDL is meant to keep out: an unknown enum value, a missing
required column, a duplicate record id and a replacedBy that names no record.

The DDL does not carry the schema's rules or confidence's 0 to 1 range, so those
are checked only by `make mappings`, not here. The scratch schema is dropped at
the end. Exits non-zero, listing each failure, if any check fails.
"""

import glob
import importlib.util
import os
import sys

from linkml.generators.sqltablegen import SQLTableGenerator
from linkml.utils.sqlutils import SQLStore
from linkml_runtime.dumpers import json_dumper
from linkml_runtime.loaders import yaml_loader
from linkml_runtime.utils.schemaview import SchemaView
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DataError, IntegrityError, ProgrammingError, SQLAlchemyError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "schema/mappings.yaml")
EXAMPLES = os.path.join(ROOT, "examples/mappings/*.yaml")
# Postgres schema (namespace) the tables are created in; dropped and recreated for each example.
SCRATCH = "rddc_mappings_check"

# A record with every required column; each rejection case changes one thing.
VALID_RECORD = {
    "id": "check-0001",
    "sourceCode": "nf1_dx",
    "sourceVocabulary": "NFDP_DIAGNOSIS",
    "predicate": "skos:exactMatch",
    "targetCode": "92824003",
    "targetVocabulary": "SNOMED",
    "justification": "semapv:ManualMappingCuration",
    "status": "CANDIDATE",
}

REJECTED = [
    ("an unknown status", {"status": "DRAFT"}),
    ("an unknown predicate", {"predicate": "skos:sameAs"}),
    ("a missing sourceCode", {"sourceCode": None}),
    ("a missing justification", {"justification": None}),
    ("a duplicate record id", {"id": "check-0000"}),
    ("a replacedBy that names no record", {"id": "check-0002", "replacedBy": "no-such-record"}),
]


def reset(admin, ddl):
    """Drop and recreate the scratch schema, then create the tables in it."""
    with admin.begin() as con:
        con.execute(text(f"DROP SCHEMA IF EXISTS {SCRATCH} CASCADE"))
        con.execute(text(f"CREATE SCHEMA {SCRATCH}"))
        con.execute(text(f"SET LOCAL search_path TO {SCRATCH}"))
        con.exec_driver_sql(ddl)


def insert_record(engine, record):
    columns = ", ".join(f'"{k}"' for k in record)
    values = ", ".join(f":{k}" for k in record)
    with engine.begin() as con:
        con.execute(text(f'INSERT INTO "MappingRecord" ({columns}) VALUES ({values})'), record)


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MAPPINGS_DATABASE_URL")
    if not url:
        sys.exit(__doc__)
    if importlib.util.find_spec("psycopg2") is None:
        sys.exit("psycopg2 is not installed: pip install psycopg2-binary")

    ddl = SQLTableGenerator(SCHEMA, dialect="postgresql").generate_ddl()
    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": f"-csearch_path={SCRATCH}"})
    store = SQLStore(SchemaView(SCHEMA).schema, use_memory=True)
    store.engine = engine
    native = store.compile_native()
    failures = []

    examples = sorted(glob.glob(EXAMPLES))
    if not examples:
        failures.append(f"no example mapping sets match {EXAMPLES}")
    try:
        for path in examples:
            name = os.path.relpath(path, ROOT)
            reset(admin, ddl)
            original = yaml_loader.load(path, target_class=native.MappingSet)
            try:
                store.dump(original)
                loaded = store.load_all(native.MappingSet)
            except SQLAlchemyError as e:
                failures.append(f"{name}: could not write and read back the mapping set: {e.orig or e}")
                continue
            if len(loaded) != 1:
                failures.append(f"{name}: read back {len(loaded)} mapping sets, expected 1")
            elif json_dumper.to_dict(loaded[0]) != json_dumper.to_dict(original):
                failures.append(f"{name}: the mapping set read back from Postgres differs from the example")
            else:
                print(f"ok  {name}: {len(original.mappings)} records written and read back")

        reset(admin, ddl)
        insert_record(engine, VALID_RECORD | {"id": "check-0000"})
        for label, change in REJECTED:
            try:
                insert_record(engine, VALID_RECORD | change)
            except (IntegrityError, DataError, ProgrammingError):
                print(f"ok  Postgres rejects {label}")
            else:
                failures.append(f"Postgres accepted {label}")
    finally:
        with admin.begin() as con:
            con.execute(text(f"DROP SCHEMA IF EXISTS {SCRATCH} CASCADE"))

    for failure in failures:
        print(f"FAIL {failure}", file=sys.stderr)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
