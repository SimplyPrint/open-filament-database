"""Filament traits apply to every colour; a variant's own traits override them.

Covers the resolver (``ofd/traits.py``) and every reader that has to see inherited
traits: the crawler's exported variants, fiber consistency, the data-quality rules
and ``apply_fiber_traits``.
"""

import argparse
import json

from ofd.builder.crawler import DataCrawler
from ofd.scripts.apply_fiber_traits import ApplyFiberTraitsScript
from ofd.traits import effective_traits, has_trait, true_traits
from ofd.validation.data_quality import check_data_quality
from ofd.validation.fiber_consistency import check_fiber_consistency


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def layout(root, filament_traits=None, variants=(), filament="basic", material="PLA"):
    """data/acme/<material>/<filament>/ with a filament.json carrying `filament_traits`
    and one variant per (id, traits-or-None) pair."""
    data = root / "data"
    write(data / "acme" / "brand.json", {"id": "acme", "name": "Acme"})
    write(data / "acme" / material / "material.json", {"material": material})
    fil = {"id": filament, "name": filament.replace("_", " ").title()}
    if filament_traits is not None:
        fil["traits"] = filament_traits
    write(data / "acme" / material / filament / "filament.json", fil)
    for vid, traits in variants:
        obj = {"id": vid, "name": vid.title(), "color_hex": "#000000"}
        if traits is not None:
            obj["traits"] = traits
        vdir = data / "acme" / material / filament / vid
        write(vdir / "variant.json", obj)
        write(vdir / "sizes.json", [{"filament_weight": 1000, "diameter": 1.75}])
    return data


# --- resolver -----------------------------------------------------------------


def test_variant_overrides_filament():
    filament = {"traits": {"silk": True, "matte": True}}
    variant = {"traits": {"matte": False, "glow": True}}
    assert effective_traits(filament, variant) == {"silk": True, "matte": False, "glow": True}
    assert true_traits(filament, variant) == {"silk", "glow"}
    assert has_trait(filament, variant, "silk")
    assert not has_trait(filament, variant, "matte")


def test_missing_or_malformed_traits_are_empty():
    assert effective_traits(None, None) == {}
    assert effective_traits({"traits": ["silk"]}, {"traits": None}) == {}
    assert effective_traits({}, {"traits": {"silk": True}}) == {"silk": True}


# --- crawler --------------------------------------------------------------------


def test_exported_variant_carries_resolved_traits(tmp_path):
    data = layout(
        tmp_path,
        {"silk": True, "matte": True},
        [("red", {"matte": False}), ("blue", None)],
    )
    crawler = DataCrawler(str(data), str(tmp_path / "stores"))
    crawler._process_brand_directory(data / "acme")
    by_slug = {v["slug"]: v for v in crawler.db.variants}
    assert by_slug["red"]["traits"] == {"silk": True, "matte": False}
    assert by_slug["blue"]["traits"] == {"silk": True, "matte": True}
    # What variant.json itself says, for the web editor (always present).
    assert by_slug["red"]["own_traits"] == {"matte": False}
    assert by_slug["blue"]["own_traits"] == {}
    (filament,) = crawler.db.filaments
    assert filament["traits"] == {"silk": True, "matte": True}


def test_exported_variant_without_any_traits_has_no_key(tmp_path):
    data = layout(tmp_path, None, [("red", None)])
    crawler = DataCrawler(str(data), str(tmp_path / "stores"))
    crawler._process_brand_directory(data / "acme")
    assert "traits" not in crawler.db.variants[0]


# --- fiber consistency -------------------------------------------------------------


def test_filament_carbon_fiber_conflicts_with_variant_glass_fiber(tmp_path):
    data = layout(
        tmp_path,
        {"contains_carbon_fiber": True},
        [("black", {"contains_glass_fiber": True}), ("grey", None)],
        material="PA6",
    )
    errors = check_fiber_consistency(data)
    assert any("both carbon fiber and glass fiber" in e.message for e in errors)


def test_variant_can_turn_off_inherited_fiber(tmp_path):
    data = layout(
        tmp_path,
        {"contains_carbon_fiber": True},
        [("black", {"contains_carbon_fiber": False, "contains_glass_fiber": True})],
        material="PA6",
    )
    assert not any("both carbon fiber" in e.message for e in check_fiber_consistency(data))


# --- data quality -------------------------------------------------------------------


def test_fiber_traits_on_filament_satisfy_name_rule(tmp_path):
    data = layout(
        tmp_path,
        {"contains_carbon_fiber": True, "abrasive": True},
        [("black", None)],
        filament="pla_cf",
    )
    errors = check_data_quality(data)
    assert not [e for e in errors if "Name suggests" in e.message]


def test_fiber_trait_turned_off_on_variant_is_still_reported(tmp_path):
    data = layout(
        tmp_path,
        {"contains_carbon_fiber": True, "abrasive": True},
        [("black", {"abrasive": False})],
        filament="pla_cf",
    )
    errors = check_data_quality(data)
    assert [e for e in errors if "Name suggests" in e.message and "abrasive" in e.message]


def test_recycled_trait_on_filament_satisfies_recycled_content(tmp_path):
    content = {
        "pct": 100,
        "source_url": "https://acme.example/recycled",
        "source_quote": "made from 100% recycled material",
        "retrieved": "2026-10-28",
    }
    data = layout(tmp_path, {"recycled": True}, [("black", None)])
    fil_file = data / "acme" / "PLA" / "basic" / "filament.json"
    fil = json.loads(fil_file.read_text())
    fil["sustainability"] = {"recycled_content": content}
    write(fil_file, fil)
    errors = check_data_quality(data)
    assert not [e for e in errors if "traits.recycled is not set" in e.message]


# --- apply_fiber_traits ----------------------------------------------------------------


def run_fiber_script(root):
    script = ApplyFiberTraitsScript(project_root=root)
    return script.run(argparse.Namespace(dry_run=False, validate=False))


def test_apply_fiber_traits_leaves_inherited_traits_alone(tmp_path):
    layout(
        tmp_path,
        {"contains_carbon_fiber": True, "abrasive": True},
        [("black", None)],
        filament="pla_cf",
    )
    result = run_fiber_script(tmp_path)
    assert result.data["stats"]["variants_modified"] == 0
    variant = json.loads((tmp_path / "data/acme/PLA/pla_cf/black/variant.json").read_text())
    assert "traits" not in variant


def test_apply_fiber_traits_flips_an_explicit_false(tmp_path):
    layout(
        tmp_path,
        {"contains_carbon_fiber": True, "abrasive": True},
        [("black", {"abrasive": False})],
        filament="pla_cf",
    )
    run_fiber_script(tmp_path)
    variant = json.loads((tmp_path / "data/acme/PLA/pla_cf/black/variant.json").read_text())
    assert variant["traits"] == {"abrasive": True}


def test_own_traits_only_reach_the_api_variant_files():
    from ofd.builder.serialization import entity_to_dict

    variant = {"id": "x", "traits": {"silk": True}, "own_traits": {}}
    assert "own_traits" not in entity_to_dict(variant)
