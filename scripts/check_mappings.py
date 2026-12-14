"""Check the mapping sets against the MappingSet class, with mutations that must fail or pass.

Usage: python scripts/check_mappings.py

1. Every examples/mappings/*.yaml and tests/mappings/*.yaml validates against
   MappingSet in schema/mappings.yaml (rules and patterns included).
2. Each mutation of tests/mappings/release_cases.yaml in INVALID must fail.
3. Each mutation in VALID must pass: these pin down where a rule or limit stops.

Exits non-zero, listing each failure, if any check fails.
"""

import copy
import glob
import os
import sys

import yaml
from linkml.validator import validate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "schema/mappings.yaml")
FILES = ["examples/mappings/*.yaml", "tests/mappings/*.yaml"]
CASES = os.path.join(ROOT, "tests/mappings/release_cases.yaml")


def change(record_id, **slots):
    """Set slots on one record; a value of None removes the slot."""
    def mutate(doc):
        record = next(r for r in doc["mappings"] if r["id"] == record_id)
        for slot, value in slots.items():
            if value is None:
                record.pop(slot, None)
            else:
                record[slot] = value
    return mutate


# Records in release_cases.yaml: case-approved-open (APPROVED, OMOP), case-retired-deleted
# (RETIRED, OMOP), case-reviewed (REVIEWED, OMOP), case-approved-not-omop (APPROVED, no concept id).
INVALID = [
    ("an approved OMOP record with no validFrom", change("case-approved-open", validFrom=None)),
    ("a retired OMOP record with no validFrom", change("case-retired-deleted", validFrom=None)),
    ("a sourceCode of 51 characters", change("case-approved-open", sourceCode="x" * 51)),
    ("a sourceVocabulary of 21 characters", change("case-approved-open", sourceVocabulary="X" * 21)),
    ("a sourceLabel of 256 characters", change("case-approved-open", sourceLabel="x" * 256)),
    ("a targetVocabulary of 21 characters", change("case-approved-open", targetVocabulary="X" * 21)),
    ("an empty sourceCode", change("case-approved-open", sourceCode="")),
    ("a sourceConceptId without athenaRelease", change("case-approved-not-omop", sourceConceptId=37420596)),
    ("a sourceConceptId of 0", change("case-approved-source-concept", sourceConceptId=0)),
    ("an approved record with replacedBy", change("case-approved-open", replacedBy="case-approved-successor")),
]

VALID = [
    ("a reviewed OMOP record with no validFrom", change("case-reviewed", validFrom=None)),
    ("an approved record without a concept id and with no validFrom", change("case-approved-not-omop", validFrom=None)),
    ("a sourceCode of 50 characters", change("case-approved-open", sourceCode="x" * 50)),
    ("a sourceVocabulary of 20 characters", change("case-approved-open", sourceVocabulary="X" * 20)),
    ("a sourceLabel of 255 characters", change("case-approved-open", sourceLabel="x" * 255)),
    ("a targetVocabulary of 20 characters", change("case-approved-open", targetVocabulary="X" * 20)),
]


def errors(doc):
    return [r.message for r in validate(doc, SCHEMA, "MappingSet").results]


def main():
    failures = []
    paths = sorted(p for pattern in FILES for p in glob.glob(os.path.join(ROOT, pattern)))
    if not paths:
        failures.append(f"no mapping sets match {FILES}")
    for path in paths:
        name = os.path.relpath(path, ROOT)
        with open(path, encoding="utf-8") as f:
            found = errors(yaml.safe_load(f))
        if found:
            failures.extend(f"{name}: {e}" for e in found)
        else:
            print(f"ok  {name}")

    with open(CASES, encoding="utf-8") as f:
        cases = yaml.safe_load(f)
    for expect_valid, mutations in ((False, INVALID), (True, VALID)):
        for label, mutate in mutations:
            doc = copy.deepcopy(cases)
            mutate(doc)
            found = errors(doc)
            if expect_valid and found:
                failures.append(f"{label} must pass, but fails: {found[0]}")
            elif not expect_valid and not found:
                failures.append(f"{label} must fail, but passes")
            else:
                print(f"ok  {label} {'passes' if expect_valid else 'fails'}")

    for failure in failures:
        print(f"FAIL {failure}", file=sys.stderr)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
