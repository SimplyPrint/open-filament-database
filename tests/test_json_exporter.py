"""Tests for the JSON exporters (ofd/builder/exporters/json_exporter.py)."""

import gzip
import json

from ofd.builder.attribution import attribution_fields
from ofd.builder.exporters.json_exporter import (
    database_to_dict,
    export_all_json,
    export_json,
    export_ndjson,
    export_per_brand_json,
)
from ofd.builder.models import Database

VERSION = "2026.1.1"
GENERATED_AT = "2026-01-01T00:00:00Z"


def sample_db():
    db = Database(
        brands=[
            {
                "id": "b1",
                "slug": "acme",
                "name": "Acme",
                "logo": "logo.png",
                "directory_name": "acme",
                "origin": "AT",
            },
            {
                "id": "b2",
                "slug": "other",
                "name": "Other",
                "logo": "logo2.png",
                "directory_name": "other",
            },
        ],
        materials=[
            {"id": "m1", "brand_id": "b1", "material": "PLA", "slug": "PLA"},
            {"id": "m2", "brand_id": "b2", "material": "ABS", "slug": "ABS"},
            {"id": "m3", "brand_id": "orphan", "material": "PETG", "slug": "PETG"},
        ],
        filaments=[
            {"id": "f1", "brand_id": "b1", "material_id": "m1", "name": "Basic", "slug": "basic"}
        ],
        variants=[
            {
                "id": "v1",
                "filament_id": "f1",
                "name": "Red",
                "slug": "red",
                "color_hex": "#FF0000",
                "own_traits": {},
                "traits": {"silk": True},
            }
        ],
        sizes=[
            {
                "id": "s1",
                "variant_id": "v1",
                "filament_weight": 1000,
                "diameter": 1.75,
                "gtin": None,
            }
        ],
        stores=[
            {
                "id": "st1",
                "name": "Shop",
                "slug": "shop",
                "logo": "shop.png",
                "directory_name": "shop",
            }
        ],
        purchase_links=[
            {
                "id": "pl1",
                "size_id": "s1",
                "store_id": "st1",
                "url": "https://shop.example/red",
            }
        ],
    )
    return db


def test_database_to_dict_includes_metadata_and_exported_entities():
    db = sample_db()

    data = database_to_dict(db, VERSION, GENERATED_AT)

    assert data["version"] == VERSION
    assert data["generated_at"] == GENERATED_AT
    assert data["license"] == attribution_fields()["license"]
    assert data["attribution"] == attribution_fields()["attribution"]
    assert data["brands"] == [
        {
            "id": "b1",
            "slug": "acme",
            "name": "Acme",
            "logo_name": "logo.png",
            "origin": "AT",
        },
        {
            "id": "b2",
            "slug": "other",
            "name": "Other",
            "logo_name": "logo2.png",
        },
    ]
    assert data["materials"] == [
        {"id": "m1", "brand_id": "b1", "material": "PLA", "slug": "PLA"},
        {"id": "m2", "brand_id": "b2", "material": "ABS", "slug": "ABS"},
        {"id": "m3", "brand_id": "orphan", "material": "PETG", "slug": "PETG"},
    ]
    assert data["filaments"] == [
        {"id": "f1", "brand_id": "b1", "material_id": "m1", "name": "Basic", "slug": "basic"}
    ]
    assert data["variants"] == [
        {
            "id": "v1",
            "filament_id": "f1",
            "name": "Red",
            "slug": "red",
            "color_hex": "#FF0000",
            "traits": {"silk": True},
        }
    ]
    assert data["sizes"] == [
        {"id": "s1", "variant_id": "v1", "filament_weight": 1000, "diameter": 1.75}
    ]
    assert data["stores"] == [
        {"id": "st1", "name": "Shop", "slug": "shop", "logo_name": "shop.png"}
    ]
    assert data["purchase_links"] == [
        {
            "id": "pl1",
            "size_id": "s1",
            "store_id": "st1",
            "url": "https://shop.example/red",
        }
    ]


def test_export_all_json_writes_plain_and_gzip_with_unicode(tmp_path, capsys):
    db = Database(brands=[{"id": "b1", "slug": "acme", "name": "Grün"}])

    export_all_json(db, str(tmp_path), VERSION, GENERATED_AT)

    plain_path = tmp_path / "json" / "all.json"
    gz_path = tmp_path / "json" / "all.json.gz"
    plain_text = plain_path.read_text(encoding="utf-8")
    assert "Grün" in plain_text
    assert json.loads(plain_text) == database_to_dict(db, VERSION, GENERATED_AT)
    with gzip.open(gz_path, "rt", encoding="utf-8") as f:
        assert json.load(f) == database_to_dict(db, VERSION, GENERATED_AT)
    output = capsys.readouterr().out
    assert f"  Written: {plain_path}" in output
    assert f"  Written: {gz_path}" in output


