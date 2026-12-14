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


def change(entry_id, entries="mappings", **slots):
    """Set slots on one entry of a list (mappings, reviews, ...); a value of None removes the slot."""
    def mutate(doc):
        entry = next(e for e in doc[entries] if e["id"] == entry_id)
        for slot, value in slots.items():
            if value is None:
                entry.pop(slot, None)
            else:
                entry[slot] = value
    return mutate


# Entries in release_cases.yaml: case-approved-open and case-approved-not-omop (records),
# case-auto-approved (a tool record), rv-01 (a review), rt-02 (a retirement),
# policy-netrias-1.4.0-2027-01 (an auto-approval policy).
POLICY = "policy-netrias-1.4.0-2027-01"
INVALID = [
    ("a sourceCode of 51 characters", change("case-approved-open", sourceCode="x" * 51)),
    ("a sourceVocabulary of 21 characters", change("case-approved-open", sourceVocabulary="X" * 21)),
    ("a sourceLabel of 256 characters", change("case-approved-open", sourceLabel="x" * 256)),
    ("a targetVocabulary of 21 characters", change("case-approved-open", targetVocabulary="X" * 21)),
    ("an empty sourceCode", change("case-approved-open", sourceCode="")),
    ("a record without mappingDate", change("case-approved-open", mappingDate=None)),
    ("a sourceConceptId without athenaRelease", change("case-approved-not-omop", sourceConceptId=37420596)),
    ("a sourceConceptId of 0", change("case-approved-source-concept", sourceConceptId=0)),
    ("a targetConceptId without athenaRelease", change("case-approved-open", athenaRelease=None)),
    ("a targetConceptId of 0", change("case-approved-open", targetConceptId=0)),
    ("an author that is not an ORCID CURIE", change("case-approved-open", author=["https://orcid.org/0000-0000-0000-0009"])),
    ("a mappingTool without mappingToolVersion", change("case-auto-approved", mappingToolVersion=None)),
    ("a record with a status", change("case-approved-open", status="APPROVED")),
    ("a review without a decision", change("rv-01", "reviews", decision=None)),
    ("a review with an unknown decision", change("rv-01", "reviews", decision="ABSTAIN")),
    ("a review without a reviewDate", change("rv-01", "reviews", reviewDate=None)),
    ("a review without a reviewer", change("rv-01", "reviews", reviewer=None)),
    ("a reviewer that is not an ORCID CURIE", change("rv-01", "reviews", reviewer="alice")),
    ("a retiredBy that is not an ORCID CURIE", change("rt-02", "retirements", retiredBy="ORCID:0000-0000-0000-000")),
    ("a setBy that is not an ORCID CURIE", change(POLICY, "autoApprovalPolicies", setBy="ORCID:0000-0000-0000-000Y")),
    ("a retirement without validTo", change("rt-02", "retirements", validTo=None)),
    ("a retirement without a reason", change("rt-02", "retirements", reason=None)),
    ("a policy minimumConfidence above 1", change(POLICY, "autoApprovalPolicies", minimumConfidence=1.5)),
    ("a policy without mappingToolVersion", change(POLICY, "autoApprovalPolicies", mappingToolVersion=None)),
]

VALID = [
    ("a sourceCode of 50 characters", change("case-approved-open", sourceCode="x" * 50)),
    ("a sourceVocabulary of 20 characters", change("case-approved-open", sourceVocabulary="X" * 20)),
    ("a sourceLabel of 255 characters", change("case-approved-open", sourceLabel="x" * 255)),
    ("a targetVocabulary of 20 characters", change("case-approved-open", targetVocabulary="X" * 20)),
    ("a review without a comment", change("rv-06", "reviews", comment=None)),
    ("an ORCID ending in X", change("rv-01", "reviews", reviewer="ORCID:0000-0002-1694-233X")),
    ("a policy without minimumConfidence", change(POLICY, "autoApprovalPolicies", minimumConfidence=None)),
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
