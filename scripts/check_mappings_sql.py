"""Check the mapping schema as Postgres tables, and the release into OHDSI's source_to_concept_map.

Usage: python scripts/check_mappings_sql.py [DATABASE_URL]

DATABASE_URL is a SQLAlchemy URL for a Postgres server; it defaults to the
MAPPINGS_DATABASE_URL environment variable. Needs psycopg2 (psycopg2-binary).
The script downloads OHDSI's OMOP CDM 5.4 Postgres DDL from CommonDataModel tag
v5.4.3 and checks it against a pinned SHA-256; set OHDSI_CDM_DDL to a local copy
of that file to skip the download.

Covers schema/mappings.yaml and sql/release_source_to_concept_map.sql. The tables
go in two scratch Postgres schemas, dropped at the end:

  rddc_mappings_check      the LinkML SQL generator's Postgres DDL for the mapping
                           schema (what `gen-sqltables --dialect postgresql
                           schema/mappings.yaml` prints)
  rddc_mappings_check_cdm  source_to_concept_map from OHDSI's DDL. OHDSI keeps its
                           foreign keys to CONCEPT and VOCABULARY in a separate file,
                           which is not applied: no Athena vocabularies are loaded,
                           so concept ids are not checked against Athena.

The checks:

  1. The release query copies each slot into the column its releasedAs annotation
     names, writes every column of OHDSI's table, and lists the columns in the same
     order in its INSERT and its SELECT. A slot released into a varchar(N) column
     has the pattern ^.{1,N}$, so the schema's length limits are OHDSI's.
  2. Each example mapping set in examples/mappings is written through LinkML's SQL
     store, read back and compared with the example; then the release must load it
     into source_to_concept_map.
  3. Releasing tests/mappings/release_cases.yaml gives exactly the rows in
     tests/mappings/release_cases.expected.tsv.
  4. Postgres rejects mapping records the generated DDL is meant to keep out: an
     unknown enum value, a missing required column, a duplicate record id and a
     replacedBy that names no record.
  5. The release fails, rather than dropping the record, for a released record
     OHDSI's table cannot hold: no validFrom, or a code or vocabulary id longer
     than OHDSI's column.

The generated DDL does not carry the schema's rules or confidence's 0 to 1 range;
`make mappings` checks those. Exits non-zero, listing each failure, if any check fails.
"""

import csv
import glob
import hashlib
import importlib.util
import logging
import os
import re
import sys
import urllib.request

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
RELEASE_SQL = os.path.join(ROOT, "sql/release_source_to_concept_map.sql")
CASES = os.path.join(ROOT, "tests/mappings/release_cases.yaml")
EXPECTED = os.path.join(ROOT, "tests/mappings/release_cases.expected.tsv")

OHDSI_DDL_URL = (
    "https://raw.githubusercontent.com/OHDSI/CommonDataModel/v5.4.3/"
    "inst/ddl/5.4/postgresql/OMOPCDM_postgresql_5.4_ddl.sql"
)
OHDSI_DDL_SHA256 = "c340fc1723cc71c411aa7d5d67844882ec720bed1135eca2b8a9029d0a3ef854"

# Scratch Postgres schemas (namespaces), dropped and recreated before each check.
MAPPING_DB = "rddc_mappings_check"
CDM_DB = "rddc_mappings_check_cdm"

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

# A record the release writes; each case below changes one thing OHDSI's table cannot hold.
RELEASED_RECORD = VALID_RECORD | {
    "status": "APPROVED",
    "targetConceptId": 377252,
    "athenaRelease": "v5.0 29-AUG-26",
    "validFrom": "2027-01-01",
}

RELEASE_FAILS = [
    ("an approved OMOP record with no validFrom", {"validFrom": None}),
    ("a source code longer than 50 characters", {"sourceCode": "x" * 51}),
    ("a source vocabulary id longer than 20 characters", {"sourceVocabulary": "X" * 21}),
    ("a target vocabulary id longer than 20 characters", {"targetVocabulary": "X" * 21}),
    ("a source label longer than 255 characters", {"sourceLabel": "x" * 256}),
]