def test_export_ndjson_writes_meta_then_each_entity_type(tmp_path):
    db = sample_db()

    export_ndjson(db, str(tmp_path), VERSION, GENERATED_AT)

    lines = [
        json.loads(line)
        for line in (tmp_path / "json" / "all.ndjson").read_text(encoding="utf-8").splitlines()
    ]
    assert lines[0] == {
        "_type": "meta",
        "version": VERSION,
        "generated_at": GENERATED_AT,
        **attribution_fields(),
    }
    assert [line["_type"] for line in lines[1:]] == [
        "brand",
        "brand",
        "material",
        "material",
        "material",
        "filament",
        "variant",
        "size",
        "store",
        "purchase_link",
    ]
    assert lines[1]["id"] == "b1"
    assert lines[1]["logo_name"] == "logo.png"
    assert "directory_name" not in lines[1]
    assert "own_traits" not in lines[7]
    assert lines[-1]["url"] == "https://shop.example/red"


def test_export_ndjson_with_empty_database_writes_only_meta(tmp_path):
    export_ndjson(Database(), str(tmp_path), VERSION, GENERATED_AT)

    lines = (tmp_path / "json" / "all.ndjson").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["_type"] == "meta"


def test_export_per_brand_json_filters_entities_and_writes_index(tmp_path, capsys):
    db = sample_db()
    db.materials.append({"id": "m4", "brand_id": "b2", "material": "TPU", "slug": "TPU"})
    db.filaments.append(
        {"id": "f2", "brand_id": "b2", "material_id": "m2", "name": "ABS", "slug": "abs"}
    )
    db.variants.append(
        {
            "id": "v2",
            "filament_id": "f2",
            "name": "Blue",
            "slug": "blue",
            "color_hex": "#0000FF",
        }
    )
    db.sizes.append({"id": "s2", "variant_id": "v2", "filament_weight": 750, "diameter": 1.75})
    db.purchase_links.append(
        {
            "id": "pl2",
            "size_id": "s2",
            "store_id": "st1",
            "url": "https://shop.example/blue",
        }
    )

    export_per_brand_json(db, str(tmp_path), VERSION, GENERATED_AT)

    brands_dir = tmp_path / "json" / "brands"
    acme = json.loads((brands_dir / "acme.json").read_text(encoding="utf-8"))
    assert acme["version"] == VERSION
    assert acme["generated_at"] == GENERATED_AT
    assert acme["brand"]["id"] == "b1"
    assert acme["brand"]["logo_name"] == "logo.png"
    assert [m["id"] for m in acme["materials"]] == ["m1"]
    assert [f["id"] for f in acme["filaments"]] == ["f1"]
    assert [v["id"] for v in acme["variants"]] == ["v1"]
    assert [s["id"] for s in acme["sizes"]] == ["s1"]
    assert [pl["id"] for pl in acme["purchase_links"]] == ["pl1"]

    other = json.loads((brands_dir / "other.json").read_text(encoding="utf-8"))
    assert [m["id"] for m in other["materials"]] == ["m2", "m4"]
    assert [f["id"] for f in other["filaments"]] == ["f2"]
    assert [v["id"] for v in other["variants"]] == ["v2"]
    assert [s["id"] for s in other["sizes"]] == ["s2"]
    assert [pl["id"] for pl in other["purchase_links"]] == ["pl2"]

    index = json.loads((brands_dir / "index.json").read_text(encoding="utf-8"))
    assert index == {
        "version": VERSION,
        "generated_at": GENERATED_AT,
        "brands": [
            {"id": "b1", "name": "Acme", "slug": "acme", "path": "brands/acme.json"},
            {"id": "b2", "name": "Other", "slug": "other", "path": "brands/other.json"},
        ],
    }
    assert f"and {len(db.brands)} brand files" in capsys.readouterr().out


def test_export_json_runs_all_json_exporters(tmp_path):
    export_json(sample_db(), str(tmp_path), VERSION, GENERATED_AT)

    assert (tmp_path / "json" / "all.json").is_file()
    assert (tmp_path / "json" / "all.json.gz").is_file()
    assert (tmp_path / "json" / "all.ndjson").is_file()
    assert (tmp_path / "json" / "brands" / "index.json").is_file()
    assert (tmp_path / "json" / "brands" / "acme.json").is_file()
