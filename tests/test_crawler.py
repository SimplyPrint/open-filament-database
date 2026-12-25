"""Tests for the data crawler (ofd/builder/crawler.py)."""

import json

from ofd.builder.crawler import DataCrawler, crawl_data
from ofd.builder.errors import BuildErrorLevel
from ofd.builder.utils import (
    generate_brand_id,
    generate_store_id,
    slugify,
)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def write_raw(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def warning_messages(result):
    assert all(e.level == BuildErrorLevel.WARNING for e in result.errors)
    return [(e.category, e.message) for e in result.errors]


def variant_tree(tmp_path, variant_data, sizes_data=None):
    data_dir = tmp_path / "data"
    (tmp_path / "stores").mkdir(exist_ok=True)
    write_json(data_dir / "acme" / "brand.json", {"id": "acme", "name": "Acme"})
    write_json(data_dir / "acme" / "PLA" / "material.json", {"material": "PLA"})
    write_json(
        data_dir / "acme" / "PLA" / "basic" / "filament.json",
        {"id": "basic", "name": "Basic"},
    )
    variant_dir = data_dir / "acme" / "PLA" / "basic" / "red"
    write_json(variant_dir / "variant.json", variant_data)
    if sizes_data is not None:
        write_json(variant_dir / "sizes.json", sizes_data)
    return data_dir


def test_crawl_builds_full_database_and_prints_summary(tmp_path, capsys):
    data_dir = tmp_path / "data"
    stores_dir = tmp_path / "stores"
    write_json(
        stores_dir / "shop" / "store.json",
        {
            "id": "shop",
            "name": "Shop",
            "uuid": "11111111-1111-4111-8111-111111111111",
            "ships_from": "AT",
            "ships_to": ["AT", "DE"],
        },
    )
    write_json(
        data_dir / "acme" / "brand.json",
        {
            "id": "acme",
            "name": "Acme",
            "uuid": "22222222-2222-4222-8222-222222222222",
            "website": ["https://acme.example", "https://shop.acme.example"],
            "logo": "logo.png",
            "origin": "AT",
        },
    )
    write_json(
        data_dir / "acme" / "PLA" / "material.json",
        {"material": "PLA", "uuid": "33333333-3333-4333-8333-333333333333"},
    )
    write_json(
        data_dir / "acme" / "PLA" / "basic" / "filament.json",
        {
            "id": "basic",
            "name": "PLA Basic",
            "uuid": "44444444-4444-4444-8444-444444444444",
            "density": 1.25,
        },
    )
    write_json(
        data_dir / "acme" / "PLA" / "basic" / "red" / "variant.json",
        {
            "id": "red",
            "name": "Red",
            "uuid": "55555555-5555-4555-8555-555555555555",
            "color_hex": "#ff0000",
        },
    )
    write_json(
        data_dir / "acme" / "PLA" / "basic" / "red" / "sizes.json",
        [
            {
                "filament_weight": 1000,
                "diameter": 1.75,
                "gtin": "4006381333931",
                "purchase_links": [
                    {
                        "store_id": "shop",
                        "url": "https://shop.example/red",
                        "ships_from": "AT",
                        "ships_to": "DE",
                    }
                ],
            }
        ],
    )

    db, result = crawl_data(str(data_dir), str(stores_dir))

    output = capsys.readouterr().out
    assert "Starting data crawl..." in output
    assert "Crawl complete!" in output
    for line in (
        "  Brands: 1",
        "  Materials: 1",
        "  Filaments: 1",
        "  Variants: 1",
        "  Sizes: 1",
        "  Stores: 1",
        "  Purchase Links: 1",
    ):
        assert line in output
    assert result.errors == []

    (store,) = db.stores
    assert store["id"] == generate_store_id("shop")
    assert store["uuid"] == "11111111-1111-4111-8111-111111111111"
    assert store["slug"] == "shop"
    assert store["directory_name"] == "shop"
    assert store["storefront_url"] == ""
    assert store["logo"] == ""
    assert store["ships_from"] == ["AT"]
    assert store["ships_to"] == ["AT", "DE"]

    (brand,) = db.brands
    assert brand["id"] == generate_brand_id("acme")
    assert brand["uuid"] == "22222222-2222-4222-8222-222222222222"
    assert brand["website"] == "https://acme.example"
    assert brand["websites"] == ["https://acme.example", "https://shop.acme.example"]
    assert brand["logo"] == "logo.png"
    assert brand["origin"] == "AT"
    assert brand["slug"] == "acme"

    (material,) = db.materials
    assert material["brand_id"] == brand["id"]
    assert material["uuid"] == "33333333-3333-4333-8333-333333333333"
    assert material["material"] == "PLA"
    assert material["slug"] == "PLA"
    assert material["material_class"] == "FFF"

    (filament,) = db.filaments
    assert filament["brand_id"] == brand["id"]
    assert filament["material_id"] == material["id"]
    assert filament["slug"] == "basic"
    assert filament["name"] == "PLA Basic"
    assert filament["material"] == "PLA"
    assert filament["density"] == 1.25
    assert filament["diameter_tolerance"] == 0.02
    assert filament["discontinued"] is False

    (variant,) = db.variants
    assert variant["filament_id"] == filament["id"]
    assert variant["slug"] == "red"
    assert variant["name"] == "Red"
    assert variant["color_hex"] == "#FF0000"
    assert variant["discontinued"] is False
    assert variant["own_traits"] == {}
    assert "traits" not in variant

    (size,) = db.sizes
    assert size["variant_id"] == variant["id"]
    assert size["filament_weight"] == 1000
    assert size["diameter"] == 1.75
    assert size["gtin"] == "4006381333931"
    assert size["discontinued"] is False
    assert "purchase_links" not in size

    (link,) = db.purchase_links
    assert link["size_id"] == size["id"]
    assert link["store_id"] == store["id"]
    assert link["url"] == "https://shop.example/red"
    assert link["spool_refill"] is False
    assert link["ships_from"] == ["AT"]
    assert link["ships_to"] == ["DE"]


def test_missing_directories_add_warnings(tmp_path):
    db, result = DataCrawler(str(tmp_path / "data"), str(tmp_path / "stores")).crawl()

    assert db.brands == []
    assert warning_messages(result) == [
        ("Directory", "Stores directory does not exist"),
        ("Directory", "Data directory does not exist"),
    ]


def test_crawl_skips_files_and_hidden_directories_at_every_level(tmp_path):
    data_dir = tmp_path / "data"
    stores_dir = tmp_path / "stores"
    write_raw(stores_dir / "README.md", "not a directory")
    write_json(stores_dir / ".hidden" / "store.json", {"id": "hidden"})
    (stores_dir / "empty").mkdir(parents=True)

    write_raw(data_dir / "notes.txt", "not a directory")
    write_json(data_dir / ".hidden" / "brand.json", {"id": "hidden"})
    write_json(data_dir / "acme" / "brand.json", {"id": "acme"})
    write_raw(data_dir / "acme" / "notes.txt", "skip me")
    write_json(data_dir / "acme" / ".cache" / "material.json", {"material": "X"})
    write_json(data_dir / "acme" / "PLA" / "material.json", {"material": "PLA"})
    write_raw(data_dir / "acme" / "PLA" / "notes.txt", "skip me")
    write_json(data_dir / "acme" / "PLA" / ".cache" / "filament.json", {"id": "x"})
    write_json(data_dir / "acme" / "PLA" / "basic" / "filament.json", {"id": "basic"})
    write_raw(data_dir / "acme" / "PLA" / "basic" / "notes.txt", "skip me")
    write_json(data_dir / "acme" / "PLA" / "basic" / ".cache" / "variant.json", {"id": "x"})
    write_json(data_dir / "acme" / "PLA" / "basic" / "red" / "variant.json", {"id": "red"})
    write_raw(data_dir / "acme" / "PLA" / "basic" / "red" / "notes.txt", "skip me")
    (data_dir / "acme" / "PLA" / "basic" / "red" / ".cache").mkdir()

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert result.errors == []
    assert len(db.stores) == 0
    assert len(db.brands) == 1
    assert len(db.materials) == 1
    assert len(db.filaments) == 1
    assert len(db.variants) == 1


def test_store_directory_errors(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    stores_dir = tmp_path / "stores"
    write_raw(stores_dir / "broken" / "store.json", "{not json")
    write_json(stores_dir / "noid" / "store.json", {"name": "No Id"})
    (stores_dir / "empty").mkdir(parents=True)

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert db.stores == []
    assert warning_messages(result) == [
        ("JSON Parse", result.errors[0].message),
        ("Missing Field", "Store missing 'id' field"),
    ]
    assert result.errors[0].message.startswith("Failed to parse:")
    assert result.errors[0].path == stores_dir / "broken" / "store.json"
    assert result.errors[1].path == stores_dir / "noid" / "store.json"


def test_store_defaults_fall_back_to_directory_name_and_empty_fields(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    stores_dir = tmp_path / "stores"
    write_json(
        stores_dir / "minimal-dir" / "store.json",
        {"id": "Minimal Store", "ships_from": "AT"},
    )

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert result.errors == []
    (store,) = db.stores
    assert store["id"] == generate_store_id("Minimal Store")
    assert store["name"] == "minimal-dir"
    assert store["slug"] == slugify("Minimal Store")
    assert store["directory_name"] == "minimal-dir"
    assert store["storefront_url"] == ""
    assert store["logo"] == ""
    assert store["ships_from"] == ["AT"]
    assert store["ships_to"] == []
    assert store["uuid"] is None


def test_brand_directory_errors(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "missing").mkdir(parents=True)
    write_raw(data_dir / "broken" / "brand.json", "{bad")
    stores_dir = tmp_path / "stores"
    stores_dir.mkdir()

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert db.brands == []
    warnings = warning_messages(result)
    assert [category for category, _ in warnings] == ["JSON Parse", "Missing File"]
    assert warnings[0][1].startswith("Failed to parse:")
    assert warnings[1] == ("Missing File", "Missing brand.json")
    assert result.errors[0].path == data_dir / "broken" / "brand.json"
    assert result.errors[1].path == data_dir / "missing"


def test_brand_defaults_and_single_website_list(tmp_path):
    data_dir = tmp_path / "data"
    write_json(
        data_dir / "acme" / "brand.json",
        {"id": "acme-dir", "website": ["https://only.example"]},
    )
    write_json(data_dir / "empty" / "brand.json", {})

    db, result = crawl_data(str(data_dir), str(tmp_path))

    assert result.errors == []
    by_name = {b["directory_name"]: b for b in db.brands}
    acme = by_name["acme"]
    assert acme["name"] == "acme"
    assert acme["slug"] == slugify("acme-dir")
    assert acme["website"] == "https://only.example"
    assert "websites" not in acme
    assert acme["logo"] == ""
    assert acme["origin"] == "Unknown"
    assert acme["uuid"] is None

    empty = by_name["empty"]
    assert empty["name"] == "empty"
    assert empty["slug"] == "empty"
    assert empty["website"] == ""


def test_material_defaults_and_invalid_json_warning(tmp_path):
    data_dir = tmp_path / "data"
    write_json(data_dir / "acme" / "brand.json", {"id": "acme"})
    write_raw(data_dir / "acme" / "PLA" / "material.json", "{bad")
    (data_dir / "acme" / "ABS").mkdir(parents=True)

    db, result = crawl_data(str(data_dir), str(tmp_path))

    assert len(result.errors) == 1
    assert result.errors[0].category == "JSON Parse"
    assert result.errors[0].path == data_dir / "acme" / "PLA" / "material.json"

    brand_id = db.brands[0]["id"]
    by_slug = {m["slug"]: m for m in db.materials}
    for slug in ("PLA", "ABS"):
        material = by_slug[slug]
        assert material["brand_id"] == brand_id
        assert material["uuid"] is None
        assert material["material"] == slug
        assert material["material_class"] == "FFF"


def test_material_cache_prevents_duplicate_material(tmp_path):
    data_dir = tmp_path / "data"
    write_json(data_dir / "acme" / "PLA" / "material.json", {"material": "PLA"})
    crawler = DataCrawler(str(data_dir), str(tmp_path / "stores"))
    brand_id = generate_brand_id("acme")

    crawler._process_material_directory(data_dir / "acme" / "PLA", brand_id)
    crawler._process_material_directory(data_dir / "acme" / "PLA", brand_id)

    assert len(crawler.db.materials) == 1
    assert crawler._material_cache == {f"{brand_id}:PLA": crawler.db.materials[0]["id"]}


def test_filament_directory_errors(tmp_path):
    data_dir = tmp_path / "data"
    write_json(data_dir / "acme" / "brand.json", {"id": "acme"})
    write_json(data_dir / "acme" / "PLA" / "material.json", {"material": "PLA"})
    (data_dir / "acme" / "PLA" / "missing").mkdir(parents=True)
    write_raw(data_dir / "acme" / "PLA" / "broken" / "filament.json", "{bad")

    db, result = crawl_data(str(data_dir), str(tmp_path))

    assert db.filaments == []
    warnings = warning_messages(result)
    assert len(warnings) == 2
    assert warnings[0][0] == "JSON Parse"
    assert warnings[0][1].startswith("Failed to parse:")
    assert warnings[1] == ("Missing File", "Missing filament.json")


def test_filament_defaults_fall_back_to_directory_name(tmp_path):
    data_dir = tmp_path / "data"
    write_json(data_dir / "acme" / "brand.json", {"id": "acme", "name": "Acme"})
    write_json(data_dir / "acme" / "PLA" / "material.json", {"material": "PLA"})
    write_json(data_dir / "acme" / "PLA" / "mystery" / "filament.json", {})

    db, result = crawl_data(str(data_dir), str(tmp_path))

    assert result.errors == []
    (brand,) = db.brands
    (material,) = db.materials
    (filament,) = db.filaments
    assert filament["brand_id"] == brand["id"]
    assert filament["material_id"] == material["id"]
    assert filament["name"] == "mystery"
    assert filament["slug"] == "mystery"
    assert filament["material"] == "PLA"
    assert filament["density"] == 1.24
    assert filament["diameter_tolerance"] == 0.02
    assert filament["discontinued"] is False
    assert filament["uuid"] is None


def test_variant_directory_errors(tmp_path):
    data_dir = tmp_path / "data"
    write_json(data_dir / "acme" / "brand.json", {"id": "acme"})
    write_json(data_dir / "acme" / "PLA" / "material.json", {"material": "PLA"})
    write_json(data_dir / "acme" / "PLA" / "basic" / "filament.json", {"id": "basic"})
    (data_dir / "acme" / "PLA" / "basic" / "missing").mkdir(parents=True)
    write_raw(data_dir / "acme" / "PLA" / "basic" / "broken" / "variant.json", "{bad")
    stores_dir = tmp_path / "stores"
    stores_dir.mkdir()

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert db.variants == []
    assert len(result.errors) == 2
    assert warning_messages(result) == [
        ("JSON Parse", result.errors[0].message),
        ("Missing File", "Missing variant.json"),
    ]
    assert result.errors[0].message.startswith("Failed to parse:")
    assert result.errors[0].path == data_dir / "acme" / "PLA" / "basic" / "broken" / "variant.json"
    assert result.errors[1].path == data_dir / "acme" / "PLA" / "basic" / "missing"


def test_sizes_file_invalid_json_warns(tmp_path):
    data_dir = variant_tree(tmp_path, {"id": "red", "name": "Red"})
    write_raw(data_dir / "acme" / "PLA" / "basic" / "red" / "sizes.json", "{bad")

    db, result = crawl_data(str(data_dir), str(tmp_path / "stores"))

    assert len(db.variants) == 1
    assert db.sizes == []
    assert len(result.errors) == 1
    assert warning_messages(result) == [("JSON Parse", result.errors[0].message)]
    assert result.errors[0].message.startswith("Failed to parse:")
    assert result.errors[0].path == data_dir / "acme" / "PLA" / "basic" / "red" / "sizes.json"


def test_sizes_file_accepts_single_object_and_zero_diameter_defaults(tmp_path):
    data_dir = variant_tree(
        tmp_path,
        {"id": "red", "name": "Red"},
        {"filament_weight": "750", "diameter": 0},
    )

    db, result = crawl_data(str(data_dir), str(tmp_path / "stores"))

    assert result.errors == []
    (size,) = db.sizes
    assert size["filament_weight"] == 750
    assert size["diameter"] == 1.75
    assert size["discontinued"] is False
    assert size["uuid"] is None
    assert "gtin" not in size
    assert "ean" not in size
    assert "purchase_links" not in size


def test_size_missing_weight_warns_and_ean_is_folded_into_gtin(tmp_path):
    data_dir = variant_tree(
        tmp_path,
        {"id": "red", "name": "Red"},
        [
            {"diameter": 1.75},
            {
                "filament_weight": 1000,
                "diameter": 2.85,
                "ean": "4006381333931",
                "uuid": "66666666-6666-4666-8666-666666666666",
                "discontinued": True,
            },
        ],
    )

    db, result = crawl_data(str(data_dir), str(tmp_path / "stores"))

    assert warning_messages(result) == [("Missing Field", "Size entry [0] missing filament_weight")]
    assert result.errors[0].path == data_dir / "acme" / "PLA" / "basic" / "red" / "sizes.json"
    (size,) = db.sizes
    assert size["filament_weight"] == 1000
    assert size["diameter"] == 2.85
    assert size["gtin"] == "4006381333931"
    assert "ean" not in size
    assert size["uuid"] == "66666666-6666-4666-8666-666666666666"
    assert size["discontinued"] is True


def test_purchase_link_requires_store_id_url_and_known_store(tmp_path):
    data_dir = variant_tree(
        tmp_path,
        {"id": "red", "name": "Red"},
        [
            {
                "filament_weight": 1000,
                "purchase_links": [
                    {},
                    {"store_id": "shop"},
                    {"url": "https://example.test/x"},
                    {"store_id": "ghost", "url": "https://example.test/x"},
                ],
            }
        ],
    )
    stores_dir = tmp_path / "stores"
    write_json(stores_dir / "shop" / "store.json", {"id": "shop"})

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert len(db.sizes) == 1
    assert db.purchase_links == []
    assert warning_messages(result) == [
        ("Missing Field", "Purchase link [0].purchase_links[0] missing store_id or url"),
        ("Missing Field", "Purchase link [0].purchase_links[1] missing store_id or url"),
        ("Missing Field", "Purchase link [0].purchase_links[2] missing store_id or url"),
        ("Invalid Reference", "Unknown store_id 'ghost' at [0].purchase_links[3]"),
    ]
    assert all(
        e.path == data_dir / "acme" / "PLA" / "basic" / "red" / "sizes.json" for e in result.errors
    )


def test_purchase_link_refill_flag_comes_from_size_or_link(tmp_path):
    data_dir = variant_tree(
        tmp_path,
        {"id": "red", "name": "Red"},
        [
            {
                "filament_weight": 1000,
                "container_material": "refill",
                "purchase_links": [
                    {"store_id": "shop", "url": "https://a.example", "spool_refill": True}
                ],
            },
            {
                "filament_weight": 1000,
                "diameter": 1.75,
                "spool_refill": True,
                "purchase_links": [{"store_id": "shop", "url": "https://b.example"}],
            },
            {
                "filament_weight": 1000,
                "diameter": 1.75,
                "purchase_links": [
                    {"store_id": "shop", "url": "https://c.example", "spool_refill": False}
                ],
            },
        ],
    )
    stores_dir = tmp_path / "stores"
    write_json(stores_dir / "shop" / "store.json", {"id": "shop"})

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert result.errors == []
    links = {link["url"]: link for link in db.purchase_links}
    assert links["https://a.example"]["spool_refill"] is True
    assert links["https://b.example"]["spool_refill"] is True
    assert links["https://c.example"]["spool_refill"] is False
    assert "ships_from" not in links["https://a.example"]
    assert "ships_to" not in links["https://a.example"]


def test_parent_brand_resolves_even_when_parent_sorts_later(tmp_path):
    data_dir = tmp_path / "data"
    write_json(data_dir / "parent" / "brand.json", {"id": "parent"})
    write_json(data_dir / "child" / "brand.json", {"id": "child", "parent_brand": "parent"})
    stores_dir = tmp_path / "stores"
    stores_dir.mkdir()

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert result.errors == []
    by_name = {b["directory_name"]: b for b in db.brands}
    assert by_name["child"]["parent_brand_id"] == by_name["parent"]["id"]
    assert "parent_brand_id" not in by_name["parent"]


def test_parent_brand_unknown_or_self_warns(tmp_path):
    data_dir = tmp_path / "data"
    write_json(data_dir / "acme" / "brand.json", {"id": "acme", "parent_brand": "acme"})
    write_json(data_dir / "other" / "brand.json", {"id": "other", "parent_brand": "ghost"})
    write_json(data_dir / "plain" / "brand.json", {"id": "plain"})
    stores_dir = tmp_path / "stores"
    stores_dir.mkdir()

    db, result = crawl_data(str(data_dir), str(stores_dir))

    assert warning_messages(result) == [
        ("Invalid Reference", "parent_brand names the brand itself"),
        ("Invalid Reference", "parent_brand 'ghost' is not a known brand"),
    ]
    assert result.errors[0].path == data_dir / "acme" / "brand.json"
    assert result.errors[1].path == data_dir / "other" / "brand.json"
    assert all("parent_brand_id" not in b for b in db.brands)
