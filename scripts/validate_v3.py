#!/usr/bin/env python3
"""Validate the generated v3 distribution against its schema.

Checks the JSON Schema subset used by catalog/v3/schema.json, then the
cross-file invariants: unique UIDs, every alias/relation/name points at an
existing object, at most one preferred designation per object, and the counts
and hashes in manifest.json.

Usage:
  python scripts/validate_v3.py
  python scripts/validate_v3.py --dir exports/v3
"""
import argparse
import hashlib
import json
import os
import re
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))
    return condition


def fail(name, detail):
    return check(name, False, detail)


def load_ndjson(path):
    with open(path, "r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def matches_type(value, expected):
    if expected == "null":
        return value is None
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "array":
        return isinstance(value, list)
    if expected == "object":
        return isinstance(value, dict)
    return True


def validate(value, schema, path):
    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        ok = any(matches_type(value, item) for item in types)
        if not ok:
            fail(path, f"expected {types}, got {type(value).__name__}")
            return
    if value is None:
        return
    if "enum" in schema and value not in schema["enum"]:
        fail(path, f"{value!r} not in {schema['enum']}")
    if "pattern" in schema and isinstance(value, str) and not re.search(schema["pattern"], value):
        fail(path, f"{value!r} does not match {schema['pattern']}")
    if "minimum" in schema and isinstance(value, (int, float)) and value < schema["minimum"]:
        fail(path, f"{value} < {schema['minimum']}")
    if "maximum" in schema and isinstance(value, (int, float)) and value > schema["maximum"]:
        fail(path, f"{value} > {schema['maximum']}")
    if "minLength" in schema and isinstance(value, str) and len(value) < schema["minLength"]:
        fail(path, f"{value!r} shorter than {schema['minLength']}")
    if "maxItems" in schema and isinstance(value, list) and len(value) > schema["maxItems"]:
        fail(path, f"{len(value)} items > {schema['maxItems']}")
    if "items" in schema and isinstance(value, list):
        for index, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{index}]")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                fail(path, f"missing required {name}")
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            for name in value:
                if name not in properties:
                    fail(path, f"unexpected {name}")
        for name, subschema in properties.items():
            if name in value:
                validate(value[name], subschema, f"{path}.{name}")


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", default=os.path.join(ROOT, "exports", "v3"))
    args = parser.parse_args()
    base = args.dir

    required = ["schema.json", "objects.ndjson", "aliases.ndjson", "relations.ndjson",
                "names.ndjson", "index.json", "manifest.json", "coverage.json"]
    missing = [name for name in required if not os.path.exists(os.path.join(base, name))]
    if missing:
        print("Missing:", ", ".join(missing))
        print("Run: python scripts/build_v3.py")
        return 1

    schema = json.load(open(os.path.join(base, "schema.json"), encoding="utf-8"))
    objects = load_ndjson(os.path.join(base, "objects.ndjson"))
    aliases = load_ndjson(os.path.join(base, "aliases.ndjson"))
    relations = load_ndjson(os.path.join(base, "relations.ndjson"))
    names = load_ndjson(os.path.join(base, "names.ndjson"))
    manifest = json.load(open(os.path.join(base, "manifest.json"), encoding="utf-8"))
    index = json.load(open(os.path.join(base, "index.json"), encoding="utf-8"))

    for item in objects:
        validate(item, schema, f"object {item.get('uid', '?')}")
    check("schema: no violations", not any(not ok for _, ok, _ in RESULTS))
    RESULTS[:] = []

    uid_set = {item["uid"] for item in objects}
    check("objects: unique UIDs", len(uid_set) == len(objects), f"{len(uid_set)} vs {len(objects)}")
    check("objects: display_name non-empty", all(item["display_name"] for item in objects))

    alias_uids = {item["uid"] for item in aliases}
    check("aliases: all UIDs exist", alias_uids <= uid_set, f"{len(alias_uids - uid_set)} dangling")
    per_object = {}
    for item in aliases:
        per_object[item["uid"]] = per_object.get(item["uid"], 0) + item["preferred"]
    check("aliases: at most one preferred", all(count <= 1 for count in per_object.values()),
          f"{sum(1 for count in per_object.values() if count > 1)} objects with 2+")

    relation_uids = {item["uid"] for item in relations}
    check("relations: all source UIDs exist", relation_uids <= uid_set)
    dangling = {item["target_uid"] for item in relations if item["target_uid"] and item["target_uid"] not in uid_set}
    check("relations: all resolved targets exist", not dangling, f"{len(dangling)} dangling")

    name_uids = {item["uid"] for item in names}
    check("names: all UIDs exist", name_uids <= uid_set)

    check("manifest: object count", manifest["counts"]["objects"] == len(objects),
          f"{manifest['counts']['objects']} vs {len(objects)}")
    check("manifest: alias count", manifest["counts"]["aliases"] == len(aliases))
    check("manifest: relation count", manifest["counts"]["relations"] == len(relations))
    check("manifest: name count", manifest["counts"]["names"] == len(names))

    for filename, info in manifest["files"].items():
        path = os.path.join(base, filename)
        if os.path.exists(path):
            check(f"manifest: {filename} bytes", os.path.getsize(path) == info["bytes"])
            check(f"manifest: {filename} sha256", sha256(path) == info["sha256"])

    check("index: field names match", index["fields"] == [
        "uid", "kind", "name", "aliases", "ra_deg", "dec_deg", "major_arcsec",
        "minor_arcsec", "pa_deg", "magnitude", "surface_brightness", "recommended",
        "constellation", "distance_ly"])
    check("index: same object count", len(index["rows"]) == len(objects))
    check("index: rows have every field", all(len(row) == len(index["fields"]) for row in index["rows"]))

    failed = [item for item in RESULTS if not item[1]]
    for name, ok, detail in RESULTS:
        print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail and not ok else ""))
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        return 1
    coverage = manifest["coverage"]
    print("coverage: " + ", ".join(
        f"{name} {stats.get('ratio', 0):.0%}" for name, stats in coverage.items()
        if isinstance(stats, dict) and "ratio" in stats
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
