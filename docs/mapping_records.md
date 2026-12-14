# Curated mapping records (rddc-mappings)

`schema/mappings.yaml` defines curated term mappings: records that map a source
code to a target term, the reviews that approve or reject them, the retirements
that end them, and the policies under which a tool's records are approved
without review. This page is for two audiences:

- **Implementers** of a curation store, a mapping tool that proposes records, or
  the release build. It says what the schema and the store check and what you
  must check yourself.
- **Users of the released mappings**, mainly an OMOP ETL that reads OHDSI's
  `source_to_concept_map`. It says what a released row means.

"Must" marks an expectation that neither the schema nor the store checks, and that
an implementer has to enforce.

## Files

| Path | What |
| --- | --- |
| `schema/mappings.yaml` | The LinkML module: `MappingSet` and its four kinds of entry, their rules and enums |
| `sql/mapping_store.sql` | Store rules for the generated Postgres tables: entries are add-only, one retirement per record, one policy per tool version and day |
| `sql/mapping_status.sql` | The `mapping_status` view: each record's status and approval date, computed from its reviews, retirement and policy |
| `sql/release_source_to_concept_map.sql` | The release query, from mapping records to OHDSI's `source_to_concept_map` |
| `examples/mappings/` | Example mapping sets |
| `tests/mappings/release_cases.yaml` | One record per case the status view or the release query treats differently |
| `tests/mappings/release_cases.status.tsv` | The status and approval date the view must give each of those records |
| `tests/mappings/release_cases.expected.tsv` | The rows the release must write for them |
| `scripts/check_mappings.py` | `make mappings`: validation, plus mutations that must fail or pass |
| `scripts/check_mappings_sql.py` | `make mappings-sql`: the Postgres tables, store rules, status view and release, against OHDSI's DDL |

The SQL is for Postgres. Its placeholders, `@mappingDatabaseSchema` and
`@cdmDatabaseSchema`, follow OHDSI's SqlRender convention.

## The entries

A `MappingSet`, for example all mappings from one local vocabulary, holds four
lists. Entries refer to each other by `id`.

| Entry | What it holds |
| --- | --- |
| `MappingRecord` | One mapping as a tool or a curator proposed it: source, predicate, target, OMOP concept ids, evidence, and `mappingDate`, the day it was proposed |
| `MappingReview` | One reviewer's decision on one record: `mapping` (the record), `reviewer`, `decision` (`APPROVE` or `REJECT`), `reviewDate`, `comment` |
| `MappingRetirement` | The end of a released record: `mapping`, `validTo` (its last day), `replacedBy` (its successor, if any), `reason` (`TARGET_DEPRECATED` or `CORRECTED`), `retiredBy` |
| `AutoApprovalPolicy` | The confidence at or above which one tool version's records are approved without review: `mappingTool`, `mappingToolVersion`, `minimumConfidence`, `validFrom`, `setBy` |

```mermaid
flowchart LR
  review["MappingReview"] -->|mapping| record["MappingRecord"]
  retirement["MappingRetirement"] -->|mapping| record
  retirement -->|replacedBy| record
  policy["AutoApprovalPolicy"] -.->|"mappingTool and<br/>mappingToolVersion"| record
```

The slots of a record:

| Group | Slots |
| --- | --- |
| Source | `sourceCode`, `sourceVocabulary`, `sourceVocabularyVersion`, `sourceLabel`, `sourceConceptId` |
| Relationship | `predicate` (a SKOS match), `predicateModifier` (`Not`, for a negative mapping a curator asserts on purpose) |
| Target | `targetCode`, `targetVocabulary`, `targetVocabularyVersion`, `targetLabel`, `targetConceptId` |
| OMOP | `targetConceptId`, `sourceConceptId`, and `athenaRelease`, the Athena release they come from |
| Evidence | `confidence`, `justification` (a SEMAPV term), `mappingTool`, `mappingToolVersion`, `author`, `mappingDate` |

A target can be in any vocabulary (SNOMED CT, HPO, MONDO, ...). The OMOP slots are
filled only for a target that goes into OMOP. A record with a `targetConceptId` is
an OMOP record in what follows. Slots follow SSSOM through `slot_uri`. No SSSOM
exporter exists yet.

## Entries are add-only

