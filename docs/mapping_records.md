# Curated mapping records (rddc-mappings)

`schema/mappings.yaml` defines curated term mappings: one record per mapping from a
source code to a target term, with its evidence, review status and vocabulary
versions. This page is for two audiences:

- **Implementers** of a curation store, a mapping tool that proposes candidates, or
  the release build. It says what the schema checks and what you must check
  yourself.
- **Users of the released mappings**, mainly an OMOP ETL that reads OHDSI's
  `source_to_concept_map`. It says what a released row means.

"Must" marks an expectation that the schema cannot check, and that an implementer
has to enforce.

## Files

| Path | What |
| --- | --- |
| `schema/mappings.yaml` | The LinkML module: `MappingSet`, `MappingRecord`, their rules and enums |
| `sql/release_source_to_concept_map.sql` | The release query, from mapping records to OHDSI's `source_to_concept_map` (Postgres) |
| `examples/mappings/` | Example mapping sets |
| `tests/mappings/release_cases.yaml` | One record per case the release query treats differently |
| `tests/mappings/release_cases.expected.tsv` | The rows the release must write for those cases |
| `scripts/check_mappings.py` | `make mappings`: validation, plus mutations that must fail or pass |
| `scripts/check_mappings_sql.py` | `make mappings-sql`: the Postgres tables and the release, against OHDSI's DDL |

## The record

A `MappingSet` holds `MappingRecord`s, for example all mappings from one local
vocabulary. Slots follow SSSOM through `slot_uri`, so a set can be exported as
SSSOM/TSV. No exporter exists yet.

| Group | Slots |
| --- | --- |
| Source | `sourceCode`, `sourceVocabulary`, `sourceVocabularyVersion`, `sourceLabel`, `sourceConceptId` |
| Relationship | `predicate` (a SKOS match), `predicateModifier` (`Not` for a rejected match) |
| Target | `targetCode`, `targetVocabulary`, `targetVocabularyVersion`, `targetLabel`, `targetConceptId` |
| OMOP | `targetConceptId`, `sourceConceptId` and the Athena release they come from, `athenaRelease` |
| Evidence | `confidence`, `justification` (a SEMAPV term), `mappingTool`, `mappingToolVersion`, `author`, `reviewer` |
| Lifecycle | `status`, `validFrom`, `validTo`, `replacedBy` |

A target can be in any vocabulary (SNOMED CT, HPO, MONDO, ...). The OMOP slots are
filled only for a target that goes into OMOP. A record with a `targetConceptId` is
an OMOP record in what follows.

## Lifecycle

| Status | Meaning |
| --- | --- |
| `CANDIDATE` | Proposed by a tool or contributor, not yet reviewed |
| `REVIEWED` | A curator confirmed the target and predicate. Awaiting second review and release checks |
| `APPROVED` | Released |
| `REJECTED` | The match is wrong. Kept with `predicateModifier: Not` |
| `RETIRED` | No longer applies, usually because the target was deprecated. Released as history |

Records are never deleted. The schema describes the lifecycle, but it validates one
record at a time and cannot see a record's history, so the store must enforce it:

- An approved record must not be edited in place. A change to its source, target,
  predicate or concept ids is a new record. The only change to an approved record
  is retiring it: setting `status: RETIRED`, `validTo` and, if there is a successor,
  `replacedBy`.
- A rejected record must stay, so that a tool does not propose the same match
  again. A mapping tool must skip a candidate whose source and target match a
  `Not` record.
- A candidate at or above the confidence cutoff may go straight to `APPROVED`
  without curator review. The cutoff is a policy setting, not part of the schema.
  It holds only for the tool version that produced the score, which is why a tool
  must be recorded with its version.

## What the schema checks

`linkml validate -s schema/mappings.yaml -C MappingSet` (and `make mappings`)
checks each record against these rules:

- The required slots: `id`, `sourceCode`, `sourceVocabulary`, `predicate`,
  `targetCode`, `targetVocabulary`, `justification`, `status`.
- Enum values for `predicate`, `predicateModifier`, `justification` and `status`.
- `confidence` is between 0 and 1. `sourceConceptId` is at least 1.
- Length limits taken from the `source_to_concept_map` columns the slots are
  released into: `sourceCode` 50 characters, `sourceVocabulary` 20, `sourceLabel`
  255, `targetVocabulary` 20. They apply to every record, OMOP or not. A
  conditional rule could relax them for other targets later.
- Rules:
  - a `REJECTED` record has `predicateModifier: Not`;
  - only a `RETIRED` record has `replacedBy`;
  - a `RETIRED` record has `validTo`;
  - a `sourceConceptId` or `targetConceptId` names its `athenaRelease`;
  - an `APPROVED` or `RETIRED` OMOP record has `validFrom`;
  - a `mappingTool` has a `mappingToolVersion`.

## Storing records in Postgres

`gen-sqltables --dialect postgresql schema/mappings.yaml` generates the tables:
`MappingSet`, `MappingRecord`, and `MappingRecord_author` and
`MappingRecord_reviewer` for the multivalued slots. Column names are the slot
names, quoted (`"sourceCode"`).

The generated tables enforce the enums (as Postgres enum types), the required
slots, the record id as primary key, and `replacedBy` as a foreign key to a record
that exists. They do **not** enforce the rules, the length limits or the
`confidence` range: the other columns are plain `TEXT`, `INTEGER`, `FLOAT` or
`DATE`. A store
must validate each record against the schema before writing it, because Postgres
will accept a record that breaks a rule.

