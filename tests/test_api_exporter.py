"""Tests for the static API exporter's schemas, logos and directory hierarchy."""

import json
import uuid

import jsonschema
import pytest

from ofd.builder.exporters.api_exporter import (
    export_api,
    export_brand_logos,
    export_material_defaults,
    export_schemas,
    export_store_logos,
    generate_logo_id,
    write_json,
)
from ofd.builder.models import Database


def make_db() -> Database:
    db = Database()
    db.brands = [
        {
            "id": "b1",
            "name": "Acme",
            "slug": "acme",
            "origin": "US",
            "website": "https://acme.example",
            "parent_brand_id": "parent",
            "directory_name": "acme",
            "logo": "logo.png",
            "uuid": "brand-uuid",
        },
        {
            "id": "b2",
            "name": "No Logo",
            "slug": "nologo",
            "origin": "DE",
            "directory_name": "nologo",
            "logo": "",
        },
    ]
    db.materials = [
        {"id": "m1", "brand_id": "b1", "material": "PLA", "slug": "PLA", "uuid": "mat-uuid"}
    ]
    db.filaments = [
        {"id": "f1", "material_id": "m1", "name": "Basic", "slug": "basic", "uuid": "fil-uuid"}
    ]
    db.variants = [
        {
            "id": "v1",
            "filament_id": "f1",
            "name": "Black",
            "slug": "black",
            "color_hex": "#000000",
            "color_hexes": ["#000000", "#111111"],
            "uuid": "var-uuid",
            "own_traits": {"finish": "matte"},
        }
    ]
    db.sizes = [
        {
            "id": "s1",
            "variant_id": "v1",
            "diameter": 1.75,
            "filament_weight": 1000,
            "gtin": "0123456789012",
        }
    ]
    db.purchase_links = [
        {
            "id": "pl1",
            "size_id": "s1",
            "store_id": "st1",
            "url": "https://shop.example/pla",
        }
    ]
    db.stores = [
        {
            "id": "st1",
            "name": "Shop",
            "slug": "shop",
            "storefront_url": "https://shop.example",
            "directory_name": "shop",
            "logo": "shop.svg",
            "ships_from": "US",
            "ships_to": ["US"],
        },
        {
            "id": "st2",
            "name": "No Logo Shop",
            "slug": "nologo_shop",
            "storefront_url": "https://shop2.example",
            "directory_name": "nologo_shop",
            "logo": "",
        },
    ]
    return db


def test_write_json_creates_parent_directories_and_keeps_unicode(tmp_path):
    target = tmp_path / "nested" / "dir" / "data.json"

    write_json(target, {"name": "Färg"})

    assert target.read_text(encoding="utf-8") == '{\n  "name": "Färg"\n}'


def test_generate_logo_id_is_deterministic_and_extracts_extension():
    first = generate_logo_id("Acme", "logo.png")
    second = generate_logo_id("Acme", "logo.png")
    other = generate_logo_id("Acme", "logo.svg")

    assert (
        first
        == second
        == ("Acme_logo_png_" + uuid.uuid5(uuid.NAMESPACE_DNS, "Acme:logo.png").hex[:8], "png")
    )
    assert other[1] == "svg"
    assert other[0] != first[0]


def _schema_tree(tmp_path):
    schemas = tmp_path / "schemas"
    schemas.mkdir()
    (schemas / "brand_schema.json").write_text(
        json.dumps(
            {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
                "title": "Brand",
            }
        ),
        encoding="utf-8",
    )
    (schemas / "trait_rules.json").write_text(
        json.dumps({"version": 1, "rules": []}), encoding="utf-8"
    )
    builder_schemas = tmp_path / "builder_schemas"
    builder_schemas.mkdir()
    (builder_schemas / "brand_logo_schema.json").write_text(
        json.dumps(
            {
                "$schema": "http://json-schema.org/draft-07/schema#",
                "type": "object",
                "title": "Brand Logo",
                "properties": {
                    "id": {"type": "string"},
                    "filename": {"type": "string"},
                },
                "required": ["id", "filename"],
                "additionalProperties": False,
            }
        ),
        encoding="utf-8",
    )
    (builder_schemas / "extra_schema.json").write_text(
        json.dumps({"type": "object", "title": "Extra"}), encoding="utf-8"
    )
    return schemas, builder_schemas


