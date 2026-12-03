"""Check that references between catalog items name items that exist.

Usage: python scripts/check_references.py CATALOG [SCHEMA]

CATALOG is the merged StandardsCatalog document from scripts/merge_data.py;
SCHEMA defaults to schema/standards.yaml. LinkML validation checks the type of a
reference but not that its target exists, so this script does. Every slot whose
range is a class the catalog collects (StandardEntry, DataCategory,
CoverageDomain, ...) holds ids, e.g. DataCategory.proposedStandards and
StandardEntry.alignedCategories; each id must belong to an item of that class.
Exits non-zero, listing each dangling reference, if any does not.
"""

import os
import sys

import yaml
from linkml_runtime.utils.schemaview import SchemaView

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    catalog_path = sys.argv[1]
    schema_path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "schema/standards.yaml")
    sv = SchemaView(schema_path)
    with open(catalog_path, encoding="utf-8") as f:
        catalog = yaml.safe_load(f) or {}

    # The catalog's collections: list attribute -> class of its items.
    root = next(c for c in sv.all_classes().values() if c.tree_root)
    collections = {
        s.name: s.range
        for s in sv.class_induced_slots(root.name)
        if s.range in sv.all_classes()
    }
    ids = {cls: {item["id"] for item in catalog.get(coll) or []} for coll, cls in collections.items()}

    errors = []
    for coll, cls in collections.items():
        refs = [s for s in sv.class_induced_slots(cls) if s.range in ids]
        for item in catalog.get(coll) or []:
            for slot in refs:
                values = item.get(slot.name)
                if values is None:
                    continue
                for value in values if isinstance(values, list) else [values]:
                    if value not in ids[slot.range]:
                        errors.append(
                            f"{coll}: {item['id']}.{slot.name} names {value!r}, "
                            f"which is not the id of any {slot.range}"
                        )

    for e in errors:
        print(e, file=sys.stderr)
    if errors:
        sys.exit(f"{len(errors)} dangling reference(s)")
    print(f"References OK ({', '.join(f'{len(v)} {k}' for k, v in ids.items())})")


if __name__ == "__main__":
    main()
