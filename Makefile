.PHONY: schema context check data mappings mappings-sql lint enums site

SCHEMA=schema/rddc_sidecar.yaml
# Interpreter with mlcroissant installed, for the Croissant half of `make check`.
CROISSANT_PY?=python3

# The data class schemas (JSON Schema and SHACL shapes) are published as on the
# data-classes branch; the sidecar's own JSON Schemas and context follow.
schema: context
	gen-json-schema --closed schema/data.yaml > schema/generated/data.schema.json
	gen-shacl schema/data.yaml > schema/generated/data.shacl.ttl
	gen-json-schema --closed $(SCHEMA) > schema/generated/rddc_sidecar.schema.json
	gen-json-schema --closed --top-class SourceDescriptor $(SCHEMA) > schema/generated/rddc_source_descriptor.schema.json

context:
	python3 scripts/build_context.py $(SCHEMA) schema/croissant-1.1-context.json \
		schema/generated/rddc_sidecar.context.jsonld examples/*.json

# Example sidecars and data file objects, plus mutations of them that must fail.
check:
	python3 scripts/check_data_files.py schema/data.yaml
	$(CROISSANT_PY) scripts/check_examples.py
	python3 scripts/check_version.py

# The catalog data: src/data/*.yaml merged into one StandardsCatalog document,
# validated, and checked for references to standards, categories or domains that don't exist.
CATALOG?=/tmp/rddc-catalog.yaml
data:
	python3 scripts/merge_data.py src/data > $(CATALOG)
	linkml validate -s schema/standards.yaml -C StandardsCatalog $(CATALOG)
	python3 scripts/check_references.py $(CATALOG)

# Example mapping sets and the release cases against the MappingSet class (rules and
# patterns included), plus mutations of the release cases that must fail or pass.
mappings:
	python3 scripts/check_mappings.py

# The mapping schema as Postgres tables (the LinkML SQL generator's Postgres DDL) with the
# store rules and status view in sql/, and the release query
# sql/release_source_to_concept_map.sql into OHDSI's own source_to_concept_map
# (CDM v5.4.3 DDL, downloaded and checksummed; OHDSI_CDM_DDL=<file> uses a local copy).
# Needs a Postgres server and psycopg2-binary; works in scratch Postgres schemas it drops.
MAPPINGS_DATABASE_URL?=postgresql+psycopg2://postgres:postgres@localhost:5432/postgres
mappings-sql:
	MAPPINGS_DATABASE_URL="$(MAPPINGS_DATABASE_URL)" python3 scripts/check_mappings_sql.py

lint:
	linkml-lint --config .linkml-lint.yaml header.yaml
	linkml-lint --config .linkml-lint.yaml schema/core.yaml
	linkml-lint --config .linkml-lint.yaml schema/data.yaml
	linkml-lint --config .linkml-lint.yaml $(SCHEMA)
	linkml-lint --config .linkml-lint.yaml schema/mappings.yaml
	python3 scripts/check_structure.py schema/data.yaml

# Documentation site into site/dist, including the data class pages; checks the
# recipes and data file examples first.
site:
	python3 scripts/build_site.py

# Regenerate the FHIR resource type and OMOP table enums from HL7 and OHDSI (downloads).
enums:
	python3 scripts/gen_enums.py
