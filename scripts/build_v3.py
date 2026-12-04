#!/usr/bin/env python3
"""Build the v3 distribution of the catalog from the canonical v2 CSVs.

The v2 CSVs stay the source of truth. This script only emits a typed,
normalized view for consumers that want one:

  exports/v3/objects.ndjson     one object per line, null instead of 0/-
  exports/v3/objects.csv        the same objects, flat and human-readable
  exports/v3/aliases.ndjson     one designation per line (uid, catalog, key)
  exports/v3/aliases.csv
  exports/v3/relations.ndjson   related stars, neighbours, cluster members
  exports/v3/relations.csv
  exports/v3/names.ndjson       one localized name per line (uid, locale, name)
  exports/v3/names.csv
  exports/v3/index.json         compact search index with named fields
  exports/v3/manifest.json      version, counts, hashes, coverage
  exports/v3/coverage.json      fill rate per field
  exports/v3/schema.json        copy of catalog/v3/schema.json

Usage:
  python scripts/build_v3.py
  python scripts/build_v3.py --out exports/v3
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOG = os.path.join(ROOT, "catalog")
TRANSLATIONS = os.path.join(CATALOG, "translations")
SCHEMA = os.path.join(CATALOG, "v3", "schema.json")

DATASETS = [
    ("nebulae", "N", "nebula"),
    ("galaxies", "G", "galaxy"),
    ("star_clusters", "SC", "cluster"),
    ("galaxy_clusters", "GC", "galaxy_cluster"),
    ("stars", "S", "star"),
    ("extrema", "X", "extrema"),
]

KIND_TYPES = {
    "nebulae": {
        "DARK_NEBULA": "dark",
        "EMISSION_NEBULA": "emission",
        "PLANETARY_NEBULA": "planetary",
        "NEBULA": "nebula",
        "REFLECTION_NEBULA": "reflection",
    },
    "galaxies": {
        "SPIRAL_GALAXY": "spiral",
        "LENTICULAR_GALAXY": "lenticular",
        "ELLIPTICAL_GALAXY": "elliptical",
        "GALAXY": "galaxy",
        "IRREGULAR_GALAXY": "irregular",
        "INTERACTING_GALAXY": "interacting",
    },
    "star_clusters": {
        "OPEN_CLUSTER": "open",
        "GLOBULAR_CLUSTER": "globular",
    },
    "galaxy_clusters": {
        "GALAXY_GROUP": "group",
        "GALAXY_CLUSTER": "cluster",
    },
    "extrema": {
        "BLACK_HOLE": "black_hole",
        "QUASAR": "quasar",
        "BLAZAR": "blazar",
        "NEUTRON_STAR": "neutron_star",
        "EXOPLANET": "exoplanet",
        "STAR_RECORD": "star_record",
    },
}

CONSTELLATIONS = {
    "Andromeda": "And", "Antlia": "Ant", "Apus": "Aps", "Aquarius": "Aqr",
    "Aquila": "Aql", "Ara": "Ara", "Aries": "Ari", "Auriga": "Aur",
    "Boötes": "Boo", "Bootes": "Boo", "Caelum": "Cae", "Camelopardalis": "Cam",
    "Cancer": "Cnc", "Canes Venatici": "CVn", "Canis Major": "CMa",
    "Canis Minor": "CMi", "Capricornus": "Cap", "Carina": "Car",
    "Cassiopeia": "Cas", "Centaurus": "Cen", "Cepheus": "Cep", "Cetus": "Cet",
    "Chamaeleon": "Cha", "Circinus": "Cir", "Columba": "Col",
    "Coma Berenices": "Com", "Corona Australis": "CrA", "Corona Borealis": "CrB",
    "Corvus": "Crv", "Crater": "Crt", "Crux": "Cru", "Cygnus": "Cyg",
    "Delphinus": "Del", "Dorado": "Dor", "Draco": "Dra", "Equuleus": "Equ",
    "Eridanus": "Eri", "Fornax": "For", "Gemini": "Gem", "Grus": "Gru",
    "Hercules": "Her", "Horologium": "Hor", "Hydra": "Hya",
    "Hydrus": "Hyi", "Indus": "Ind", "Lacerta": "Lac", "Leo": "Leo",
    "Leo Minor": "LMi", "Lepus": "Lep", "Libra": "Lib", "Lupus": "Lup",
    "Lynx": "Lyn", "Lyra": "Lyr", "Mensa": "Men", "Microscopium": "Mic",
    "Monoceros": "Mon", "Musca": "Mus", "Norma": "Nor", "Octans": "Oct",
    "Ophiuchus": "Oph", "Orion": "Ori", "Pavo": "Pav", "Pegasus": "Peg",
    "Perseus": "Per", "Phoenix": "Phe", "Pictor": "Pic", "Pisces": "Psc",
    "Piscis Austrinus": "PsA", "Puppis": "Pup", "Pyxis": "Pyx",
    "Reticulum": "Ret", "Sagitta": "Sge", "Sagittarius": "Sgr",
    "Scorpius": "Sco", "Sculptor": "Scl", "Scutum": "Sct", "Serpens": "Ser",
    "Sextans": "Sex", "Taurus": "Tau", "Telescopium": "Tel",
    "Triangulum": "Tri", "Triangulum Australe": "TrA", "Tucana": "Tuc",
    "Ursa Major": "UMa", "Ursa Minor": "UMi", "Vela": "Vel", "Virgo": "Vir",
    "Volans": "Vol", "Vulpecula": "Vul",
}

# Long catalog names found in Other_Names, normalized to the short label the
# rest of the project uses.
CATALOG_LABELS = {
    "barnard": "B", "collinder": "Cr", "melotte": "Mel", "sharpless": "Sh2",
    "caldwell": "C", "gliese": "Gl", "van den bergh": "vdB",
    "van den bergh-hagen": "vdB-H", "vdbergh-hagen": "vdB-H",
    "vdberghhagen": "vdB-H", "gaia dr3": "Gaia", "gaia dr2": "Gaia",
    "gaia dr1": "Gaia", "gaia": "Gaia",
}

GREEK = {
    "Alp", "Bet", "Gam", "Del", "Eps", "Zet", "Eta", "The", "Iot", "Kap",
    "Lam", "Mu", "Nu", "Xi", "Omi", "Pi", "Rho", "Sig", "Tau", "Ups", "Phi",
    "Chi", "Psi", "Ome",
}
BAYER = re.compile(r"^(\d+)?(" + "|".join(sorted(GREEK)) + r")\s+([A-Z][a-z]{2})$")

# Families that must win over their shorter prefix (B2 is not Barnard 2).
MULTI_PREFIXES = [
    ("van den Bergh-Hagen", "vdB-H"),
    ("van den Bergh", "vdB"),
    ("vdBergh-Hagen", "vdB-H"),
    ("Gaia DR3", "Gaia"),
    ("Gaia DR2", "Gaia"),
    ("Gaia DR1", "Gaia"),
    ("2MASS", "2MASS"),
    ("MCG", "MCG"),
    ("UGC", "UGC"),
    ("UGCA", "UGCA"),
    ("PGC", "PGC"),
    ("ESO", "ESO"),
    ("IRAS", "IRAS"),
    ("MRK", "Mrk"),
    ("PKS", "PKS"),
    ("TXS", "TXS"),
    ("QSO", "QSO"),
    ("1ES", "1ES"),
    ("4U", "4U"),
    ("PSR", "PSR"),
    ("SNR", "SNR"),
    ("3C", "3C"),
    ("6DF", "6DF"),
    ("B2", "B2"),
    ("B3", "B3"),
]

# Preferred identifier for display when the object has no proper name.
COMPACT_PREFIXES = [
    "NGC", "IC", "Abell", "HCG", "UGC", "UGCA", "PGC", "ESO", "MCG", "MWSC",
    "HIP", "HD", "HR", "SAO", "IRAS", "Sh2", "LDN", "LBN", "Cr", "Mel", "Gl",
    "M", "C", "B", "X",
]

ALIAS_ORDER = [
    "M", "NGC", "IC", "C", "Sh2", "B", "LDN", "LBN", "Mel", "Cr", "PGC",
    "UGC", "UGCA", "MCG", "ESO", "Abell", "HCG", "vdB", "vdB-H", "MWSC",
    "ASCC", "Berkeley", "Ruprecht", "Trumpler", "Collinder", "Bayer",
    "HIP", "HD", "HR", "SAO", "Gl",
]


def read_csv(name):
    with open(os.path.join(CATALOG, name + ".csv"), newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def number(value):
    text = str(value or "").strip()
    if text in ("", "-", "nan", "None", "NaN"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def sentinel(value):
    """v2 writes 0 for unknown. v3 writes null."""
    parsed = number(value)
    return None if parsed == 0 else parsed


def clean(value):
    text = str(value or "").strip()
    return None if text in ("", "-") else text


def key(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def parse_alias(text):
    """Return (catalog, designation, key) or None when it is not a designation."""
    designation = " ".join(str(text).split())
    if not designation or designation == "-":
        return None
    match = BAYER.match(designation)
    if match:
        return "Bayer", designation, key(designation)
    for prefix, label in MULTI_PREFIXES:
        if designation.upper().startswith(prefix.upper()):
            rest = designation[len(prefix):].strip()
            if rest and (rest[0].isdigit() or rest[0] in "+-"):
                return label, designation, key(designation)
    token = designation.split()[0].rstrip(",")
    normalized = CATALOG_LABELS.get(token.lower())
    if normalized:
        return normalized, designation, key(designation)
    compact = re.match(
        r"^(" + "|".join(sorted(COMPACT_PREFIXES, key=len, reverse=True)) + r")(\d+[A-Za-z]?)$",
        designation,
    )
    if compact:
        return compact.group(1), designation, key(designation)
    if re.match(r"^Abell\s+S?\d+[A-Za-z]?$", designation, re.IGNORECASE):
        return "Abell", designation, key(designation)
    head, _, rest = designation.partition(" ")
    if (
        re.match(r"^[A-Za-z][A-Za-z0-9\-]*$", head)
        and rest
        and (rest[0].isdigit() or rest[0] in "+-")
    ):
        return head, designation, key(designation)
    return None


def distance_pc(ly, mly):
    if ly:
        return round(ly * 0.306601, 1)
    if mly:
        return round(mly * 1_000_000 * 0.306601, 0)
    return None


def best_months(ra_deg):
    if ra_deg is None:
        return []
    peak = int(round((9 + (ra_deg / 15) / 2))) % 12 or 12
    return [(peak - 2) % 12 + 1, peak, peak % 12 + 1]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json(path, payload):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))
        fh.write("\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=os.path.join(ROOT, "exports", "v3"))
    args = parser.parse_args()
    out = args.out
    os.makedirs(out, exist_ok=True)

    rows_by_dataset = {name: read_csv(name) for name, _, _ in DATASETS}
    translations = {}
    for name, _, _ in DATASETS:
        path = os.path.join(TRANSLATIONS, "translations_" + name + ".csv")
        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    translations[row["UID"]] = row

    objects = []
    aliases = []
    relations = []
    names = []
    name_index = {}

    # First pass: every designation and proper name, so relations can resolve.
    for name, _, kind in DATASETS:
        for row in rows_by_dataset[name]:
            uid = row["UID"].strip()
            for item in (row.get("Other_Names") or "").split(","):
                parsed = parse_alias(item)
                if not parsed:
                    continue
                if name == "galaxy_clusters" and parsed[0] not in ("Abell", "HCG"):
                    continue
                name_index.setdefault(parsed[2], uid)
            primary = clean(row.get("Primary_Name"))
            if primary:
                name_index.setdefault(key(primary), uid)

    for name, prefix, kind in DATASETS:
        for row in rows_by_dataset[name]:
            uid = row["UID"].strip()
            primary = clean(row.get("Primary_Name"))
            other_names = []
            object_aliases = []
            alias_records = {}
            members = []

            for item in (row.get("Other_Names") or "").split(","):
                text = item.strip()
                if not text or text == "-":
                    continue
                parsed = parse_alias(text)
                if not parsed:
                    other_names.append(" ".join(text.split()))
                    continue
                catalog, designation, alias_key = parsed
                if name == "galaxy_clusters" and catalog not in ("Abell", "HCG"):
                    members.append((designation, alias_key))
                    continue
                object_aliases.append({
                    "catalog": catalog,
                    "designation": designation,
                    "key": alias_key,
                })
                target = name_index.get(alias_key)
                record = {
                    "uid": uid,
                    "catalog": catalog,
                    "designation": designation,
                    "key": alias_key,
                    "preferred": 0,
                    "kind": kind,
                }
                aliases.append(record)
                alias_records[alias_key] = record

            # One preferred designation per object, in the project's usual order.
            preferred = None
            for catalog in ALIAS_ORDER:
                for alias in object_aliases:
                    if alias["catalog"] == catalog:
                        preferred = alias["key"]
                        break
                if preferred:
                    break
            if preferred:
                if preferred in alias_records:
                    alias_records[preferred]["preferred"] = 1

            display = primary
            if not display and other_names:
                display = other_names[0]
            if not display:
                for catalog in ALIAS_ORDER:
                    found = next(
                        (a for a in object_aliases if a["catalog"] == catalog), None
                    )
                    if found:
                        display = found["designation"]
                        break
            display = display or uid

            size_w = sentinel(row.get("Size_W_arcmin"))
            size_h = sentinel(row.get("Size_H_arcmin"))
            magnitude = sentinel(row.get("Magnitude"))
            sb = sentinel(row.get("Surface_Brightness"))
            ra = number(row.get("RA_deg"))
            dec = number(row.get("DEC_deg"))
            pa = sentinel(row.get("Position_Angle_deg"))
            constellation = clean(row.get("Constellation"))
            opacity = sentinel(row.get("Opacity"))
            spectral = clean(row.get("Type")) if name == "stars" else None
            subtype = KIND_TYPES.get(name, {}).get(row.get("Type") or row.get("Nebula_Type") or row.get("Extrema_Type"))
            distance = distance_pc(
                number(row.get("Distance_ly")), number(row.get("Distance_Mly"))
            )

            object_relations = []
            if name == "nebulae":
                related = clean(row.get("Related_Star"))
                if related:
                    object_relations.append({
                        "type": "related_star",
                        "target_uid": name_index.get(key(related)),
                        "target_name": related,
                    })
            elif name in ("galaxies", "star_clusters"):
                neighbor = clean(row.get("Neighbor_Star"))
                if neighbor:
                    object_relations.append({
                        "type": "neighbor_star",
                        "target_uid": name_index.get(key(neighbor)),
                        "target_name": neighbor,
                    })
            for designation, alias_key in members:
                target = name_index.get(alias_key)
                marker = target or "name:" + alias_key
                if marker in {item.get("target_uid") or "name:" + item["target_name"] for item in object_relations if item["type"] == "member"}:
                    continue
                object_relations.append({
                    "type": "member",
                    "target_uid": target,
                    "target_name": designation,
                })
            relations.extend([{**item, "uid": uid} for item in object_relations])

            objects.append({
                "uid": uid,
                "kind": kind,
                "subtype": subtype,
                "name": primary,
                "display_name": display,
                "other_names": other_names,
                "aliases": object_aliases,
                "position": {
                    "ra_deg": ra,
                    "dec_deg": dec,
                    "epoch": "J2000",
                    "frame": "ICRS",
                },
                "size": {
                    "major_arcsec": round(size_w * 60, 1) if size_w else None,
                    "minor_arcsec": round(size_h * 60, 1) if size_h else None,
                    "pa_deg": pa,
                },
                "photometry": {
                    "magnitude": magnitude,
                    "band": None,
                    "surface_brightness": sb,
                },
                "distance": {"value_pc": distance, "method": None},
                "constellation": {
                    "name": constellation,
                    "abbr": CONSTELLATIONS.get(constellation or "", None),
                },
                "physical": {
                    "opacity": opacity,
                    "spectral_type": spectral,
                },
                "recommended": int(number(row.get("Recommendation_Level")) or 0),
                "relations": object_relations,
                "planning": {"best_months": best_months(ra)},
                "source": {
                    "dataset": name,
                    "catalog_id": row.get("ID") or None,
                },
            })

            translation = translations.get(uid)
            if translation:
                for column, locale in (
                    ("Name_EN", "en"), ("Name_RO", "ro"), ("Name_DE", "de"),
                    ("Name_FR", "fr"), ("Name_ES", "es"), ("Name_IT", "it"),
                    ("Name_PT", "pt"), ("Name_PL", "pl"), ("Name_NL", "nl"),
                ):
                    value = clean(translation.get(column))
                    if value:
                        names.append({"uid": uid, "locale": locale, "name": value})

    objects.sort(key=lambda item: item["uid"])
    aliases.sort(key=lambda item: (item["uid"], item["catalog"], item["key"]))
    relations.sort(key=lambda item: (item["uid"], item["type"], item["target_name"]))
    names.sort(key=lambda item: (item["uid"], item["locale"]))

    # NDJSON: one record per line, so a client can stream either file.
    with open(os.path.join(out, "objects.ndjson"), "w", encoding="utf-8", newline="\n") as fh:
        for item in objects:
            fh.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    with open(os.path.join(out, "aliases.ndjson"), "w", encoding="utf-8", newline="\n") as fh:
        for item in aliases:
            fh.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    with open(os.path.join(out, "relations.ndjson"), "w", encoding="utf-8", newline="\n") as fh:
        for item in relations:
            fh.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    with open(os.path.join(out, "names.ndjson"), "w", encoding="utf-8", newline="\n") as fh:
        for item in names:
            fh.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")

    # Flat CSV: empty cell means unknown, never 0 or -.
    def write_csv(filename, header, records):
        with open(os.path.join(out, filename), "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(header)
            for record in records:
                writer.writerow(["" if record.get(column) is None else record.get(column) for column in header])

    write_csv(
        "objects.csv",
        [
            "uid", "kind", "subtype", "name", "display_name", "ra_deg", "dec_deg",
            "major_arcsec", "minor_arcsec", "pa_deg", "magnitude", "band",
            "surface_brightness", "distance_pc", "constellation", "constellation_abbr",
            "opacity", "spectral_type", "recommended", "source_dataset",
        ],
        [
            {
                "uid": item["uid"],
                "kind": item["kind"],
                "subtype": item["subtype"],
                "name": item["name"],
                "display_name": item["display_name"],
                "ra_deg": item["position"]["ra_deg"],
                "dec_deg": item["position"]["dec_deg"],
                "major_arcsec": item["size"]["major_arcsec"],
                "minor_arcsec": item["size"]["minor_arcsec"],
                "pa_deg": item["size"]["pa_deg"],
                "magnitude": item["photometry"]["magnitude"],
                "band": item["photometry"]["band"],
                "surface_brightness": item["photometry"]["surface_brightness"],
                "distance_pc": item["distance"]["value_pc"],
                "constellation": item["constellation"]["name"],
                "constellation_abbr": item["constellation"]["abbr"],
                "opacity": item["physical"]["opacity"],
                "spectral_type": item["physical"]["spectral_type"],
                "recommended": item["recommended"],
                "source_dataset": item["source"]["dataset"],
            }
            for item in objects
        ],
    )
    write_csv(
        "aliases.csv",
        ["uid", "catalog", "designation", "key", "preferred", "kind"],
        aliases,
    )
    write_csv(
        "relations.csv",
        ["uid", "type", "target_uid", "target_name"],
        relations,
    )
    write_csv(
        "names.csv",
        ["uid", "locale", "name"],
        names,
    )

    # Compact index for the site/app: named fields, proper types, no positional
    # array to memorise.
    fields = [
        "uid", "kind", "name", "aliases", "ra_deg", "dec_deg",
        "major_arcsec", "minor_arcsec", "pa_deg", "magnitude",
        "surface_brightness", "recommended", "constellation", "distance_ly",
    ]
    index_rows = []
    for item in objects:
        index_rows.append([
            item["uid"],
            item["kind"],
            item["display_name"],
            [alias["designation"] for alias in item["aliases"]],
            item["position"]["ra_deg"],
            item["position"]["dec_deg"],
            item["size"]["major_arcsec"],
            item["size"]["minor_arcsec"],
            item["size"]["pa_deg"],
            item["photometry"]["magnitude"],
            item["photometry"]["surface_brightness"],
            item["recommended"],
            item["constellation"]["abbr"],
            None if item["distance"]["value_pc"] is None else round(item["distance"]["value_pc"] / 0.306601, 1),
        ])
    write_json(os.path.join(out, "index.json"), {
        "schema_version": "3.0.0",
        "fields": fields,
        "rows": index_rows,
    })

    # Coverage: the honest answer to "how full is it".
    def filled(getter):
        return sum(1 for item in objects if getter(item) not in (None, "", [], 0))

    coverage = {
        "objects": len(objects),
        "name": {"count": filled(lambda item: item["name"])},
        "position": {
            "count": sum(
                1 for item in objects
                if item["position"]["ra_deg"] is not None and item["position"]["dec_deg"] is not None
            )
        },
        "size_major": {"count": filled(lambda item: item["size"]["major_arcsec"])},
        "magnitude": {"count": filled(lambda item: item["photometry"]["magnitude"])},
        "surface_brightness": {"count": filled(lambda item: item["photometry"]["surface_brightness"])},
        "distance": {"count": filled(lambda item: item["distance"]["value_pc"])},
        "pa": {"count": filled(lambda item: item["size"]["pa_deg"])},
        "aliases": {
            "count": len(aliases),
            "objects_with_alias": len({alias["uid"] for alias in aliases}),
        },
        "translations": {
            "count": len(names),
            "objects": len({name["uid"] for name in names}),
        },
    }
    for entry in coverage.values():
        if isinstance(entry, dict) and "count" in entry:
            entry["ratio"] = round(entry["count"] / len(objects), 4)
    coverage["aliases"]["ratio"] = round(coverage["aliases"]["objects_with_alias"] / len(objects), 4)
    coverage["translations"]["ratio"] = round(coverage["translations"]["objects"] / len(objects), 4)

    # Aggregate ratios hide the real gaps: 41k stars carry magnitudes and
    # distances, so the total looks healthy while nebulae/clusters do not.
    by_kind = {}
    kind_uids = {}
    for item in objects:
        kind_uids.setdefault(item["kind"], set()).add(item["uid"])
    translated = {}
    for name in names:
        for kind, uids in kind_uids.items():
            if name["uid"] in uids:
                translated.setdefault(kind, set()).add(name["uid"])
                break
    for kind in sorted({item["kind"] for item in objects}):
        subset = [item for item in objects if item["kind"] == kind]
        count = len(subset)
        def ratio(getter):
            return round(sum(1 for item in subset if getter(item) not in (None, "", [], 0)) / count, 4)
        by_kind[kind] = {
            "objects": count,
            "name": ratio(lambda item: item["name"]),
            "position": ratio(lambda item: item["position"]["ra_deg"] if item["position"]["dec_deg"] is not None else None),
            "size": ratio(lambda item: item["size"]["major_arcsec"]),
            "magnitude": ratio(lambda item: item["photometry"]["magnitude"]),
            "surface_brightness": ratio(lambda item: item["photometry"]["surface_brightness"]),
            "distance": ratio(lambda item: item["distance"]["value_pc"]),
            "pa": ratio(lambda item: item["size"]["pa_deg"]),
            "translations": round(len(translated.get(kind, set())) / count, 4),
        }
    coverage["by_kind"] = by_kind
    coverage["by_kind"] = by_kind
    write_json(os.path.join(out, "coverage.json"), coverage)

    # The schema is the contract; copy it next to the data.
    if os.path.exists(SCHEMA):
        with open(SCHEMA, "r", encoding="utf-8") as fh:
            schema = json.load(fh)
        write_json(os.path.join(out, "schema.json"), schema)

    files = {}
    for filename in ("objects.ndjson", "objects.csv", "aliases.ndjson", "aliases.csv",
                     "relations.ndjson", "relations.csv", "names.ndjson", "names.csv",
                     "index.json", "coverage.json"):
        path = os.path.join(out, filename)
        files[filename] = {"bytes": os.path.getsize(path), "sha256": sha256(path)}

    counts = {"objects": len(objects), "aliases": len(aliases), "relations": len(relations),
              "names": len(names)}
    by_kind = {}
    for item in objects:
        by_kind[item["kind"]] = by_kind.get(item["kind"], 0) + 1
    manifest = {
        "schema_version": "3.0.0",
        "catalog_version": "v2",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "cosmic_explorer/catalog (v2 CSVs)",
        "counts": counts,
        "by_kind": by_kind,
        "files": files,
        "coverage": coverage,
    }
    write_json(os.path.join(out, "manifest.json"), manifest)

    print(f"objects {len(objects)}  aliases {len(aliases)}  relations {len(relations)}  names {len(names)}")
    print(f"written to {out}")


if __name__ == "__main__":
    main()
