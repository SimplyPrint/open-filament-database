"""Tests for the database entity container and lookups (ofd/builder/models.py)."""

from ofd.builder.models import ENTITY_TYPES, Database, DocumentType


def test_document_type_values_are_lowercase_strings():
    assert DocumentType.TDS.value == "tds"
    assert DocumentType.SDS.value == "sds"
    assert DocumentType.TDS == "tds"


def test_entity_types_constant_lists_all_entity_kinds():
    assert ENTITY_TYPES == (
        "brand",
        "material",
        "filament",
        "variant",
        "size",
        "store",
        "purchase_link",
    )


def test_default_database_has_empty_independent_lists():
    first = Database()
    second = Database()

    first.brands.append({"id": "b1"})

    assert second.brands == []
    assert first.materials == []
    assert first.filaments == []
    assert first.variants == []
    assert first.sizes == []
    assert first.stores == []
    assert first.purchase_links == []


def test_database_keeps_prepopulated_lists():
    brand = {"id": "b1"}
    db = Database(brands=[brand], purchase_links=[{"id": "pl1"}])

    assert db.get_brand("b1") is brand
    assert db.purchase_links == [{"id": "pl1"}]


def test_lookups_return_matching_entity_or_none():
    db = Database(
        brands=[{"id": "b1"}, {"id": "b2"}],
        materials=[{"id": "m1"}],
        filaments=[{"id": "f1"}],
        variants=[{"id": "v1"}],
        sizes=[{"id": "s1"}],
        stores=[{"id": "st1"}],
    )

    assert db.get_brand("b2") == {"id": "b2"}
    assert db.get_material("m1") == {"id": "m1"}
    assert db.get_filament("f1") == {"id": "f1"}
    assert db.get_variant("v1") == {"id": "v1"}
    assert db.get_size("s1") == {"id": "s1"}
    assert db.get_store("st1") == {"id": "st1"}


def test_lookups_return_none_when_missing():
    db = Database()

    assert db.get_brand("missing") is None
    assert db.get_material("missing") is None
    assert db.get_filament("missing") is None
    assert db.get_variant("missing") is None
    assert db.get_size("missing") is None
    assert db.get_store("missing") is None