def test_export_schemas_copies_base_and_builder_schemas_and_leaves_out_trait_rules(tmp_path):
    schemas, builder_schemas = _schema_tree(tmp_path)
    api_path = tmp_path / "api"
    api_path.mkdir()

    count = export_schemas(api_path, schemas, builder_schemas, "2026.12.01", "2026-12-01T00:00:00Z")

    assert count == 3
    schemas_path = api_path / "schemas"
    assert (schemas_path / "brand_schema.json").exists()
    assert (schemas_path / "brand_logo_schema.json").read_text(encoding="utf-8") == (
        builder_schemas / "brand_logo_schema.json"
    ).read_text(encoding="utf-8")
    assert (schemas_path / "extra_schema.json").exists()
    assert not (schemas_path / "trait_rules.json").exists()

    index = json.loads((schemas_path / "index.json").read_text(encoding="utf-8"))
    assert index["version"] == "2026.12.01"
    assert index["generated_at"] == "2026-12-01T00:00:00Z"
    assert index["count"] == 3
    assert {entry["name"] for entry in index["schemas"]} == {
        "brand",
        "brand_logo",
        "extra",
    }
    assert {entry["file"] for entry in index["schemas"]} == {
        "brand_schema.json",
        "brand_logo_schema.json",
        "extra_schema.json",
    }


def test_export_schemas_without_builder_schemas_copies_base_schemas(tmp_path):
    schemas, _ = _schema_tree(tmp_path)
    api_path = tmp_path / "api"
    api_path.mkdir()

    count = export_schemas(api_path, schemas, None, "v1", "now")

    # Only the *_schema.json file in schemas/ is exported; trait_rules.json is not a schema.
    assert count == 1
    assert (api_path / "schemas" / "brand_schema.json").exists()
    index = json.loads((api_path / "schemas" / "index.json").read_text(encoding="utf-8"))
    assert index["schemas"] == [
        {"name": "brand", "file": "brand_schema.json", "path": "brand_schema.json"}
    ]


def test_export_brand_logos_copies_logo_and_skips_brands_without_one(tmp_path):
    db = make_db()
    data_dir = tmp_path / "data"
    (data_dir / "acme").mkdir(parents=True)
    (data_dir / "acme" / "logo.png").write_bytes(b"logo-bytes")
    api_path = tmp_path / "api"

    copied, mapping = export_brand_logos(db, api_path, data_dir)

    assert copied == 1
    logo_id, extension = generate_logo_id("Acme", "logo.png")
    assert mapping == {"b1": f"{logo_id}.{extension}"}
    logos_path = api_path / "brands" / "logo"
    assert (logos_path / f"{logo_id}.{extension}").read_bytes() == b"logo-bytes"
    metadata = json.loads((logos_path / f"{logo_id}.json").read_text(encoding="utf-8"))
    assert metadata == {
        "id": logo_id,
        "slug": logo_id,
        "brand_id": "b1",
        "brand_name": "Acme",
        "filename": "logo.png",
        "extension": "png",
        "logo_file": f"{logo_id}.{extension}",
    }
    index = json.loads((logos_path / "index.json").read_text(encoding="utf-8"))
    assert index == {
        "count": 1,
        "logos": [
            {
                "id": logo_id,
                "slug": logo_id,
                "brand_id": "b1",
                "brand_name": "Acme",
                "path": f"{logo_id}.json",
            }
        ],
    }


def test_export_brand_logos_fails_when_the_logo_file_is_missing(tmp_path):
    db = Database(
        brands=[
            {
                "id": "b1",
                "name": "Acme",
                "slug": "acme",
                "origin": "US",
                "directory_name": "acme",
                "logo": "missing.png",
            }
        ]
    )
    with pytest.raises(FileNotFoundError, match="Acme"):
        export_brand_logos(db, tmp_path / "api", tmp_path / "data")


def test_export_store_logos_copies_logo_and_skips_stores_without_one(tmp_path):
    db = make_db()
    stores_dir = tmp_path / "stores"
    (stores_dir / "shop").mkdir(parents=True)
    (stores_dir / "shop" / "shop.svg").write_text("<svg />", encoding="utf-8")
    api_path = tmp_path / "api"

    copied, mapping = export_store_logos(db, api_path, stores_dir)

    assert copied == 1
    logo_id, extension = generate_logo_id("Shop", "shop.svg")
    assert mapping == {"st1": f"{logo_id}.{extension}"}
    logos_path = api_path / "stores" / "logo"
    assert (logos_path / f"{logo_id}.{extension}").read_text(encoding="utf-8") == "<svg />"
    metadata = json.loads((logos_path / f"{logo_id}.json").read_text(encoding="utf-8"))
    assert metadata["store_id"] == "st1"
    assert metadata["store_name"] == "Shop"
    assert metadata["filename"] == "shop.svg"
    index = json.loads((logos_path / "index.json").read_text(encoding="utf-8"))
    assert index["count"] == 1
    assert index["logos"][0]["store_id"] == "st1"