def ohdsi_table_ddl():
    """OHDSI's CREATE TABLE statement for source_to_concept_map, from the pinned DDL file."""
    path = os.environ.get("OHDSI_CDM_DDL")
    if path:
        with open(path, "rb") as f:
            data = f.read()
    else:
        with urllib.request.urlopen(OHDSI_DDL_URL, timeout=60) as response:
            data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != OHDSI_DDL_SHA256:
        sys.exit(f"OHDSI CDM DDL {path or OHDSI_DDL_URL} has SHA-256 {digest}, expected {OHDSI_DDL_SHA256}")
    match = re.search(
        r"CREATE TABLE @cdmDatabaseSchema\.source_to_concept_map \((.*?)\);", data.decode("utf-8"), re.S
    )
    if not match:
        sys.exit("OHDSI CDM DDL has no CREATE TABLE for source_to_concept_map")
    columns = re.findall(r"^\s*(\w+)\s", match.group(1), re.M)
    return match.group(0), columns


def render(sql):
    return sql.replace("@cdmDatabaseSchema", CDM_DB).replace("@mappingDatabaseSchema", MAPPING_DB)


def check_release_query(release_sql, table_ddl, ohdsi_columns, sv):
    """Check 1: the query against OHDSI's columns and the schema's releasedAs annotations."""
    failures = []
    insert = re.search(r"INSERT INTO \S+ \((.*?)\)\s*SELECT", release_sql, re.S)
    select = re.search(r"\bSELECT\b(.*?)\bFROM\b", release_sql, re.S)
    if not insert or not select:
        return ["sql/release_source_to_concept_map.sql: no INSERT ... SELECT ... FROM found"]
    inserted = re.findall(r"\w+", insert.group(1))
    # One output column per line, ending "AS <column>"; the slots it reads are r."<slot>" or r.<slot>.
    selected, slots_by_column = [], {}
    for line in select.group(1).strip().splitlines():
        alias = re.search(r"\bAS (\w+),?\s*$", line)
        if not alias:
            failures.append(f"release query: SELECT line without a trailing AS <column>: {line.strip()}")
            continue
        selected.append(alias.group(1))
        slots_by_column[alias.group(1)] = set(re.findall(r'\br\."?(\w+)"?', line))
    if sorted(inserted) != sorted(ohdsi_columns):
        failures.append(f"release query writes {inserted}; OHDSI's source_to_concept_map has {ohdsi_columns}")
    if inserted != selected:
        failures.append(f"release query: INSERT lists {inserted} but SELECT gives {selected}")
    varchar_lengths = dict(re.findall(r"^\s*(\w+)\s+varchar\((\d+)\)", table_ddl, re.M))
    for slot in sv.class_induced_slots("MappingRecord"):
        released_as = getattr(slot.annotations, "releasedAs", None)
        if released_as is None:
            continue
        table, _, column = released_as.value.partition(".")
        if table != "source_to_concept_map" or column not in ohdsi_columns:
            failures.append(f"{slot.name}: releasedAs {released_as.value} is not a source_to_concept_map column")
        elif slot.name not in slots_by_column.get(column, set()):
            failures.append(f"{slot.name}: releasedAs {released_as.value}, but the release query does not copy it there")
        if column in varchar_lengths and slot.pattern != f"^.{{1,{varchar_lengths[column]}}}$":
            failures.append(
                f"{slot.name}: pattern {slot.pattern!r}, but {column} is varchar({varchar_lengths[column]}); "
                f"expected '^.{{1,{varchar_lengths[column]}}}$'"
            )
    return failures


def reset(admin, mapping_ddl, table_ddl):
    """Drop and recreate both scratch schemas and their tables."""
    with admin.begin() as con:
        for name in (MAPPING_DB, CDM_DB):
            con.execute(text(f"DROP SCHEMA IF EXISTS {name} CASCADE"))
            con.execute(text(f"CREATE SCHEMA {name}"))
        con.exec_driver_sql(render(table_ddl))
        con.execute(text(f"SET LOCAL search_path TO {MAPPING_DB}"))
        con.exec_driver_sql(mapping_ddl)


def insert_record(engine, record):
    record = {k: v for k, v in record.items() if v is not None}
    columns = ", ".join(f'"{k}"' for k in record)
    values = ", ".join(f":{k}" for k in record)
    with engine.begin() as con:
        con.execute(text(f'INSERT INTO "MappingRecord" ({columns}) VALUES ({values})'), record)


