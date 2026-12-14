-- Store rules for the mapping tables that the LinkML SQL generator does not write.
--
-- Run after the generated DDL (gen-sqltables --dialect postgresql
-- schema/mappings.yaml) in @mappingDatabaseSchema. Postgres. The placeholder
-- follows OHDSI's SqlRender convention; replace it before running.
--
-- 1. Mapping records, their authors, reviews, retirements and auto-approval
--    policies are written once and never changed or deleted: an UPDATE, DELETE or
--    TRUNCATE on those tables fails. MappingSet stays editable (its title, say);
--    it holds no mapping.
-- 2. A record has at most one retirement.
-- 3. A tool version has at most one auto-approval policy per validFrom, so the
--    policy in force on a day is never ambiguous.

CREATE FUNCTION @mappingDatabaseSchema.mapping_add_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% on %: mapping entries are written once and never changed or deleted',
    TG_OP, TG_TABLE_NAME
    USING ERRCODE = 'restrict_violation';
END
$$;

CREATE TRIGGER add_only BEFORE UPDATE OR DELETE ON @mappingDatabaseSchema."MappingRecord"
  FOR EACH ROW EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();
CREATE TRIGGER add_only_truncate BEFORE TRUNCATE ON @mappingDatabaseSchema."MappingRecord"
  FOR EACH STATEMENT EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();

CREATE TRIGGER add_only BEFORE UPDATE OR DELETE ON @mappingDatabaseSchema."MappingRecord_author"
  FOR EACH ROW EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();
CREATE TRIGGER add_only_truncate BEFORE TRUNCATE ON @mappingDatabaseSchema."MappingRecord_author"
  FOR EACH STATEMENT EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();

CREATE TRIGGER add_only BEFORE UPDATE OR DELETE ON @mappingDatabaseSchema."MappingReview"
  FOR EACH ROW EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();
CREATE TRIGGER add_only_truncate BEFORE TRUNCATE ON @mappingDatabaseSchema."MappingReview"
  FOR EACH STATEMENT EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();

CREATE TRIGGER add_only BEFORE UPDATE OR DELETE ON @mappingDatabaseSchema."MappingRetirement"
  FOR EACH ROW EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();
CREATE TRIGGER add_only_truncate BEFORE TRUNCATE ON @mappingDatabaseSchema."MappingRetirement"
  FOR EACH STATEMENT EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();

CREATE TRIGGER add_only BEFORE UPDATE OR DELETE ON @mappingDatabaseSchema."AutoApprovalPolicy"
  FOR EACH ROW EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();
CREATE TRIGGER add_only_truncate BEFORE TRUNCATE ON @mappingDatabaseSchema."AutoApprovalPolicy"
  FOR EACH STATEMENT EXECUTE FUNCTION @mappingDatabaseSchema.mapping_add_only();

CREATE UNIQUE INDEX auto_approval_policy_one_per_day
  ON @mappingDatabaseSchema."AutoApprovalPolicy" ("mappingTool", "mappingToolVersion", "validFrom");

CREATE UNIQUE INDEX mapping_retirement_one_per_record
  ON @mappingDatabaseSchema."MappingRetirement" (mapping);