Every entry is written once and never changed or deleted, the records a tool
generates included. A record therefore has no status, reviewer or dates of its
own: what happens to it is recorded in reviews and a retirement that refer to it.

- A correction is a new record, and a retirement of the old one with reason
  `CORRECTED` and `replacedBy` naming the new one.
- A rejected record stays. A mapping tool must not propose a record whose source
  and target match a rejected one.
- To stop a tool version's records from being auto-approved, add a policy for it
  without `minimumConfidence`. To withdraw records already released, retire them.
- `MappingSet` itself can be edited (its title, say). It holds no mapping.

`sql/mapping_store.sql` enforces this in Postgres: an `UPDATE`, `DELETE` or
`TRUNCATE` on the records, their authors, reviews, retirements or policies fails.

## Status

A record's status is not stored. `sql/mapping_status.sql` computes it, in the view
`mapping_status`:

- A review counts only if its reviewer is not one of the record's `author`s, and
  each reviewer counts once.
- The policy in force for a record is the `AutoApprovalPolicy` for its
  `mappingTool` and `mappingToolVersion` with the latest `validFrom` on or before
  the record's `mappingDate`. A later policy does not change a record proposed
  earlier.

The first status that holds is the record's:

| Status | When | Released |
| --- | --- | --- |
| `RETIRED` | It has a retirement | Yes, as history |
| `REJECTED` | A counted review rejects it | No |
| `APPROVED` | Two counted reviewers approve it | Yes |
| `AUTO_APPROVED` | Its `confidence` is at least the `minimumConfidence` of the policy in force | Yes |
| `REVIEWED` | One counted reviewer approves it | No |
| `CANDIDATE` | None of these | No |

A record nobody reviews and no policy covers stays a candidate, and is never
released. The view also gives `approvedOn`, the day the record became approved:
its `mappingDate` if a policy auto-approved it, otherwise the day of the second
counted reviewer's first approval, whichever is earlier.

## What the schema checks

`linkml validate -s schema/mappings.yaml -C MappingSet` (and `make mappings`)
checks each entry on its own:

- Required slots. A record needs `id`, `sourceCode`, `sourceVocabulary`,
  `predicate`, `targetCode`, `targetVocabulary`, `justification` and
  `mappingDate`. A review needs its record, `reviewer`, `decision` and
  `reviewDate`. A retirement needs its record, `validTo`, `reason` and
  `retiredBy`. A policy needs `mappingTool`, `mappingToolVersion`, `validFrom` and
  `setBy`.
- Enum values, and no slots the schema does not define (a record with a `status`
  fails).
- `confidence` and `minimumConfidence` are between 0 and 1. `sourceConceptId` is at
  least 1.
- Length limits taken from the `source_to_concept_map` columns the slots are
  released into: `sourceCode` 50 characters, `sourceVocabulary` 20, `sourceLabel`
  255, `targetVocabulary` 20. They apply to every record, OMOP or not. A
  conditional rule could relax them for other targets later.
- Rules on a record: a `sourceConceptId` or `targetConceptId` names its
  `athenaRelease`, and a `mappingTool` has a `mappingToolVersion`.

The schema does not check that a review or retirement names a record that exists.
Postgres does.

## Storing entries in Postgres

1. `gen-sqltables --dialect postgresql schema/mappings.yaml` generates the tables:
   `MappingSet`, `MappingRecord`, `MappingRecord_author` (for the multivalued
   `author`), `MappingReview`, `MappingRetirement` and `AutoApprovalPolicy`.
   Column names are the slot names, quoted (`"sourceCode"`).
2. `sql/mapping_store.sql` makes the entry tables add-only, allows one retirement
   per record, and one policy per tool version and `validFrom`.
3. `sql/mapping_status.sql` creates the `mapping_status` view.

The tables enforce the enums (as Postgres enum types), the required slots, the ids
as primary keys, and every reference to a record (`mapping`, `replacedBy`) as a
foreign key. They do **not** enforce the rules, the length limits or the ranges. A
store must validate each entry against the schema before writing it.

## The release into source_to_concept_map

The OMOP ETL reads OHDSI's own `source_to_concept_map` (OMOP CDM 5.4). This module
does not redefine it. `sql/release_source_to_concept_map.sql` appends to it from
the mapping tables and the status view.

