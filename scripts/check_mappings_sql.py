"""Check the mapping schema as Postgres tables, its status view, and the release into OHDSI's source_to_concept_map.

Usage: python scripts/check_mappings_sql.py [DATABASE_URL]

DATABASE_URL is a SQLAlchemy URL for a Postgres server; it defaults to the
MAPPINGS_DATABASE_URL environment variable. Needs psycopg2 (psycopg2-binary).
The script downloads OHDSI's OMOP CDM 5.4 Postgres DDL from CommonDataModel tag
v5.4.3 and checks it against a pinned SHA-256; set OHDSI_CDM_DDL to a local copy
of that file to skip the download.

Covers schema/mappings.yaml and the SQL in sql/: mapping_store.sql (immutable
tables), mapping_status.sql (the computed status) and
release_source_to_concept_map.sql. The tables go in two scratch Postgres schemas,
dropped at the end:

  rddc_mappings_check      the LinkML SQL generator's Postgres DDL for the mapping
                           schema (what `gen-sqltables --dialect postgresql
                           schema/mappings.yaml` prints), then mapping_store.sql
                           and mapping_status.sql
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
  3. For tests/mappings/release_cases.yaml, the status view gives each record the
     status and approval date in release_cases.status.tsv, and the release writes
     exactly the rows in release_cases.expected.tsv.
  4. Postgres rejects entries the tables are meant to keep out: an unknown enum
     value, a missing required column, a duplicate id, a reference to no record, a
     second retirement of a record, and a second policy for a tool version on the
     same day.
  5. Records, authors, reviews, retirements and policies cannot be updated, deleted
     or truncated; a mapping set's title can be updated.
  6. The release fails, rather than dropping the record, for a released record
     OHDSI's table cannot hold: a code, vocabulary id or label longer than its
     column, or a retirement of a record that was never approved or is rejected
     (no start date).

The generated DDL does not carry the schema's rules, patterns or ranges;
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
from collections import Counter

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
STORE_SQL = os.path.join(ROOT, "sql/mapping_store.sql")
STATUS_SQL = os.path.join(ROOT, "sql/mapping_status.sql")
RELEASE_SQL = os.path.join(ROOT, "sql/release_source_to_concept_map.sql")
CASES = os.path.join(ROOT, "tests/mappings/release_cases.yaml")
EXPECTED_STATUS = os.path.join(ROOT, "tests/mappings/release_cases.status.tsv")
EXPECTED_ROWS = os.path.join(ROOT, "tests/mappings/release_cases.expected.tsv")

OHDSI_DDL_URL = (
    "https://raw.githubusercontent.com/OHDSI/CommonDataModel/v5.4.3/"
    "inst/ddl/5.4/postgresql/OMOPCDM_postgresql_5.4_ddl.sql"
)
OHDSI_DDL_SHA256 = "c340fc1723cc71c411aa7d5d67844882ec720bed1135eca2b8a9029d0a3ef854"

# Scratch Postgres schemas (namespaces), dropped and recreated before each check.
MAPPING_DB = "rddc_mappings_check"
CDM_DB = "rddc_mappings_check_cdm"

IMMUTABLE_TABLES = ["MappingRecord", "MappingRecord_author", "MappingReview", "MappingRetirement", "AutoApprovalPolicy"]
IMMUTABLE_MESSAGE = "mapping entries are immutable"

# One valid entry of each kind, written by seed(); the cases below add one more that changes one thing.
RECORD = {
    "id": "check-0001",
    "sourceCode": "nf1_dx",
    "sourceVocabulary": "NFDP_DIAGNOSIS",
    "predicate": "skos:exactMatch",
    "targetCode": "92824003",
    "targetVocabulary": "SNOMED",
    "targetConceptId": 377252,
    "athenaRelease": "v5.0 29-AUG-26",
    "justification": "semapv:ManualMappingCuration",
    "mappingDate": "2027-01-05",
}
REVIEW = {"id": "check-review-1", "mapping": "check-0001", "reviewer": "ORCID:0000-0000-0000-0001",
          "decision": "APPROVE", "reviewDate": "2027-01-10"}
REJECTION = REVIEW | {"id": "check-review-2", "reviewer": "ORCID:0000-0000-0000-0002", "decision": "REJECT",
                      "reviewDate": "2027-01-11"}
RETIREMENT = {"id": "check-retirement-1", "mapping": "check-0001", "validTo": "2027-06-30",
              "reason": "TARGET_DEPRECATED", "retiredBy": "ORCID:0000-0000-0000-0001"}
POLICY = {"id": "check-policy-1", "mappingTool": "Netrias model", "mappingToolVersion": "1.4.0",
          "minimumConfidence": 0.95, "validFrom": "2027-01-01", "setBy": "ORCID:0000-0000-0000-0001"}

REJECTED = [
    ("a record with an unknown predicate", "MappingRecord", RECORD | {"id": "check-0002", "predicate": "skos:sameAs"}),
    ("a record without sourceCode", "MappingRecord", RECORD | {"id": "check-0002", "sourceCode": None}),
    ("a record without mappingDate", "MappingRecord", RECORD | {"id": "check-0002", "mappingDate": None}),
    ("a duplicate record id", "MappingRecord", RECORD),
    ("a review of no record", "MappingReview", REVIEW | {"id": "check-review-9", "mapping": "no-such-record"}),
    ("a review with an unknown decision", "MappingReview", REVIEW | {"id": "check-review-9", "decision": "ABSTAIN"}),
    ("a retirement of no record", "MappingRetirement", RETIREMENT | {"id": "check-retirement-9", "mapping": "no-such-record"}),
    ("a retirement replaced by no record", "MappingRetirement",
     RETIREMENT | {"id": "check-retirement-9", "mapping": "check-0001", "replacedBy": "no-such-record"}),
    ("a second retirement of a record", "MappingRetirement", RETIREMENT | {"id": "check-retirement-9"}),
    ("a second policy for a tool version on the same day", "AutoApprovalPolicy", POLICY | {"id": "check-policy-9"}),
]

# (what the case is, slots changed on RECORD, the entries written after it)
APPROVED = [("MappingReview", REVIEW)]
RELEASE_FAILS = [
    ("a source code longer than 50 characters", {"sourceCode": "x" * 51}, APPROVED),
    ("a source vocabulary id longer than 20 characters", {"sourceVocabulary": "X" * 21}, APPROVED),
    ("a target vocabulary id longer than 20 characters", {"targetVocabulary": "X" * 21}, APPROVED),
    ("a source label longer than 255 characters", {"sourceLabel": "x" * 256}, APPROVED),
    ("a retired record that was never approved", {}, [("MappingRetirement", RETIREMENT)]),
    ("a retired record that was rejected", {},
     APPROVED + [("MappingReview", REJECTION), ("MappingRetirement", RETIREMENT)]),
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


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def read_tsv(path):
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.reader(f, delimiter="\t")
        return next(reader), sorted(tuple(row) for row in reader)


def check_release_query(release_sql, table_ddl, ohdsi_columns, sv):
    """Check 1: the query against OHDSI's columns and the schema's releasedAs annotations."""
    failures = []
    insert = re.search(r"INSERT INTO \S+ \((.*?)\)\s*SELECT", release_sql, re.S)
    select = re.search(r"\bSELECT\b(.*?)\bFROM\b", release_sql, re.S)
    if not insert or not select:
        return ["sql/release_source_to_concept_map.sql: no INSERT ... SELECT ... FROM found"]
    inserted = re.findall(r"\w+", insert.group(1))
    # One output column per line, ending "AS <column>". It reads slots of the record
    # (r."<slot>") or of the status view, whose columns carry slot names (s."<slot>").
    selected, slots_by_column = [], {}
    for line in select.group(1).strip().splitlines():
        alias = re.search(r"\bAS (\w+),?\s*$", line)
        if not alias:
            failures.append(f"release query: SELECT line without a trailing AS <column>: {line.strip()}")
            continue
        selected.append(alias.group(1))
        slots_by_column[alias.group(1)] = set(re.findall(r'\b[rs]\."?(\w+)"?', line))
    if sorted(inserted) != sorted(ohdsi_columns):
        failures.append(f"release query writes {inserted}; OHDSI's source_to_concept_map has {ohdsi_columns}")
    if inserted != selected:
        failures.append(f"release query: INSERT lists {inserted} but SELECT gives {selected}")
    varchar_lengths = dict(re.findall(r"^\s*(\w+)\s+varchar\((\d+)\)", table_ddl, re.M))
    for class_name in sv.all_classes():
        for slot in sv.class_induced_slots(class_name):
            released_as = getattr(slot.annotations, "releasedAs", None)
            if released_as is None:
                continue
            name = f"{class_name}.{slot.name}"
            table, _, column = released_as.value.partition(".")
            if table != "source_to_concept_map" or column not in ohdsi_columns:
                failures.append(f"{name}: releasedAs {released_as.value} is not a source_to_concept_map column")
            elif slot.name not in slots_by_column.get(column, set()):
                failures.append(f"{name}: releasedAs {released_as.value}, but the release query does not copy it there")
            if column in varchar_lengths and slot.pattern != f"^.{{1,{varchar_lengths[column]}}}$":
                failures.append(
                    f"{name}: pattern {slot.pattern!r}, but {column} is varchar({varchar_lengths[column]}); "
                    f"expected '^.{{1,{varchar_lengths[column]}}}$'"
                )
    return failures


def reset(admin, mapping_sql, table_ddl):
    """Drop and recreate both scratch schemas, with the mapping tables, store rules and status view."""
    with admin.begin() as con:
        for name in (MAPPING_DB, CDM_DB):
            con.execute(text(f"DROP SCHEMA IF EXISTS {name} CASCADE"))
            con.execute(text(f"CREATE SCHEMA {name}"))
        con.exec_driver_sql(render(table_ddl))
        con.execute(text(f"SET LOCAL search_path TO {MAPPING_DB}"))
        # Through the driver's cursor without parameters, so a % in the SQL (the
        # immutability trigger's message) is not read as a parameter marker.
        cursor = con.connection.cursor()
        for sql in mapping_sql:
            cursor.execute(sql)


def insert(engine, table, row):
    row = {k: v for k, v in row.items() if v is not None}
    columns = ", ".join(f'"{k}"' for k in row)
    values = ", ".join(f":{k}" for k in row)
    with engine.begin() as con:
        con.execute(text(f'INSERT INTO "{table}" ({columns}) VALUES ({values})'), row)


def seed(engine):
    insert(engine, "MappingSet", {"mappingSetId": "https://example.org/check", "title": "Check"})
    insert(engine, "MappingRecord", RECORD)
    insert(engine, "MappingRecord_author", {"MappingRecord_id": "check-0001", "author": "ORCID:0000-0000-0000-0009"})
    insert(engine, "MappingReview", REVIEW)
    insert(engine, "MappingRetirement", RETIREMENT)
    insert(engine, "AutoApprovalPolicy", POLICY)


def release(engine, release_sql, ohdsi_columns):
    """Run the release query; return the rows of source_to_concept_map as sorted string tuples."""
    with engine.begin() as con:
        con.exec_driver_sql(render(release_sql))
        rows = con.execute(text(f"SELECT {', '.join(ohdsi_columns)} FROM {CDM_DB}.source_to_concept_map"))
        return sorted(tuple("" if v is None else str(v) for v in row) for row in rows)


def statuses(engine):
    with engine.begin() as con:
        rows = con.execute(text('SELECT id, status, "approvedOn" FROM mapping_status'))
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
    mapping_sql = [
        SQLTableGenerator(SCHEMA, dialect="postgresql").generate_ddl(),
        render(read(STORE_SQL)),
        render(read(STATUS_SQL)),
    ]
    table_ddl, ohdsi_columns = ohdsi_table_ddl()
    release_sql = read(RELEASE_SQL)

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
        reset(admin, mapping_sql, table_ddl)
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

    def compare(label, path, header, got):
        expected_header, expected = read_tsv(path)
        if expected_header != header:
            failures.append(f"{os.path.relpath(path, ROOT)}: header {expected_header}, expected {header}")
        elif Counter(got) != Counter(expected):
            for row in sorted((Counter(expected) - Counter(got)).elements()):
                failures.append(f"{label}: missing {row}")
            for row in sorted((Counter(got) - Counter(expected)).elements()):
                failures.append(f"{label}: unexpected {row}")
        else:
            print(f"ok  {label}: the {len(got)} expected rows")

    examples = sorted(glob.glob(EXAMPLES))
    if not examples:
        failures.append(f"no example mapping sets match {EXAMPLES}")
    try:
        for path in examples:
            write_and_release(path)

        rows = write_and_release(CASES)
        if rows is not None:
            compare("release case statuses", EXPECTED_STATUS, ["id", "status", "approvedOn"], statuses(engine))
            compare("release case rows", EXPECTED_ROWS, ohdsi_columns, rows)

        reset(admin, mapping_sql, table_ddl)
        seed(engine)
        for label, table, row in REJECTED:
            try:
                insert(engine, table, row)
            except (IntegrityError, DataError, ProgrammingError):
                print(f"ok  Postgres rejects {label}")
            else:
                failures.append(f"Postgres accepted {label}")

        for table in IMMUTABLE_TABLES:
            column = "MappingRecord_id" if table == "MappingRecord_author" else "id"
            for verb, sql in (
                ("update", f'UPDATE "{table}" SET "{column}" = "{column}"'),
                ("delete from", f'DELETE FROM "{table}"'),
                ("truncate", f'TRUNCATE "{table}" CASCADE'),
            ):
                try:
                    with engine.begin() as con:
                        con.execute(text(sql))
                except SQLAlchemyError as e:
                    if IMMUTABLE_MESSAGE in str(e.orig or e):
                        print(f"ok  Postgres will not {verb} {table}")
                    else:
                        failures.append(f"{verb} {table} failed, but not as an immutable table: {e.orig or e}")
                else:
                    failures.append(f"Postgres let a statement {verb} {table}")
        try:
            with engine.begin() as con:
                con.execute(text('UPDATE "MappingSet" SET title = \'Check, renamed\''))
            print("ok  a mapping set's title can be updated")
        except SQLAlchemyError as e:
            failures.append(f"could not update a mapping set's title: {e.orig or e}")

        for label, change, entries in RELEASE_FAILS:
            reset(admin, mapping_sql, table_ddl)
            insert(engine, "MappingRecord", RECORD | change)
            for table, row in entries:
                insert(engine, table, row)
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
