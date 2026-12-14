# Curated mapping records (rddc-mappings)

`schema/mappings.yaml` specifies curated term mappings: records that map a source
code to a target term, reviews that approve or reject them, retirements that end
them, and policies that approve a tool's high-confidence records without review.

The module is for code mappings: each record maps a whole source code, such as a
local diagnosis code, to a target term. Other normalization, such as mapping
phrases in free text by their span offsets, needs its own schema.

This page is for two audiences:

- **Implementers** of a curation store, a mapping tool or the release build: the
  whole page. "Must" marks an expectation that neither the schema nor the store
  checks.
- **Users of the released mappings**, mainly an OMOP ETL reading OHDSI's
  `source_to_concept_map`: [the release](#the-release-into-source_to_concept_map)
  says which records become rows and where each column comes from, and
  [using the released rows](#using-the-released-rows) says how to read them.

## Files

| Path | What |
| --- | --- |
| `schema/mappings.yaml` | The LinkML module |
| `sql/mapping_store.sql` | Store rules for the generated Postgres tables |
| `sql/mapping_status.sql` | The `mapping_status` view: each record's computed status |
| `sql/release_source_to_concept_map.sql` | The release into OHDSI's `source_to_concept_map` |
| `examples/mappings/` | Example mapping sets |
| `tests/mappings/` | Release cases, with the status and released rows each must give |

The SQL is for Postgres. Its placeholders, `@mappingDatabaseSchema` and
`@cdmDatabaseSchema`, follow OHDSI's SqlRender convention.

## Entries

A `MappingSet` holds four kinds of entry, which refer to each other by `id`:

| Entry | What it is |
| --- | --- |
| `MappingRecord` | One mapping as a tool or curator proposed it, with its evidence |
| `MappingReview` | One reviewer's `APPROVE` or `REJECT` of one record |
| `MappingRetirement` | The end of a released record, with its successor if any |
| `AutoApprovalPolicy` | The minimum confidence at which one tool version's records are approved without review |

```mermaid
flowchart LR
  review["MappingReview"] -->|mapping| record["MappingRecord"]
  retirement["MappingRetirement"] -->|mapping| record
  retirement -->|replacedBy| record
  policy["AutoApprovalPolicy"] -.->|"mappingTool and<br/>mappingToolVersion"| record
```

A target can be in any vocabulary. The OMOP slots (`targetConceptId`,
`sourceConceptId`, `athenaRelease`) are filled only for a target that goes into
OMOP; such a record is an OMOP record below. Slots follow SSSOM through
`slot_uri`.

All entries are immutable, including the records a tool generates. A record has no
status or dates of its own; reviews and a retirement record what happens to it.

- A correction is a new record, and a retirement of the old one that names it in
  `replacedBy`.
- A rejected record stays. A mapping tool must not propose a record whose source
  and target match a rejected one.
- To stop auto-approving a tool version, add a policy without `minimumConfidence`.
  To withdraw released records, retire them.
- A `MappingSet` itself is not immutable. It holds no mapping.

## Status

`sql/mapping_status.sql` computes a record's status. An approval counts only if
its reviewer is not an author of the record. A rejection counts whoever makes it,
so an author can withdraw their own record. The policy in force for a record is
the latest one for its tool version whose `validFrom` is on or before the
record's `mappingDate`, so a later policy does not change a record proposed
earlier.

The first status that holds is the record's:

| Status | When | Released |
| --- | --- | --- |
| `RETIRED` | It has a retirement | Yes, as history |
| `REJECTED` | A review rejects it | No |
| `APPROVED` | A counted approval approves it | Yes |
| `AUTO_APPROVED` | Its `confidence` meets the policy in force | Yes |
| `CANDIDATE` | None of these | No |

The view also gives `approvedOn`: the record's `mappingDate` if a policy
auto-approved it, or the day of the first counted approval, whichever is
earlier. It is empty for a rejected record.

## What the schema checks

`linkml validate -s schema/mappings.yaml -C MappingSet` checks each entry on its
own: required slots, enum values, no undefined slots, ranges, ORCID CURIEs for
people, and length limits that match the `source_to_concept_map` columns the slots
are released into. A
record's rules: a concept id names its `athenaRelease`, and a `mappingTool` has a
`mappingToolVersion`.

## Storing entries in Postgres

1. `gen-sqltables --dialect postgresql schema/mappings.yaml` generates the tables.
2. `sql/mapping_store.sql` makes the entry tables immutable, and allows one
   retirement per record and one policy per tool version and `validFrom`.
3. `sql/mapping_status.sql` creates the `mapping_status` view.

The tables enforce enums, required slots, ids and references to records. They do
not enforce the schema's rules, length limits or ranges, so a store must validate
each entry against the schema before writing it.

## The release into source_to_concept_map

The OMOP ETL reads OHDSI's own
[`source_to_concept_map`](https://ohdsi.github.io/CommonDataModel/cdm54.html#source_to_concept_map)
(OMOP CDM 5.4), which this module does not redefine.
`sql/release_source_to_concept_map.sql` fills it.

Each release is a versioned build of the whole table from the entries as they
stand, loaded into an empty table. A later release can contradict an earlier one:
reviews and retirements added since change the next release, not the earlier one.
Rejecting a released record drops it from the next release with no `U` or `D`
row; retiring it keeps its history.

Only `exactMatch` and `broadMatch` are released: a `narrowMatch` would record the
source as something more specific than it is, and `closeMatch` and `relatedMatch`
are not substitutes for the source.

```mermaid
flowchart LR
  rec(["MappingRecord"]) --> st{"status is APPROVED,<br/>AUTO_APPROVED or RETIRED?"}
  st -- yes --> pr{"predicate is exactMatch<br/>or broadMatch?"}
  pr -- yes --> ci{"targetConceptId<br/>is set?"}
  ci -- yes --> pm{"predicateModifier<br/>is empty?"}
  pm -- yes --> row(["one row in<br/>source_to_concept_map"])
  st -- no --> skip(["not released"])
  pr -- no --> skip
  ci -- no --> skip
  pm -- no --> skip
```

Each column comes from the record or its computed status:

```mermaid
flowchart LR
  subgraph rec["MappingRecord"]
    sourceCode
    sourceConceptId
    sourceVocabulary
    sourceLabel
    targetConceptId
    targetVocabulary
  end
  subgraph status["mapping_status"]
    approvedOn
    validTo
    st["status"]
    replacedBy
  end
  subgraph stcm["source_to_concept_map"]
    c1["source_code"]
    c2["source_concept_id"]
    c3["source_vocabulary_id"]
    c4["source_code_description"]
    c5["target_concept_id"]
    c6["target_vocabulary_id"]
    c7["valid_start_date"]
    c8["valid_end_date"]
    c9["invalid_reason"]
  end
  sourceCode --> c1
  sourceConceptId -->|"0 if empty"| c2
  sourceVocabulary --> c3
  sourceLabel --> c4
  targetConceptId --> c5
  targetVocabulary --> c6
  approvedOn --> c7
  validTo -->|"2099-12-31 if empty"| c8
  st -->|"not RETIRED: null"| c9
  replacedBy -->|"RETIRED with it: U, without: D"| c9
```

`validTo` and `replacedBy` come from the record's retirement. Each copied slot
names its column in a `releasedAs` annotation. Nothing else is released, so the
table does not tell an exact match from a broad one, or an approved record from
an auto-approved one.

OHDSI's `NOT NULL` columns and lengths still apply. A record that breaks them,
including a retired record that was never approved or is rejected, and so has no
start date, makes the release fail rather than being dropped.

## Expectations the schema and store do not check

These span entries or need Athena. A store or the release build must check them.

### Reviews, retirements and policies

- A retirement must name an `APPROVED` or `AUTO_APPROVED` record.
- A retired record must get no more reviews.
- A policy's `validFrom` must not be earlier than the day it is written, or it
  changes the status of records already proposed.

### Retirement dates

The release build must check each retirement's `validTo`:

- It must be on or after the record's `approvedOn`, or the row ends before it
  starts.
- It must not be after the day of the release. A retired row is marked `U` or `D`
  at once, so a later `validTo` would stop the mapping's use before that day.

### Replacement chains

A successor in `replacedBy` may itself be retired, forming a chain.
`source_to_concept_map` has no successor column: a replacement is just another
valid row for the same source code. So for every retirement with `replacedBy`:

1. The successor must map the same `sourceCode` and `sourceVocabulary`.
2. The chain must end in a record the release writes.
3. The chain must not loop.
4. If the ETL picks rows by event date, the successor's `approvedOn` must be the
   day after the retirement's `validTo`.

`replacedBy` holds one record, so a target Athena split into two concepts cannot
be recorded.

### Agreement with Athena

For an OMOP record, against the Athena release in `athenaRelease`:

- `targetConceptId` must exist, be standard, and have `targetVocabulary` and
  `targetCode` as its `vocabulary_id` and `concept_code`.
- `sourceConceptId`, when set, must exist and have `sourceVocabulary` and
  `sourceCode` as its `vocabulary_id` and `concept_code`. It is empty for a local
  code Athena does not have.
- Codes must be compared in Athena's form, which can differ from the source's
  (HPO's `HP:0001067` is `HP_0001067` in Athena).
- The records in one release must name the Athena release loaded into the target
  CDM.

### Conflicting records

- No two released records may map the same source code to the same target concept
  with both rows valid.
- No released record may have the same source and target as a rejected one.

A source code may map to several target concepts, one valid row each.

## Using the released rows

- Use one release at a time. Each release replaces the table, and can change or
  drop rows an earlier release had.
- Look up a source value by `source_code` and `source_vocabulary_id`. Several valid
  rows give several events.
- Use the valid rows (`invalid_reason IS NULL`) for events of any date, as is usual
  OHDSI practice. Rows with `U` or `D` are history.
- `source_concept_id` 0 means Athena does not have the source code. Write 0 to the
  event's `*_source_concept_id` and keep the code in `*_source_value`.
- Load Athena's `CONCEPT` and `VOCABULARY` before applying OHDSI's foreign keys on
  `source_to_concept_map`.

## SSSOM export

An approved or auto-approved record exports with `reviewer_id` from its counted
approvals and `review_date` from `approvedOn`. A rejected record does not get
`predicate_modifier: Not`, which is only for a curator's negative mapping.

## Checks

| Command | Checks |
| --- | --- |
| `make mappings` | The examples and release cases against the schema, and mutations that must fail or pass |
| `make mappings-sql` | In Postgres: the tables, store rules, status view and release, against the release cases and OHDSI's DDL |

## References

- OMOP CDM 5.4
  [`source_to_concept_map`](https://ohdsi.github.io/CommonDataModel/cdm54.html#source_to_concept_map):
  the release target and its columns. The checks use the Postgres DDL from CDM
  [v5.4.3](https://github.com/OHDSI/CommonDataModel/releases/tag/v5.4.3).
- The Book of OHDSI:
  [Standardized Vocabularies](https://ohdsi.github.io/TheBookOfOhdsi/StandardizedVocabularies.html)
  for standard concepts, validity dates and `invalid_reason`, and
  [Create the Code Mappings](https://ohdsi.github.io/TheBookOfOhdsi/ExtractTransformLoad.html#step-2-create-the-code-mappings)
  for how an ETL uses `source_to_concept_map`.
- [Athena](https://athena.ohdsi.org/): the vocabulary releases named in
  `athenaRelease`.
- [SqlRender](https://ohdsi.github.io/SqlRender/): the `@` placeholders in the SQL.
- [SSSOM](https://w3id.org/sssom): the mapping standard the slots follow.
- [SKOS mapping properties](https://www.w3.org/TR/skos-reference/#mapping): what
  `exactMatch`, `broadMatch` and the other predicates mean.
- LinkML [rules](https://linkml.io/linkml/schemas/advanced.html#rules), used for the
  conditional requirements, and the
  [SQL generator](https://linkml.io/linkml/generators/sqltable.html) that makes the
  Postgres tables.
