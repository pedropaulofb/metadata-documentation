# Documentation maintainer guide

This guide explains how to edit and build the Health-RI metadata specification. For reading and citation links, see the [repository overview](../README.md). For version preparation, saved specifications, and publication troubleshooting, see the [release guide](../releases/README.md).

## Source locations and editing rules

| Content | Location from the repository root | Maintenance |
|---------|-----------------------------------|-------------|
| Specification structure and publication metadata | `index.bs` | Edit the document configuration and includes here. |
| Narrative chapters | `src/chapter/*.md` | Edit explanatory documentation here. |
| Class descriptions | `src/class/*.md` | Edit class-level documentation here. |
| Property definitions | `src/linkml/consolidated-reference.yaml`, `src/linkml/vocabularies.yaml`, `src/linkml/SOURCE.json` | Pinned canonical Reference export, vocabulary presentation metadata, and source provenance; update together from the reviewed metadata release. |
| Vocabulary mappings and property links | `src/python/links.json` | Configuration used by the property-table generator. |
| Property tables | `src/property/*.html` | Generated from the Reference LinkML model; regenerate rather than edit manually. |
| Styling and presentation scripts | `src/table/*.md` | Included by Bikeshed. |
| Images and diagrams | `src/images/` | Maintain assets referenced by the specification. |
| Generator and version checker | `src/python/` | Python utilities and regression tests. |
| Publication workflow | `.github/workflows/publish.yml` | Builds and publishes the specification. |
| Version check workflow | `.github/workflows/version-consistency.yml` | Runs the regression suite, checks Reference property-table drift and validates current version references. |
| Rendered HTML | `index.html` | Generated output; do not edit manually. |
| Saved specifications | `releases/vX.Y.Z/` | Commit the HTML and required assets for each release; preserve published versions. |
| Deployed site | `gh-pages` branch | Generated publication output. |

Edit source files rather than generated HTML. Regenerate property tables when their pinned Reference input or generator configuration changes; narrative-only changes do not require regenerating them. Review generated differences before committing.

Run the commands below from the repository root.

## Generate property tables

For v2.1.0 and later, property tables are generated from the reviewed canonical
**Reference** LinkML schema, never from the derived FDP schema. Use Python 3.12:

```bash
python -m pip install -r src/python/requirements.txt
python src/python/LinkML_To_Html.py
python src/python/LinkML_To_Html.py --check
```

The generator reads `src/linkml/consolidated-reference.yaml` through SchemaView,
uses `src/linkml/vocabularies.yaml` for controlled-vocabulary presentation and
retains `src/python/links.json` for presentation links. Both pinned source files
are verified against `src/linkml/SOURCE.json` before any HTML is written.
The output remains `src/property/*.html`; `Resource` has no properties and no
table. The six-column display and Reference cardinalities are unchanged.

