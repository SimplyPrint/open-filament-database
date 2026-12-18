"""`ofd script hoist_traits`: traits every colour shares move up to the filament."""

import argparse
import json
import shutil
from pathlib import Path

from ofd.scripts.hoist_traits import HoistTraitsScript, plan_filament
from ofd.traits import true_traits

SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def layout(root, filament_traits, variants):
    """data/acme/PLA/basic with one variant per (id, traits-or-None) pair."""
    shutil.copytree(SCHEMAS, root / "schemas")
    fil_dir = root / "data" / "acme" / "PLA" / "basic"
    fil = {"id": "basic", "name": "Basic"}
    if filament_traits is not None:
        fil["traits"] = filament_traits
    write(fil_dir / "filament.json", fil)
    for vid, traits in variants:
        obj = {"id": vid, "name": vid.title(), "color_hex": "#000000"}
        if traits is not None:
            obj["traits"] = traits
        write(fil_dir / vid / "variant.json", obj)
    return fil_dir


def run(root, dry_run=False):
    script = HoistTraitsScript(project_root=root)
    return script.run(argparse.Namespace(dry_run=dry_run, brand=None))


def snapshot(fil_dir):
    """The traits each colour effectively carries, keyed by variant id. (A stale `false`
    with nothing to turn off carries nothing either way.)"""
    fil = read(fil_dir / "filament.json")
    return {
        p.parent.name: true_traits(fil, read(p)) for p in sorted(fil_dir.glob("*/variant.json"))
    }


def test_trait_every_colour_has_moves_to_the_filament(tmp_path):
    fil_dir = layout(
        tmp_path,
        None,
        [("red", {"silk": True, "glow": True}), ("blue", {"silk": True})],
    )
    before = snapshot(fil_dir)
    run(tmp_path)
    assert read(fil_dir / "filament.json")["traits"] == {"silk": True}
    assert read(fil_dir / "red/variant.json")["traits"] == {"glow": True}
    assert "traits" not in read(fil_dir / "blue/variant.json")
    assert snapshot(fil_dir) == before


def test_partially_shared_trait_stays_on_the_variants(tmp_path):
    fil_dir = layout(tmp_path, None, [("red", {"glow": True}), ("blue", None)])
    result = run(tmp_path)
    assert result.data["filaments_changed"] == 0
    assert "traits" not in read(fil_dir / "filament.json")
    assert read(fil_dir / "red/variant.json")["traits"] == {"glow": True}


def test_single_colour_filament_is_hoisted(tmp_path):
    fil_dir = layout(tmp_path, None, [("red", {"matte": True})])
    run(tmp_path)
    assert read(fil_dir / "filament.json")["traits"] == {"matte": True}
    assert "traits" not in read(fil_dir / "red/variant.json")


def test_existing_filament_traits_are_kept(tmp_path):
    fil_dir = layout(
        tmp_path,
        {"abrasive": True},
        [("red", {"silk": True}), ("blue", {"silk": True, "matte": False})],
    )
    before = snapshot(fil_dir)
    run(tmp_path)
    assert read(fil_dir / "filament.json")["traits"] == {"abrasive": True, "silk": True}
    assert snapshot(fil_dir) == before


def test_an_explicit_false_blocks_hoisting(tmp_path):
    fil_dir = layout(
        tmp_path,
        {"matte": True},
        [("red", {"silk": True}), ("blue", {"silk": True, "matte": False})],
    )
    run(tmp_path)
    # silk is shared and moves up; the colour that turned matte off keeps doing so.
    assert read(fil_dir / "filament.json")["traits"] == {"matte": True, "silk": True}
    assert read(fil_dir / "blue/variant.json")["traits"] == {"matte": False}


def test_redundant_overrides_are_removed(tmp_path):
    fil_dir = layout(
        tmp_path,
        {"silk": True},
        [("red", {"silk": True, "glow": False}), ("blue", {"glow": True})],
    )
    before = snapshot(fil_dir)
    run(tmp_path)
    assert "traits" not in read(fil_dir / "red/variant.json")
    assert read(fil_dir / "blue/variant.json")["traits"] == {"glow": True}
    assert snapshot(fil_dir) == before


def test_second_run_changes_nothing(tmp_path):
    layout(tmp_path, None, [("red", {"silk": True}), ("blue", {"silk": True})])
    run(tmp_path)
    again = run(tmp_path)
    assert again.data["filaments_changed"] == 0
    assert again.data["variants_changed"] == 0


def test_dry_run_writes_nothing(tmp_path):
    fil_dir = layout(tmp_path, None, [("red", {"silk": True})])
    before = (fil_dir / "red/variant.json").read_text()
    result = run(tmp_path, dry_run=True)
    assert result.data["filaments_changed"] == 1
    assert (fil_dir / "red/variant.json").read_text() == before
    assert "traits" not in read(fil_dir / "filament.json")


def test_traits_land_in_schema_order(tmp_path):
    fil_dir = layout(tmp_path, None, [("red", {"silk": True, "translucent": True})])
    run(tmp_path)
    # translucent comes before silk in traits_schema.json.
    assert list(read(fil_dir / "filament.json")["traits"]) == ["translucent", "silk"]


def test_filament_without_variants_is_untouched():
    plan = plan_filament({"id": "x"}, [])
    assert plan.new_filament is None and not plan.new_variants


def test_filament_with_an_unreadable_colour_is_skipped(tmp_path):
    fil_dir = layout(tmp_path, None, [("red", {"silk": True}), ("blue", {"silk": True})])
    (fil_dir / "green").mkdir()
    (fil_dir / "green" / "variant.json").write_text("{ not json", encoding="utf-8")
    result = run(tmp_path)
    assert result.data["skipped"] == ["data/acme/PLA/basic"]
    assert "traits" not in read(fil_dir / "filament.json")
    assert read(fil_dir / "red/variant.json")["traits"] == {"silk": True}