def test_export_store_logos_fails_when_the_logo_file_is_missing(tmp_path):
    db = Database(
        stores=[
            {
                "id": "st1",
                "name": "Shop",
                "slug": "shop",
                "storefront_url": "https://shop.example",
                "directory_name": "shop",
                "logo": "missing.svg",
            }
        ]
    )
    with pytest.raises(FileNotFoundError, match="Shop"):
        export_store_logos(db, tmp_path / "api", tmp_path / "stores")


def test_export_material_defaults_returns_false_without_the_file(tmp_path):
    api_path = tmp_path / "api"
    api_path.mkdir()

    assert export_material_defaults(api_path, tmp_path / "reference", tmp_path / "schemas") is False
    assert not (api_path / "material-defaults.json").exists()


def test_export_material_defaults_copies_the_validated_file(tmp_path):
    reference = tmp_path / "reference"
    reference.mkdir()
    defaults = {"version": 1, "entries": []}
    (reference / "material_defaults.json").write_text(json.dumps(defaults), encoding="utf-8")
    schemas = tmp_path / "schemas"
    schemas.mkdir()
    (schemas / "material_defaults_schema.json").write_text(
        json.dumps({"type": "object", "required": ["version"]}), encoding="utf-8"
    )
    api_path = tmp_path / "api"
    api_path.mkdir()

    assert export_material_defaults(api_path, reference, schemas) is True
    assert json.loads((api_path / "material-defaults.json").read_text(encoding="utf-8")) == defaults


def test_export_material_defaults_rejects_invalid_contents(tmp_path):
    reference = tmp_path / "reference"
    reference.mkdir()
    (reference / "material_defaults.json").write_text("{}", encoding="utf-8")
    schemas = tmp_path / "schemas"
    schemas.mkdir()
    (schemas / "material_defaults_schema.json").write_text(
        json.dumps({"type": "object", "required": ["version"]}), encoding="utf-8"
    )

    with pytest.raises(jsonschema.ValidationError):
        export_material_defaults(tmp_path / "api", reference, schemas)


def test_export_material_defaults_copies_without_a_schema(tmp_path):
    reference = tmp_path / "reference"
    reference.mkdir()
    (reference / "material_defaults.json").write_text('{"entries": []}', encoding="utf-8")
    schemas = tmp_path / "schemas"
    schemas.mkdir()
    api_path = tmp_path / "api"
    api_path.mkdir()

    assert export_material_defaults(api_path, reference, schemas) is True
    assert (api_path / "material-defaults.json").exists()