def release(engine, release_sql, ohdsi_columns):
    """Run the release query; return the rows of source_to_concept_map as sorted string tuples."""
    with engine.begin() as con:
        con.exec_driver_sql(render(release_sql))
        rows = con.execute(text(f"SELECT {', '.join(ohdsi_columns)} FROM {CDM_DB}.source_to_concept_map"))
        return sorted(tuple("" if v is None else str(v) for v in row) for row in rows)


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("MAPPINGS_DATABASE_URL")
    if not url:
        sys.exit(__doc__)
    if importlib.util.find_spec("psycopg2") is None:
        sys.exit("psycopg2 is not installed: pip install psycopg2-binary")
    # Python code generation warns that the schema has no file path; it does not matter here.
    logging.getLogger().setLevel(logging.ERROR)

    sv = SchemaView(SCHEMA)
    mapping_ddl = SQLTableGenerator(SCHEMA, dialect="postgresql").generate_ddl()
    table_ddl, ohdsi_columns = ohdsi_table_ddl()
    with open(RELEASE_SQL, encoding="utf-8") as f:
        release_sql = f.read()

    failures = check_release_query(release_sql, table_ddl, ohdsi_columns, sv)
    if not failures:
        print("ok  release query and length limits match OHDSI's columns and the releasedAs annotations")

    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": f"-csearch_path={MAPPING_DB}"})
    store = SQLStore(sv.schema, use_memory=True)
    store.engine = engine
    native = store.compile_native()

    def write_and_release(path):
        """Write a mapping set, read it back, release it; return the released rows or None."""
        name = os.path.relpath(path, ROOT)
        reset(admin, mapping_ddl, table_ddl)
        original = yaml_loader.load(path, target_class=native.MappingSet)
        try:
            store.dump(original)
            loaded = store.load_all(native.MappingSet)
        except SQLAlchemyError as e:
            failures.append(f"{name}: could not write and read back the mapping set: {e.orig or e}")
            return None
        if len(loaded) != 1 or json_dumper.to_dict(loaded[0]) != json_dumper.to_dict(original):
            failures.append(f"{name}: the mapping set read back from Postgres differs from the file")
            return None
        try:
            rows = release(engine, release_sql, ohdsi_columns)
        except SQLAlchemyError as e:
            failures.append(f"{name}: the release into source_to_concept_map failed: {e.orig or e}")
            return None
        print(f"ok  {name}: {len(original.mappings)} records written and read back, {len(rows)} released")
        return rows

    examples = sorted(glob.glob(EXAMPLES))
    if not examples:
        failures.append(f"no example mapping sets match {EXAMPLES}")
    try:
        for path in examples:
            write_and_release(path)

        rows = write_and_release(CASES)
        if rows is not None:
            with open(EXPECTED, encoding="utf-8", newline="") as f:
                reader = csv.reader(f, delimiter="\t")
                header = next(reader)
                expected = sorted(tuple(row) for row in reader)
            if header != ohdsi_columns:
                failures.append(f"{os.path.relpath(EXPECTED, ROOT)}: header {header}, expected {ohdsi_columns}")
            elif rows != expected:
                for row in sorted(set(expected) - set(rows)):
                    failures.append(f"release cases: missing row {row}")
                for row in sorted(set(rows) - set(expected)):
                    failures.append(f"release cases: unexpected row {row}")
            else:
                print(f"ok  release cases give the {len(rows)} expected rows")

        reset(admin, mapping_ddl, table_ddl)
        insert_record(engine, VALID_RECORD | {"id": "check-0000"})
        for label, change in REJECTED:
            try:
                insert_record(engine, VALID_RECORD | change)
            except (IntegrityError, DataError, ProgrammingError):
                print(f"ok  Postgres rejects {label}")
            else:
                failures.append(f"Postgres accepted {label}")

        for label, change in RELEASE_FAILS:
            reset(admin, mapping_ddl, table_ddl)
            insert_record(engine, RELEASED_RECORD | change)
            try:
                release(engine, release_sql, ohdsi_columns)
            except (IntegrityError, DataError):
                print(f"ok  the release fails for {label}")
            except SQLAlchemyError as e:
                failures.append(f"the release failed for {label}, but not on OHDSI's constraints: {e.orig or e}")
            else:
                failures.append(f"the release did not fail for {label}")
    finally:
        with admin.begin() as con:
            for name in (MAPPING_DB, CDM_DB):
                con.execute(text(f"DROP SCHEMA IF EXISTS {name} CASCADE"))

    for failure in failures:
        print(f"FAIL {failure}", file=sys.stderr)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
