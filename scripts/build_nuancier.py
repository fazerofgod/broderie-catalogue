#!/usr/bin/env python3
"""Outil HORS EXÉCUTION : convertit chaque CSV de `data/nuanciers/sources/` en `data/nuanciers/brands/<slug>.json`.

Usage : python scripts/build_nuancier.py
La marque vient de la première colonne de l'en-tête (« <Marque> Code »). Enrichissement optionnel par marque :
`sources/<slug>_enrich.json` : `brand_fields` (ligne, unité, spool_defaults) et `colors` {code: surcharge partielle}.
Les codes restent des chaînes (zéros de tête, alphanumériques : « 0101 », « B5200 »). Lignes invalides et doublons
sont ignorés avec un avertissement sur stderr.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.nuancier import FORMAT_NAME, FORMAT_VERSION, hue_group, slug_of  # noqa: E402

SRC = ROOT / "data" / "nuanciers" / "sources"
OUT = ROOT / "data" / "nuanciers" / "brands"
# Conditionnement déduit du nom de la ligne ; tout le reste reste à null (prudence). Madeira : voir son enrichissement.
PERLE = {"DMC Pearl Cotton", "Finca Perle"}
STRANDED = {"DMC", "DMC Coloris", "DMC Variegated", "DMC Variegated Floss", "Anchor", "Anchor Multicolour", "Cosmo",
            "Olympus", "Sullivans", "Dimensions", "J&P Coats", "Gamma", "Presencia", "PNK Kirov", "Unitas", "Luca-S",
            "Ariadna", "Rainbow Gallery Mandarin Floss"}


def default_spool(brand: str) -> dict:
    if brand in PERLE:
        return {"fiber": "Coton perlé", "plies": 1, "length_m": None}
    if brand in STRANDED:
        return {"fiber": "Coton", "plies": 6, "length_m": None}
    return {"fiber": None, "plies": None, "length_m": None}


def _warn(msg: str) -> None:
    print(f"AVERTISSEMENT {msg}", file=sys.stderr)


def build(csv_path: Path) -> dict:
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        first = (reader.fieldnames or [""])[0]
        if not first.endswith(" Code") or first == " Code":
            raise ValueError(f"{csv_path.name} : en-tête « <Marque> Code » attendu.")
        brand = first[:-len(" Code")].strip()
        enrich_path = csv_path.with_name(f"{slug_of(brand)}_enrich.json")
        enrich = json.loads(enrich_path.read_text(encoding="utf-8")) if enrich_path.exists() else {}
        over = enrich.get("colors", {})
        out = {"format": FORMAT_NAME, "version": FORMAT_VERSION, "brand": brand,
               "spool_defaults": default_spool(brand), **enrich.get("brand_fields", {}), "colors": []}
        seen = set()
        for n, row in enumerate(reader, 2):
            try:
                code = row[first].strip()
                name = row["Color Name"].strip()
                rgb = [int(row[k]) for k in ("R", "G", "B")]
                cmyk = [float(row[k]) for k in ("C", "M", "Y", "K")]
                if not code or not name or not all(0 <= v <= 255 for v in rgb):
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                _warn(f"{csv_path.name} ligne {n} ignorée (champ manquant ou invalide).")
                continue
            if code in seen:
                _warn(f"{csv_path.name} ligne {n} : code « {code} » en double, ignoré.")
                continue
            seen.add(code)
            color = {"code": code, "name": name, "hex": "#%02X%02X%02X" % tuple(rgb), "rgb": rgb, "cmyk": cmyk,
                     "hue_group": hue_group(tuple(rgb)), "dmc_equivalent": None, "spool": None, "details": {}}
            color.update(over.get(code, {}))
            out["colors"].append(color)
    return out


def main() -> None:
    for csv_path in sorted(SRC.glob("*.csv")):
        data = build(csv_path)
        dest = OUT / f"{slug_of(data['brand'])}.json"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{data['brand']} : {len(data['colors'])} couleurs -> {dest.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
