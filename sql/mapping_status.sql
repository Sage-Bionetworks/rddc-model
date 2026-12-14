-- Status of each mapping record, computed from its reviews, retirement and
-- auto-approval policy.
--
-- Creates the view mapping_status in @mappingDatabaseSchema, over the tables the
-- LinkML SQL generator makes from schema/mappings.yaml. Postgres. The placeholder
-- follows OHDSI's SqlRender convention; replace it before running.
--
-- A review counts only if its reviewer is not an author of the record, and each
-- reviewer counts once. The policy in force for a record is the
-- AutoApprovalPolicy for its mappingTool and mappingToolVersion with the latest
-- validFrom on or before its mappingDate. Then, the first that holds:
--   RETIRED        the record has a retirement
--   REJECTED       a counted review rejects it
--   APPROVED       two counted reviewers approve it
--   AUTO_APPROVED  its confidence is at least the minimumConfidence of the policy
--                  in force (a policy without one auto-approves nothing)
--   REVIEWED       one counted reviewer approves it
--   CANDIDATE      none of these
--
-- Columns: id, status, approvals (counted reviewers who approve), approvedOn (the
-- day the record became approved or auto-approved, null if it never did: its
-- mappingDate if the policy in force covers it, else the day of the second counted
-- reviewer's first approval, whichever is earlier), and validTo and replacedBy
-- from the retirement.
--
-- The view does not check that the entries make sense together: a retirement of a
-- record that was never approved, or a rejection after approval. Such a record
-- shows as RETIRED or REJECTED, and docs/mapping_records.md lists these as things
-- the store must not allow.

CREATE VIEW @mappingDatabaseSchema.mapping_status AS
WITH counted AS (
  SELECT v.mapping, v.reviewer, v.decision, v."reviewDate"
  FROM @mappingDatabaseSchema."MappingReview" AS v
  WHERE NOT EXISTS (
    SELECT 1 FROM @mappingDatabaseSchema."MappingRecord_author" AS a
    WHERE a."MappingRecord_id" = v.mapping AND a.author = v.reviewer
  )
),
first_approval AS (
  SELECT mapping, reviewer, min("reviewDate") AS day
  FROM counted
  WHERE decision = 'APPROVE'
  GROUP BY mapping, reviewer
),
approval AS (
  SELECT mapping, count(*) AS approvals, (array_agg(day ORDER BY day))[2] AS day
  FROM first_approval
  GROUP BY mapping
),
rejection AS (
  SELECT DISTINCT mapping FROM counted WHERE decision = 'REJECT'
),
policy AS (
  SELECT DISTINCT ON (r.id) r.id AS mapping, p."minimumConfidence"
  FROM @mappingDatabaseSchema."MappingRecord" AS r
  JOIN @mappingDatabaseSchema."AutoApprovalPolicy" AS p
    ON p."mappingTool" = r."mappingTool"
   AND p."mappingToolVersion" = r."mappingToolVersion"
   AND p."validFrom" <= r."mappingDate"
  ORDER BY r.id, p."validFrom" DESC
),
covered AS (
  SELECT r.id AS mapping, r."mappingDate" AS day
  FROM @mappingDatabaseSchema."MappingRecord" AS r
  JOIN policy AS p ON p.mapping = r.id
  WHERE r.confidence >= p."minimumConfidence"
)
SELECT
  r.id,
  CASE
    WHEN t.mapping IS NOT NULL THEN 'RETIRED'
    WHEN j.mapping IS NOT NULL THEN 'REJECTED'
    WHEN a.approvals >= 2 THEN 'APPROVED'
    WHEN c.mapping IS NOT NULL THEN 'AUTO_APPROVED'
    WHEN a.approvals = 1 THEN 'REVIEWED'
    ELSE 'CANDIDATE'
  END AS status,
  coalesce(a.approvals, 0) AS approvals,
  least(c.day, a.day) AS "approvedOn",
  t."validTo",
  t."replacedBy"
FROM @mappingDatabaseSchema."MappingRecord" AS r
LEFT JOIN approval AS a ON a.mapping = r.id
LEFT JOIN rejection AS j ON j.mapping = r.id
LEFT JOIN covered AS c ON c.mapping = r.id
LEFT JOIN @mappingDatabaseSchema."MappingRetirement" AS t ON t.mapping = r.id;