For coordinated updates within the documented version, use
[Reference synchronization](#coordinated-reference-synchronization). For a new
model release that requires maintainer changes, pin the exact reviewed
`dist/linkml/consolidated-reference.yaml` and `vocabularies/vocabularies.yaml`
from the metadata repository, update the source commit, version and both SHA-256
checksums in `SOURCE.json`, then regenerate, review, and commit the pins with
their generated tables. Do not edit the pinned YAML to make documentation-only
model changes. The model's authoritative edits belong in the metadata repository.
To preview a separate output directory, use `--output-dir PATH`; the
`--schema`, `--vocabularies`, and `--links` options select alternate paths while
the pinned Reference checks remain mandatory.

The former Excel workbooks, generator and migration evidence are preserved in
[Git history](https://github.com/pedropaulofb/metadata-documentation/tree/f6d37f29f3106730cf3ea618f7d88fb232d77e83). They are not required by the current documentation workflow.

```mermaid
flowchart TD
    changed{"Property source changed?"}
    changed -->|"Pinned Reference or configuration"| generate["Generate tables from Reference LinkML"]
    generate --> review["Review generated table differences"]
    review --> commit["Commit pins and generated tables"]
    changed -->|"Narrative only"| build["Build without regenerating tables"]
```

## Import versioned Reference diagrams

The metadata repository generates both PlantUML and Mermaid SVGs from the canonical Reference LinkML model. After pinning the matching Reference export, import the diagram bundle from a read-only metadata checkout at the verified generation commit (or an externally verified release directory):

```bash
METADATA_ROOT=/path/to/health-ri-metadata
METADATA_COMMIT=$(git -C "$METADATA_ROOT" rev-parse HEAD)
python src/python/sync_diagrams.py --metadata-root "$METADATA_ROOT" \
  --repository pedropaulofb/health-ri-metadata --branch linkml/phase-5-cutover \
  --commit "$METADATA_COMMIT"
python src/python/sync_diagrams.py --check
```

The importer verifies the Reference checksum, manifest and every diagram, then writes versioned assets and a separate `SOURCE.json` in `src/images/diagrams/vX.Y.Z/`. Update the overview and class-section link pairs to use the current version. The documentation build never invokes either renderer. Keep historical image files and releases intact; links open the SVGs in another tab.

## Build and validate locally

Install Bikeshed and update its supporting data:

```bash
pipx install bikeshed
bikeshed update
```

Generate a preview and open it in a browser to check the text, tables, links, and images:

```bash
bikeshed spec index.bs preview.html
```

For a build without an output file:

```bash
bikeshed --dry-run spec index.bs
```

Run the existing version checker and Python regression tests:

```bash
python src/python/check_version_consistency.py
python -B -m pytest -v src/python/tests
```

The version checker compares the status version, UML heading, diagram provenance and all versioned link targets. Historical PNG-based fixtures retain the original checks. It does not check every release-related field. Review the remaining metadata using the [release checklist](../releases/README.md#prepare-and-save-a-version).

## Build and publication workflow

```mermaid
flowchart TD
    source["Edit chapters, classes, metadata, or assets"] --> validate["Build and validate locally"]
    tables["Generate tables after property source changes"] --> validate
    validate --> pr["Open a pull request to the working branch"]
    pr --> review{"Review outcome"}
    review -->|"Changes requested"| source
    review -->|"Approved"| release["Merge through the working branch and release into main"]
    release --> publish["Push to upstream main builds the latest page"]
    publish --> pages["Publish latest page, saved versions, and images to gh-pages"]
```

The [publication workflow](../.github/workflows/publish.yml) builds the specification for pull requests targeting `main`. A push to upstream `main` builds and publishes the latest specification, then copies committed saved versions and images to GitHub Pages. It does not regenerate property tables or saved version HTML. Pull requests targeting `v2.1` do not trigger that publication workflow; use a local build to preview them. The version consistency workflow runs the Python regression tests, checks generated Reference property tables for drift, validates imported Reference diagrams and checks current version references on pushes and pull requests.

## Reference resources

| Resource | Purpose |
|----------|---------|
| [Metadata repository](https://github.com/Health-RI/health-ri-metadata) | Schema artifacts, SHACL shapes, releases, and all issue tracking |
| [Bikeshed documentation](https://speced.github.io/bikeshed/) | Specification build tool |
| [DCAT 3](https://www.w3.org/TR/vocab-dcat-3/) | W3C Data Catalog Vocabulary |
| [DCAT-AP NL 3.0](https://docs.geostandaarden.nl/dcat/dcat-ap-nl30/) | Dutch DCAT application profile |
| [HealthDCAT-AP](https://healthdataeu.pages.code.europa.eu/healthdcat-ap/) | Health domain DCAT profile |

## Coordinated Reference synchronization

On the fork, the metadata regeneration workflow can prepare a documentation
PR after an accepted metadata revision passes CI; a manual HTML preview is
also available. The PR contains the exact Reference and vocabulary inputs,
versioned diagrams, their provenance, and regenerated HTML property tables.
It does not publish the site or modify historical releases.

To reproduce the synchronization locally, use a verified checkout of
`pedropaulofb/health-ri-metadata` at the intended branch head (fetch that
branch first; the checkout and fetched remote-tracking ref must both match
the nominated commit):

```bash
METADATA_ROOT=/path/to/health-ri-metadata
METADATA_COMMIT=$(git -C "$METADATA_ROOT" rev-parse HEAD)
python src/python/sync_reference.py --metadata-root "$METADATA_ROOT" \
  --branch linkml/phase-5-cutover --commit "$METADATA_COMMIT"
python src/python/LinkML_To_Html.py --check
python src/python/sync_diagrams.py --check
python src/python/check_version_consistency.py
python -m pytest -v src/python/tests
bikeshed --dry-run spec index.bs
```

The synchronizer verifies all manifest records against the actual committed
metadata artifacts, imports only the canonical Reference (never FDP), renders
in scratch and checks diagram links. It stops before writing if the model
version or class/table inventory differs from the current documentation.
Review and update the narrative, Bikeshed includes and release/version links
explicitly for those changes; then run the ordinary documented release process.