## The release into source_to_concept_map

The OMOP ETL reads OHDSI's own `source_to_concept_map` (OMOP CDM 5.4). This module
does not redefine it. `sql/release_source_to_concept_map.sql` appends to it from
the mapping tables. The placeholders `@mappingDatabaseSchema` and
`@cdmDatabaseSchema` follow OHDSI's SqlRender convention.

**Released:** `APPROVED` and `RETIRED` records with a `targetConceptId` and a
predicate of `skos:exactMatch` or `skos:broadMatch`. A `narrowMatch` would record
the source as something more specific than it is. `closeMatch` and `relatedMatch`
are not mappings to use in place of the source.

**Not released:** candidates, reviewed and rejected records, records without a
`targetConceptId`, and any record with `predicateModifier: Not`.

```mermaid
flowchart LR
  rec(["MappingRecord"]) --> st{"status is APPROVED<br/>or RETIRED?"}
  st -- yes --> pr{"predicate is exactMatch<br/>or broadMatch?"}
  pr -- yes --> ci{"targetConceptId<br/>is set?"}
  ci -- yes --> pm{"predicateModifier<br/>is empty?"}
  pm -- yes --> row(["one row in<br/>source_to_concept_map"])
  st -- no --> skip(["not released"])
  pr -- no --> skip
  ci -- no --> skip
  pm -- no --> skip
```

A released record gives one row. Each column comes from one slot, with a default
for two of them, except `invalid_reason`, which is derived from `status` and
`replacedBy`. The schema's limit on each slot is on the left, OHDSI's column type
on the right:

```mermaid
flowchart LR
  subgraph rec["MappingRecord"]
    sourceCode["sourceCode<br/>required, 1-50 chars"]
    sourceConceptId["sourceConceptId<br/>integer, optional"]
    sourceVocabulary["sourceVocabulary<br/>required, 1-20 chars"]
    sourceLabel["sourceLabel<br/>optional, 1-255 chars"]
    targetConceptId["targetConceptId<br/>integer, OMOP targets"]
    targetVocabulary["targetVocabulary<br/>required, 1-20 chars"]
    validFrom["validFrom<br/>date, required if released"]
    validTo["validTo<br/>date, optional"]
    status["status<br/>required"]
    replacedBy["replacedBy<br/>RETIRED only"]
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
  validFrom --> c7
  validTo -->|"2099-12-31 if empty"| c8
  status -->|"APPROVED: null"| c9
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
| `valid_start_date` | `validFrom` |
| `valid_end_date` | `validTo`, or 2099-12-31 for an open mapping |
| `invalid_reason` | null for `APPROVED`. For `RETIRED`: `U` with `replacedBy`, `D` without |

Each copied slot names its column in a `releasedAs` annotation, and
`make mappings-sql` checks that the query and the annotations agree.

The other slots are not released: `id`, the vocabulary versions, `predicate`,
`predicateModifier`, `targetCode`, `targetLabel`, `athenaRelease`, and the
evidence (`confidence`, `justification`, `mappingTool`, `mappingToolVersion`,
`author`, `reviewer`). A user of `source_to_concept_map` cannot tell an exact match
from a broad one. The predicate is kept in the mapping records and in the SSSOM
export.

OHDSI's `NOT NULL` columns and `varchar` lengths still apply when the release
inserts. A record that breaks them makes the whole release fail instead of being
dropped. The schema's rules and limits should keep such records out, so this is a
backstop.

## Expectations the schema cannot check

These need more than one record, or Athena, so LinkML rules cannot express them.
The release build must check them before it writes rows. None of them is
implemented yet.

### Replacement chains

`replacedBy` names a successor, which may itself be retired and replaced, forming
a chain. `source_to_concept_map` has no column for a successor. A replacement is
just another valid row for the same source code. So for every retired record with
`replacedBy`:

1. The successor must map the same `sourceCode` and `sourceVocabulary`. Otherwise
   the old source code has no valid row left, and its data goes unmapped even
   though its row says `U`.
2. The chain must end in a record that the release writes: `APPROVED`, an OMOP
   record, `exactMatch` or `broadMatch`. Otherwise `U` promises a replacement that
   is not in the release.
3. The chain must not loop.
4. If the ETL picks rows by event date (see below), the successor's `validFrom`
   must be the day after the retired record's `validTo`, with no gap or overlap.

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
- No `APPROVED` record may have the same source and target as a `REJECTED` one.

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
| `make mappings` | The examples and release cases against `MappingSet`, plus mutations of the release cases that must fail (each rule and limit) or pass (where each stops) | Yes |
| `make mappings-sql` | The generated Postgres tables (write and read back, rows they must reject), the release query against OHDSI's CDM v5.4.3 DDL, the release cases' expected rows, and that each length limit matches OHDSI's column | Yes, against a Postgres 17 service |

`make mappings-sql` needs a Postgres server and `psycopg2-binary`. Set
`MAPPINGS_DATABASE_URL` to the server, and `OHDSI_CDM_DDL` to a local copy of
OHDSI's DDL file to skip the download. It does not load Athena, so it does not
check the Athena expectations above.

## Not covered yet

- The chain, Athena and conflict checks above.
- Local concepts (ids of 2,000,000,000 and up) for local source codes. This would
  need a way to assign ids and a released `CONCEPT` table alongside
  `source_to_concept_map`.
- An SSSOM/TSV exporter.