def test_export_api_writes_the_full_hierarchy_and_advertises_written_endpoints(tmp_path):
    db = make_db()
    schemas, builder_schemas = _schema_tree(tmp_path)
    reference = tmp_path / "reference"
    reference.mkdir()
    (reference / "material_defaults.json").write_text(
        json.dumps({"version": 1, "entries": []}), encoding="utf-8"
    )
    data_dir = tmp_path / "data"
    (data_dir / "acme").mkdir(parents=True)
    (data_dir / "acme" / "logo.png").write_bytes(b"brand-logo")
    stores_dir = tmp_path / "stores"
    (stores_dir / "shop").mkdir(parents=True)
    (stores_dir / "shop" / "shop.svg").write_text("<svg />", encoding="utf-8")
    out = tmp_path / "dist"

    export_api(
        db,
        str(out),
        "2026.12.01",
        "2026-12-01T00:00:00Z",
        schemas_dir=str(schemas),
        builder_schemas_dir=str(builder_schemas),
        data_dir=str(data_dir),
        stores_dir=str(stores_dir),
        commit="abc123",
        reference_dir=str(reference),
    )

    api_v1 = out / "api" / "v1"
    index = json.loads((api_v1 / "index.json").read_text(encoding="utf-8"))
    assert index["version"] == "2026.12.01"
    assert index["generated_at"] == "2026-12-01T00:00:00Z"
    assert index["commit"] == "abc123"
    assert index["stats"] == {
        "brands": 2,
        "materials": 1,
        "filaments": 1,
        "variants": 1,
        "sizes": 1,
        "stores": 2,
        "purchase_links": 1,
    }
    assert index["license"] == "MIT"
    assert index["attribution"]["maintained_by"]["name"] == "SimplyPrint"
    assert index["endpoints"]["schemas"] == "schemas/index.json"
    assert index["endpoints"]["trait_rules"] == "trait-rules.json"
    assert index["endpoints"]["material_defaults"] == "material-defaults.json"
    assert (api_v1 / "trait-rules.json").exists()
    assert (api_v1 / "material-defaults.json").exists()
    assert (api_v1 / "search-index.json").exists()
    assert (api_v1 / "gtin-index.json").exists()

    brand_logo_id, brand_ext = generate_logo_id("Acme", "logo.png")
    store_logo_id, store_ext = generate_logo_id("Shop", "shop.svg")

    brands_index = json.loads((api_v1 / "brands" / "index.json").read_text(encoding="utf-8"))
    assert brands_index["count"] == 2
    by_id = {brand["id"]: brand for brand in brands_index["brands"]}
    assert by_id["b1"]["parent_brand_id"] == "parent"
    assert by_id["b1"]["logo_slug"] == f"{brand_logo_id}.{brand_ext}"
    assert by_id["b2"]["material_count"] == 0
    assert "logo_slug" not in by_id["b2"]

    brand = json.loads((api_v1 / "brands" / "acme" / "index.json").read_text(encoding="utf-8"))
    assert brand["logo_slug"] == f"{brand_logo_id}.{brand_ext}"
    assert brand["logo_name"] == "logo.png"
    assert "directory_name" not in brand
    assert brand["materials"] == [
        {
            "id": "m1",
            "material": "PLA",
            "slug": "PLA",
            "filament_count": 1,
            "path": "materials/PLA/index.json",
        }
    ]

    material = json.loads(
        (api_v1 / "brands" / "acme" / "materials" / "PLA" / "index.json").read_text(
            encoding="utf-8"
        )
    )
    assert material["filaments"] == [
        {
            "id": "f1",
            "name": "Basic",
            "slug": "basic",
            "variant_count": 1,
            "path": "filaments/basic/index.json",
        }
    ]

    filament = json.loads(
        (
            api_v1 / "brands" / "acme" / "materials" / "PLA" / "filaments" / "basic" / "index.json"
        ).read_text(encoding="utf-8")
    )
    assert filament["variants"] == [
        {
            "id": "v1",
            "name": "Black",
            "color_hex": "#000000",
            "color_hexes": ["#000000", "#111111"],
            "slug": "black",
            "size_count": 1,
            "path": "variants/black.json",
        }
    ]

    variant = json.loads(
        (
            api_v1
            / "brands"
            / "acme"
            / "materials"
            / "PLA"
            / "filaments"
            / "basic"
            / "variants"
            / "black.json"
        ).read_text(encoding="utf-8")
    )
    assert variant["own_traits"] == {"finish": "matte"}
    assert variant["sizes"] == [
        {
            "id": "s1",
            "variant_id": "v1",
            "diameter": 1.75,
            "filament_weight": 1000,
            "gtin": "0123456789012",
            "purchase_links": [
                {
                    "id": "pl1",
                    "size_id": "s1",
                    "store_id": "st1",
                    "url": "https://shop.example/pla",
                }
            ],
        }
    ]

    stores_index = json.loads((api_v1 / "stores" / "index.json").read_text(encoding="utf-8"))
    stores_by_id = {store["id"]: store for store in stores_index["stores"]}
    assert stores_by_id["st1"]["logo_slug"] == f"{store_logo_id}.{store_ext}"
    assert "logo_slug" not in stores_by_id["st2"]

    store = json.loads((api_v1 / "stores" / "shop.json").read_text(encoding="utf-8"))
    assert store["logo_name"] == "shop.svg"
    assert store["logo_slug"] == f"{store_logo_id}.{store_ext}"
    assert "directory_name" not in store

    assert (api_v1 / "brands" / "logo" / f"{brand_logo_id}.{brand_ext}").exists()
    assert (api_v1 / "stores" / "logo" / f"{store_logo_id}.{store_ext}").exists()
    schemas_index = json.loads((api_v1 / "schemas" / "index.json").read_text(encoding="utf-8"))
    assert schemas_index["count"] == 3
    assert (api_v1 / "schemas" / "brand_schema.json").exists()
    assert (api_v1 / "schemas" / "brand_logo_schema.json").read_text(encoding="utf-8") == (
        builder_schemas / "brand_logo_schema.json"
    ).read_text(encoding="utf-8")
    assert (api_v1 / "schemas" / "extra_schema.json").exists()
