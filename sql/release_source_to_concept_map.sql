-- Release build: curated mapping records into OHDSI's source_to_concept_map (OMOP CDM 5.4).
--
-- Reads the tables the LinkML SQL generator makes from schema/mappings.yaml
-- (gen-sqltables --dialect postgresql) and the mapping_status view
-- (sql/mapping_status.sql) in @mappingDatabaseSchema, and inserts into
-- source_to_concept_map, created from OHDSI's own DDL, in @cdmDatabaseSchema.
-- Each release is a versioned build of the whole table, so the table must be
-- empty: the query does not replace rows, and OHDSI's table has no key that
-- would stop a second run duplicating them. Postgres. The placeholders follow OHDSI's SqlRender convention; replace them
-- before running.
--
-- Released: APPROVED, AUTO_APPROVED and RETIRED exactMatch and broadMatch records
-- with an OMOP target (targetConceptId set). Not released: CANDIDATE and
-- REJECTED records, records without targetConceptId, narrowMatch, closeMatch
-- and relatedMatch records (a narrowMatch would record the source as something
-- more specific than it is), and any record with predicateModifier Not. The
-- curation fields (predicate, confidence, author, justification, tool) and the
-- reviews are left out.
--
-- A column copied from a slot is the one the slot's releasedAs annotation names;
-- scripts/check_mappings_sql.py checks the two agree. Defaults and derived columns:
--   source_concept_id  sourceConceptId, or 0 when the source code has no Athena concept.
--   valid_start_date   the day the record was approved or auto-approved (approvedOn).
--   valid_end_date     the retirement's validTo, or 2099-12-31 for an open mapping.
--   invalid_reason     null unless RETIRED; then U with replacedBy, D without.
--
-- OHDSI's NOT NULL columns and varchar lengths apply, so the insert fails, rather
-- than dropping the record, if a released record has a code, vocabulary id or
-- label longer than the column allows, or was retired without ever being approved
-- or after a rejection (no approvedOn). The schema's patterns and the store's rules keep such records
-- out; this is the backstop.

INSERT INTO @cdmDatabaseSchema.source_to_concept_map (
  source_code,
  source_concept_id,
  source_vocabulary_id,
  source_code_description,
  target_concept_id,
  target_vocabulary_id,
  valid_start_date,
  valid_end_date,
  invalid_reason
)
SELECT
  r."sourceCode" AS source_code,
  COALESCE(r."sourceConceptId", 0) AS source_concept_id,
  r."sourceVocabulary" AS source_vocabulary_id,
  r."sourceLabel" AS source_code_description,
  r."targetConceptId" AS target_concept_id,
  r."targetVocabulary" AS target_vocabulary_id,
  s."approvedOn" AS valid_start_date,
  COALESCE(s."validTo", DATE '2099-12-31') AS valid_end_date,
  CASE WHEN s.status = 'RETIRED' THEN CASE WHEN s."replacedBy" IS NULL THEN 'D' ELSE 'U' END END AS invalid_reason
FROM @mappingDatabaseSchema."MappingRecord" AS r
JOIN @mappingDatabaseSchema.mapping_status AS s ON s.id = r.id
WHERE s.status IN ('APPROVED', 'AUTO_APPROVED', 'RETIRED')
  AND r.predicate IN ('skos:exactMatch', 'skos:broadMatch')
  AND r."targetConceptId" IS NOT NULL
  AND r."predicateModifier" IS NULL;
