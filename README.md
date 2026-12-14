# RDDC data model

This repository defines the Rare Disease Data Commons (RDDC) data model in
LinkML, with examples and the documentation site. The schema defines the fields
and validation rules. Tools live in separate repositories and use tagged releases
of this model.

It holds three parts, used by different RDDC components:

- **Deposit sidecar** (`schema/rddc_sidecar.yaml`, `schema/data.yaml`,
  `schema/core.yaml`): describes a data deposit and its files. Used at intake.
- **Standards registry** (`schema/standards.yaml`, `src/data/`): the standards
  considered for incoming clinical data. See [Standards Registry](#standards-registry).
- **Curated term mappings** (`schema/mappings.yaml`): a specialized module for
  processing and harmonization. See [Curated term mappings](#curated-term-mappings).

A sidecar describes one data deposit. It is a JSON-LD document and a valid
[Croissant 1.1](https://docs.mlcommons.org/croissant/docs/croissant-spec-1.1.html)
dataset, extended with RDDC terms. Every file is a `cr:FileObject` and every
file set a `cr:FileSet`. The RDDC class (`rddc:FhirNdjsonFile`,
`rddc:OmopCdmInstance`, ...) goes in `additionalType` and determines the
required fields. The model uses existing Croissant property names where possible. Its
RDDC fields use camelCase in the `rddc:` namespace.

`schema/standards.yaml` (`rddc-standards`) is a registry of the standards
(ontologies, terminologies, classifications, data models and exchange schemas)
considered for incoming RDDC clinical data. For each standard it records where it
comes from, how its files can be downloaded automatically, how it is licensed and
released, and which data categories and coverage domains it can represent.

| Path | What |
| --- | --- |
| `schema/rddc_sidecar.yaml` | LinkML module for the sidecar and the per-source descriptor (schema version 0.1.0) |
| `schema/data.yaml` | LinkML module with the file classes: `FileObject`, with the fields every file has (`contentUrl`, `contentSize`, `encodingFormat`, `md5`), and the data file classes (`DataFile` and subclasses) with their class annotations: `modality`, `structure`, `fileSetClass`, `biometric`, `identifying` and the sensitivity flags the class fixes |
| `schema/core.yaml` | LinkML module with the shared identifier types, small supporting classes (references, external identifiers, extensions, sensitivity flags, value origins) and their slots, imported by the other two |
| `schema/croissant-1.1-context.json` | Croissant 1.1 JSON-LD context, vendored from mlcroissant 1.1.1 |
| `schema/generated/rddc_sidecar.context.jsonld` | Sidecar JSON-LD context: Croissant's plus the RDDC terms |
| `schema/generated/rddc_sidecar.schema.json` | Closed JSON Schema for the sidecar document |
| `schema/generated/rddc_source_descriptor.schema.json` | Closed JSON Schema for the source descriptor (plain JSON) |
| `examples/` | Example sidecars (deposit, withdrawal, C-CDA document set) and a source descriptor |
| `examples/data_files/valid.json` | One valid data file object per data class, checked by `make check` and shown on the site |
| `site/` | Documentation site sources: pages, recipe sidecars, template and assets. The data classes are documented here, generated from the schema |
| `site/slides.html` | Standalone ten-slide presentation on Croissant and the RDDC sidecar |
| `scripts/` | Context builder, example and data file checkers, class annotation checker, version checker, enum generator and site builder |
| `schema/standards.yaml` | LinkML schema for the registry. The root class is `StandardsCatalog` |
| `src/data/standards_registry.yaml` | One `StandardEntry` per standard (26: SNOMED CT, HPO, LOINC, MONDO, ...) |
| `src/data/data_categories.yaml` | One `DataCategory` per kind of incoming data (22), with the standards proposed for it |
| `src/data/coverage_domains.yaml` | The 46 `CoverageDomain`s, each in one of 7 domain groups |
| `scripts/merge_data.py` | Merges the data files into one `StandardsCatalog` document for validation |
| `scripts/check_references.py` | Checks that ids named in the merged catalog (`proposedStandards`, `alignedCategories`, ...) exist |
| `scripts/build_standards_table.py` | Generates `standards_table.md` (name, version, purpose, status) from the registry |
| `standards_table.md` | Generated summary table of the standards. Do not edit by hand |

## Build and check

```bash
pip install linkml
make schema     # JSON-LD context (also refreshed in examples/), then JSON Schemas
make check      # examples and data file objects against the JSON Schemas, plus must-fail mutations
make check CROISSANT_PY=/path/to/python-with-mlcroissant   # also Croissant validation
make lint       # linkml-lint, plus the class annotation check
make enums      # regenerate the FHIR resource type and OMOP table enums from HL7 and OHDSI
make site       # documentation and slides into site/dist (checks the recipes and data file examples first; CI builds it too)
```

The presentation is built at `site/dist/slides.html` and linked from the docs.
It includes its styles and script, so the downloaded HTML works offline.
Arrow keys navigate, F toggles fullscreen, and Print / PDF prints all ten slides.

The `rddc-sidecar` validator checks rules beyond JSON Schema: unique `@id`s
and subject identities, valid references, required subjects, no data files in
withdrawal or restriction batches, and the allowed `conformsTo` values.

CI builds the documentation site on every run and, when `main` passes every
check, deploys it to GitHub Pages at
<https://sage-bionetworks.github.io/rddc-model/>.

CI publishes the generated JSON Schemas, SHACL shapes and JSON-LD context as a
workflow artifact on every run and attaches them to the GitHub release of a
`v<major>.<minor>.<patch>` tag.

## Versioning

The schema follows semantic versioning from 1.0. It is still a draft and may
change before then. The version restarted at 0.1.0 when the model moved to
Croissant. Releases are git tags named `v<major>.<minor>.<patch>`; CI fails a
tag that does not match the modules' `version`, and `make check` fails if the
modules or the examples disagree on it.
Consumers such as [rddc-sidecar](../rddc-sidecar) fetch schema sources by tag,
never from the default branch.

## Consumers

- `rddc-sidecar`: generator and validator for deposit sidecars. Vendors the
  JSON Schema and Pydantic classes generated from `schema/rddc_sidecar.yaml`.

## Standards Registry

The YAML files under `src/data` are the source of truth. Edit them directly.

> As of November 30, 2026, this standards registry outlines the planned scope of standards to be supported through harmonization development. This repository will serve as the source of truth for the selected standards and their associated specifications. The registry will be maintained and updated as needed in response to future TA1 and TA2 data deliveries, and evolving harmonization needs.

### Standard entries

Every entry in `standards_registry.yaml` lists its fields in this order. Leave out
any field that does not apply.

| Group | Fields  |
| ----- | ------- |
| Identity | `id`, `abbreviation`, `name`, `bioregistryPrefix`, `standardType` |
| Access methods  | `directDownloadAccess`, `downloadApiAccess`(true/false) |
| Download  | `directDownloadUrls`, `authenticationRequired`, `authenticationType`, `releaseApiUrls`, `downloadApiUrls`, `versionSelectionMethod` |
| Formats and links | `dataFormats`, `otherUrls` (homepage first, then documentation) |
| Licensing and release | `accessRequirements`, `license` (SPDX), `licenseUrl`, `updateFrequency`, `releaseVersion`, `releaseDate` (YYYY-MM-DD) |
| Standard Relevance  | `selectionStatus`, `conformsToUrls`, `alignedCategories`, `coveredDomains` |
| Notes | `notes`, `comments` |

`standardType` is one of `ONTOLOGY`, `CLINICAL_TERMINOLOGY`, `CLASSIFICATION`, `NOMENCLATURE`, `UNIT_STANDARD`, `DATABASE`, `COMMON_DATA_MODEL` or `EXCHANGE_SCHEMA`.

`selectionStatus` is `SELECTED` or `UNDER_CONSIDERATION`. 

After editing the registry, run `python scripts/build_standards_table.py` to regenerate
`standards_table.md`; CI fails if the table is out of date.

### Download fields

These fields let a downloader fetch a standard's release files without a person.
Using MONDO as the example:

| Field | Purpose |
| ----- | ------- |
| `directDownloadUrls` | Persistent URLs resolving to the latest MONDO ontology files. |
| `releaseApiUrls`| Discover available releases, version identifiers, publication dates, and release assets. |
| `downloadApiUrls` | Retrieve a selected GitHub release asset using its dynamically discovered `asset_id`. Note: These are URI templates; before making a request, fill `{asset_id}` with the numeric ID from the `releaseApiUrls` response, or `{tag}` with the chosen release's tag name.|
| `authenticationRequired`| Whether downloading needs credentials. Absent means not yet checked. |
| `authenticationType` | The credential needed: `API_KEY` or `ACCOUNT_LOGIN`.  |
| `versionSelectionMethod` | How to find the current or a chosen release, such as `RELEASE_API` or `GITHUB_RELEASES`. `NOT_VERIFIED` means no release source is confirmed yet, so downloads should not be automated. |

### Standard Relevance & Links to Model

- `DataCategory.dataClasses` names the data file classes (`DataFile` subclasses,
  such as `IntakeFormFile`) that carry a category. It is filled only where the
  category and the class match one to one.
- `DataCategory.proposedStandards` refers to standards by their `id`, as
  `StandardEntry.alignedCategories` and `coveredDomains` refer to categories and
  domains. When you rename or remove one, update the files that refer to it too:
  `make data` (`scripts/check_references.py`) fails on a reference to an id
  that doesn't exist.
- Prefix names and URIs (`SNOMEDCT`, `LOINC`, `ORPHA`, `CHEMBL.COMPOUND`, ...) match
  `header.yaml`, except `sc` and `dct`, which follow Croissant as the sidecar does.

### Check

```bash
pip install "linkml==1.11.1"
linkml validate schema/standards.yaml # schema against the LinkML metamodel
linkml-lint --config .linkml-lint.yaml schema/standards.yaml
make data # the data: merges src/data/*.yaml and validates it as a StandardsCatalog
```

## Curated term mappings

`schema/mappings.yaml` (`rddc-mappings`) is a specialized module for the
processing and harmonization component, separate from the deposit sidecar. It
imports none of the other modules, and they do not use it. It records curated
mappings from source codes to standard terms. A `MappingSet` holds mapping
records (a source code mapped to a target term, with its evidence and
vocabulary versions), the reviews that approve or reject them, the retirements
that end them, and auto-approval policies for high-confidence tool output. Every
entry is written once and never changed; a record's status is computed from the
others. Slots follow SSSOM. Approved, auto-approved and retired records with an
OMOP target are released into OHDSI's own `source_to_concept_map` for the OMOP
ETL. The module is versioned and tagged with the rest of the repository.

[docs/mapping_records.md](docs/mapping_records.md) is the reference for
implementers of a curation store, a mapping tool or the release build, and for
users of the released table. It covers the entries, how status is computed,
what the schema and the Postgres tables check, the release, and the expectations
neither checks.

| Path | What |
| --- | --- |
| `schema/mappings.yaml` | The LinkML module. Slots that carry over to `source_to_concept_map` name their column in a `releasedAs` annotation |
| `sql/mapping_store.sql` | Store rules for the generated Postgres tables: entries are add-only, one retirement per record, one policy per tool version and day |
| `sql/mapping_status.sql` | The `mapping_status` view: each record's status and approval date |
| `sql/release_source_to_concept_map.sql` | Release query: approved, auto-approved and retired exact and broad matches with an OMOP target into `source_to_concept_map` (Postgres) |
| `examples/mappings/` | Example mapping sets |
| `tests/mappings/` | Release cases, with the status and released rows each must give |
| `scripts/check_mappings.py` | Validates the mapping sets, plus mutations that must fail or pass (`make mappings`) |
| `scripts/check_mappings_sql.py` | Checks the generated Postgres tables, store rules, status view and release against OHDSI's CDM v5.4.3 DDL (`make mappings-sql`) |
| `docs/mapping_records.md` | The module for implementers and users of the release |

### Check

```bash
pip install "linkml==1.11.1" psycopg2-binary
make mappings       # example mapping sets and release cases against MappingSet, plus mutations that must fail or pass
make mappings-sql   # Postgres tables, store rules, status view and the release into source_to_concept_map (needs a Postgres server; set MAPPINGS_DATABASE_URL)
```

CI runs both, `make mappings-sql` against a Postgres 17 service.

## Funding

This research was, in part, funded by the Advanced Research Projects Agency for Health (ARPA-H). The views and conclusions contained in this document are those of the authors and should not be interpreted as representing the official policies, either expressed or implied, of the United States Government.