**Released:** `APPROVED`, `AUTO_APPROVED` and `RETIRED` records with a
`targetConceptId` and a predicate of `skos:exactMatch` or `skos:broadMatch`. A
`narrowMatch` would record the source as something more specific than it is.
`closeMatch` and `relatedMatch` are not mappings to use in place of the source.

**Not released:** candidates, reviewed and rejected records, records without a
`targetConceptId`, and any record with `predicateModifier: Not`.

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

A released record gives one row. Six columns come from the record, three from its
computed status. The schema's limit on each record slot is on the left, OHDSI's
column type on the right:

```mermaid
flowchart LR
  subgraph rec["MappingRecord"]
    sourceCode["sourceCode<br/>required, 1-50 chars"]
    sourceConceptId["sourceConceptId<br/>integer, optional"]
    sourceVocabulary["sourceVocabulary<br/>required, 1-20 chars"]
    sourceLabel["sourceLabel<br/>optional, 1-255 chars"]
    targetConceptId["targetConceptId<br/>integer, OMOP targets"]
    targetVocabulary["targetVocabulary<br/>required, 1-20 chars"]
  end
  subgraph status["mapping_status (computed)"]
    approvedOn["approvedOn<br/>from reviews or policy"]
    validTo["validTo<br/>from the retirement"]
    st["status"]
    replacedBy["replacedBy<br/>from the retirement"]
  end
  subgraph stcm["source_to_concept_map (OMOP CDM 5.4)"]
    c1["source_code<br/>varchar(50), not null"]
    c2["source_concept_id<br/>integer, not null"]
    c3["source_vocabulary_id<br/>varchar(20), not null"]
    c4["source_code_description<br/>varchar(255)"]
    c5["target_concept_id<br/>integer, not null"]
    c6["target_vocabulary_id<br/>varchar(20), not null"]
    c7["valid_start_date<br/>date, not null"]
    c8["valid_end_date<br/>date, not null"]
    c9["invalid_reason<br/>varchar(1)"]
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

The same, as a table:

| Column | From |
| --- | --- |
| `source_code` | `sourceCode` |
| `source_concept_id` | `sourceConceptId`, or 0 when it is empty |
| `source_vocabulary_id` | `sourceVocabulary` |
| `source_code_description` | `sourceLabel` |
| `target_concept_id` | `targetConceptId` |
| `target_vocabulary_id` | `targetVocabulary` |
| `valid_start_date` | `approvedOn`, the day the record was approved or auto-approved |
| `valid_end_date` | The retirement's `validTo`, or 2099-12-31 for an open mapping |
| `invalid_reason` | null unless `RETIRED`. Then `U` with `replacedBy`, `D` without |

Each copied slot names its column in a `releasedAs` annotation, and
`make mappings-sql` checks that the query and the annotations agree.

Nothing else is released: not `id`, the vocabulary versions, `predicate`,
`predicateModifier`, `targetCode`, `targetLabel`, `athenaRelease`, the evidence
(`confidence`, `justification`, `mappingTool`, `mappingToolVersion`, `author`,
`mappingDate`), the reviews or the policies. A user of `source_to_concept_map`
cannot tell an exact match from a broad one, or a reviewed record from an
auto-approved one. Both are kept in the mapping entries.

OHDSI's `NOT NULL` columns and `varchar` lengths still apply when the release
inserts. A record that breaks them makes the whole release fail instead of being
dropped. That includes a retired record that was never approved, which has no
start date. The schema's limits and the rules below should keep such records out,
so this is a backstop.

## Expectations the schema and the store do not check

These need more than one entry, or Athena, so LinkML rules cannot express them,
and the store does not enforce them yet. A store or the release build must check
them. None of them is implemented yet.

### Reviews, retirements and policies

- A retirement must name a record that is `APPROVED` or `AUTO_APPROVED`. Retiring
  any other record releases a row without a start date, and the release fails.
- A released record must not be rejected. Retire it instead: a rejection takes it
  out of the release without a `U` or `D` row to say it ended.
- A retired record must get no more reviews.
- A policy's `validFrom` must not be earlier than the day the policy is written.
  A backdated policy changes the status of records already proposed.

### Replacement chains

`replacedBy` names a successor, which may itself be retired and replaced, forming
a chain. `source_to_concept_map` has no column for a successor. A replacement is
just another valid row for the same source code. So for every retirement with
`replacedBy`:

1. The successor must map the same `sourceCode` and `sourceVocabulary`. Otherwise
   the old source code has no valid row left, and its data goes unmapped even
   though its row says `U`.
2. The chain must end in a record that the release writes: `APPROVED` or
   `AUTO_APPROVED`, an OMOP record, `exactMatch` or `broadMatch`. Otherwise `U`
   promises a replacement that is not in the release.
3. The chain must not loop.
4. If the ETL picks rows by event date (see below), the successor's `approvedOn`
   must be the day after the retirement's `validTo`, with no gap or overlap.

`replacedBy` holds one record, so a deprecated target that Athena replaced with
two concepts (a split) cannot be recorded. If that case comes up, `replacedBy`
would have to become multivalued.

### Agreement with Athena

For an OMOP record, against the Athena release named in `athenaRelease`:

- `targetConceptId` must exist and be a standard concept (`standard_concept = 'S'`),
  and its `vocabulary_id` and `concept_code` must be `targetVocabulary` and
  `targetCode`.
- `sourceConceptId`, when set, must exist and its `vocabulary_id` and
  `concept_code` must be `sourceVocabulary` and `sourceCode`. Leave it empty for a
  local code that Athena does not have.
- `targetVocabulary` (and `sourceVocabulary`, when `sourceConceptId` is set) must
  be an Athena `vocabulary_id`, such as `SNOMED` or `HPO`.
- Codes must be compared in Athena's form. Athena does not always store a code the
  way a source writes it. For example, HPO's `HP:0001067` is `HP_0001067` in
  Athena.
- The records in one release must name the Athena release that is loaded into the
  CDM they are released into. A concept id taken from another release may be
  missing or deprecated there.

### Conflicting records

- No two released records may map the same source code to the same target concept
  with both rows valid.
- No released record may have the same source and target as a rejected one.

A source code may still map to several target concepts, one valid row each, as
Athena's own "Maps to" does for combination concepts.

## Using the released rows

For an ETL that reads `source_to_concept_map`:

- Look up a source value by `source_code` and `source_vocabulary_id`. Several valid
  rows mean several target concepts, and each gives its own event row.
- Use the valid rows (`invalid_reason IS NULL`) for events of any date. This is
  usual OHDSI practice, and it maps old events to the current target after a
  deprecation. Rows with `U` or `D` are history. If you pick rows by event date
  instead, you depend on chains having contiguous dates (point 4 above).
- `source_concept_id` 0 means Athena does not have the source code. Write 0 to the
  event's `*_source_concept_id`, and keep the code in `*_source_value`.
- Load Athena's `CONCEPT` and `VOCABULARY` before applying OHDSI's foreign keys on
  `source_to_concept_map`. `source_concept_id` 0 exists in `CONCEPT` as "No
  matching concept".
- Some converters pick the source concept over the standard one when the source
  concept is not 0. MEDS-ETL does this, as rddc-omop-to-meds documents. A non-zero
  `source_concept_id` then becomes the event's code in that output, instead of the
  target.

## Checks

| Command | Checks | In CI |
| --- | --- | --- |
| `make mappings` | The examples and release cases against `MappingSet`, plus mutations of the release cases that must fail (each rule, limit and required slot) or pass (where each stops) | Yes |
| `make mappings-sql` | The generated tables with the store rules and status view: sets written and read back, entries they must reject, add-only tables. The release cases' statuses and released rows. The release query against OHDSI's CDM v5.4.3 DDL, and that each length limit matches OHDSI's column | Yes, against a Postgres 17 service |

`make mappings-sql` needs a Postgres server and `psycopg2-binary`. Set
`MAPPINGS_DATABASE_URL` to the server, and `OHDSI_CDM_DDL` to a local copy of
OHDSI's DDL file to skip the download. It does not load Athena, so it does not
check the Athena expectations above.

## Not covered yet

- The checks in "Expectations the schema and the store do not check".
- Local concepts (ids of 2,000,000,000 and up) for local source codes. This would
  need a way to assign ids and a released `CONCEPT` table alongside
  `source_to_concept_map`.
- An SSSOM/TSV exporter. It would write each record with `reviewer_id` from its
  counted approvals, `review_date` from `approvedOn`, and a rejected record with
  `predicate_modifier: Not`.
