"""Slicer keys: the schemas' slicer_key enum, its sync from slicer-profiles-db, and styling.

`slicer_settings` / `default_slicer_settings` accept any slicer in
`definitions.slicer_key.enum` plus "generic". `ofd script sync_slicer_keys` appends
slicers from slicer-profiles-db's engines.lock.json and never removes one.
"""

import argparse
import json
import shutil
from pathlib import Path

import ofd_validator
import pytest
from jsonschema import Draft7Validator

from ofd.scripts.export_data import SchemaLoader
from ofd.scripts.style_data import build_key_order_map, sort_json_keys
from ofd.scripts.sync_slicer_keys import (
    SCHEMA_FILES,
    EnginesError,
    SyncSlicerKeysScript,
    merge_keys,
    parse_engines,
)

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = ROOT / "schemas"

SLICER_KEYS = json.loads((SCHEMAS / "filament_schema.json").read_text())["definitions"][
    "slicer_key"
]["enum"]


def errors(schema_name, doc):
    loader = SchemaLoader(SCHEMAS)
    validator = Draft7Validator(loader.get(schema_name), registry=loader.registry)
    return [e.message for e in validator.iter_errors(doc)]


def filament(slicer_settings):
    return {
        "id": "pla",
        "name": "PLA",
        "diameter_tolerance": 0.02,
        "density": 1.24,
        "slicer_settings": slicer_settings,
    }


def material(slicer_settings):
    return {"material": "PLA", "default_slicer_settings": slicer_settings}


# --- Schema -----------------------------------------------------------------


def test_the_schemas_agree_on_the_slicer_keys():
    result = SyncSlicerKeysScript(ROOT).run(argparse.Namespace(check=True, engines=None))
    assert result.success, result.message


@pytest.mark.parametrize("build,name", [(filament, "filament"), (material, "material")])
def test_every_listed_slicer_and_generic_are_accepted(build, name):
    settings = {key: {"profile_name": "Generic PLA"} for key in SLICER_KEYS}
    settings["generic"] = {"nozzle_temp": 210}
    assert errors(name, build(settings)) == []


@pytest.mark.parametrize("build,name", [(filament, "filament"), (material, "material")])
def test_an_unlisted_slicer_is_rejected(build, name):
    assert errors(name, build({"notaslicer": {"profile_name": "x"}}))


@pytest.mark.parametrize("build,name", [(filament, "filament"), (material, "material")])
def test_a_slicer_entry_keeps_its_structure(build, name):
    # profile_name is still required for a slicer...
    assert errors(name, build({"orcaslicer": {}}))
    # ...but not for generic, which is not a slicer entry.
    assert errors(name, build({"generic": {"nozzle_temp": 200}})) == []
    assert errors(name, build({"generic": {"nozzle_temp": "hot"}}))


def test_slicer_ids_is_keyed_by_slicer():
    doc = filament({})
    doc["slicer_ids"] = {"orcaslicer": "GFL99"}
    assert errors("filament", doc) == []
    doc["slicer_ids"] = {"notaslicer": "GFL99"}
    assert errors("filament", doc)


def test_ofd_validator_enforces_the_enum(tmp_path):
    """`ofd validate` uses the Rust validator, so it must apply propertyNames too."""
    src = ROOT / "data" / "anycubic"
    if not (src / "PETG" / "petg" / "filament.json").exists():
        pytest.skip("anycubic PETG not in data/")
    data = tmp_path / "data" / "anycubic"
    data.mkdir(parents=True)
    for f in src.iterdir():
        if f.is_file():
            shutil.copy2(f, data / f.name)
    (data / "PETG").mkdir()
    shutil.copy2(src / "PETG" / "material.json", data / "PETG" / "material.json")
    shutil.copytree(src / "PETG" / "petg", data / "PETG" / "petg")
    fil = data / "PETG" / "petg" / "filament.json"
    doc = json.loads(fil.read_text(encoding="utf-8"))

    def schema_errors():
        result = ofd_validator.validate_json_files(
            str(tmp_path / "data"), str(ROOT / "stores"), str(SCHEMAS)
        )
        return [e.message for e in result.errors if "chema" in e.message]

    assert schema_errors() == []

    doc.setdefault("slicer_settings", {})["notaslicer"] = {"profile_name": "x"}
    fil.write_text(json.dumps(doc), encoding="utf-8")
    assert schema_errors()


# --- Sync from engines.lock.json ---------------------------------------------


def lock(*keys, schema_version=4):
    return {"schema_version": schema_version, "engines": {k: {"version": "1.0"} for k in keys}}


def test_parse_engines_returns_sorted_keys():
    assert parse_engines(lock("orcaslicer", "cura")) == ["cura", "orcaslicer"]


@pytest.mark.parametrize(
    "bad",
    [
        [],
        {"engines": {"cura": {}}},  # no schema_version
        {"schema_version": 4},
        {"schema_version": 4, "engines": {}},
        {"schema_version": 4, "engines": ["cura"]},
        lock("cura", schema_version=5),  # unchecked future format
        lock("cura", schema_version=True),
        lock("Cura"),
        lock("snap-maker"),
        lock("generic"),
    ],
)
def test_parse_engines_refuses_shapes_it_does_not_understand(bad):
    with pytest.raises(EnginesError):
        parse_engines(bad)


def test_merge_appends_new_keys_and_keeps_dropped_ones():
    assert merge_keys(["prusaslicer", "cura"], ["cura", "newslicer"]) == [
        "prusaslicer",
        "cura",
        "newslicer",
    ]


@pytest.fixture
def project(tmp_path):
    """A project root holding copies of the real schemas."""
    shutil.copytree(SCHEMAS, tmp_path / "schemas")
    return tmp_path


def run_sync(project, lock_doc, tmp_path):
    lock_file = tmp_path / "engines.lock.json"
    lock_file.write_text(json.dumps(lock_doc), encoding="utf-8")
    return SyncSlicerKeysScript(project).run(
        argparse.Namespace(check=False, engines=str(lock_file))
    )


def test_sync_appends_a_new_slicer_to_every_schema(project, tmp_path):
    result = run_sync(project, lock(*SLICER_KEYS, "zslicer", "aslicer"), tmp_path)
    assert result.success, result.message
    assert result.data["added"] == ["aslicer", "zslicer"]

    for name in SCHEMA_FILES:
        enum = json.loads((project / "schemas" / name).read_text())["definitions"]["slicer_key"][
            "enum"
        ]
        assert enum == [*SLICER_KEYS, "aslicer", "zslicer"]

    check = SyncSlicerKeysScript(project).run(argparse.Namespace(check=True, engines=None))
    assert check.success, check.message


def test_sync_keeps_slicers_upstream_dropped(project, tmp_path):
    result = run_sync(project, lock("orcaslicer"), tmp_path)
    assert result.success, result.message
    assert result.data["added"] == []
    assert "prusaslicer" in result.data["kept_not_upstream"]
    enum = json.loads((project / "schemas" / "filament_schema.json").read_text())["definitions"][
        "slicer_key"
    ]["enum"]
    assert enum == SLICER_KEYS


def test_sync_leaves_files_untouched_when_nothing_is_new(project, tmp_path):
    before = {n: (project / "schemas" / n).read_bytes() for n in SCHEMA_FILES}
    assert run_sync(project, lock(*SLICER_KEYS), tmp_path).success
    assert {n: (project / "schemas" / n).read_bytes() for n in SCHEMA_FILES} == before


def test_sync_refuses_a_bad_lock_file_and_writes_nothing(project, tmp_path):
    before = {n: (project / "schemas" / n).read_bytes() for n in SCHEMA_FILES}
    assert not run_sync(project, {"schema_version": 4, "engines": {}}, tmp_path).success
    assert {n: (project / "schemas" / n).read_bytes() for n in SCHEMA_FILES} == before


def test_check_catches_schemas_that_disagree(project):
    path = project / "schemas" / "material_schema.json"
    doc = json.loads(path.read_text())
    doc["definitions"]["slicer_key"]["enum"].append("onlyhere")
    path.write_text(json.dumps(doc), encoding="utf-8")

    result = SyncSlicerKeysScript(project).run(argparse.Namespace(check=True, engines=None))
    assert not result.success
    assert "material_schema.json" in result.message


# --- Styling ----------------------------------------------------------------


def test_style_orders_slicers_by_the_enum_with_generic_last():
    info = build_key_order_map(SCHEMAS)["filament"]
    shuffled = {key: {"profile_name": key} for key in reversed(SLICER_KEYS)}
    shuffled = {"generic": {"nozzle_temp": 200}, **shuffled}

    extra: set[str] = set()
    styled = sort_json_keys(filament(shuffled), info, extra)["slicer_settings"]

    assert list(styled) == [*SLICER_KEYS, "generic"]
    assert not extra & set(SLICER_KEYS)


def test_style_orders_material_slicers_by_the_enum_too():
    """default_slicer_settings reaches slicer_settings through a local $ref."""
    info = build_key_order_map(SCHEMAS)["material"]
    doc = material(
        {
            "generic": {"nozzle_temp": 200, "first_layer_nozzle_temp": 205},
            "qidistudio": {"profile_name": "x"},
            "bambustudio": {"profile_name": "x"},
        }
    )

    extra: set[str] = set()
    styled = sort_json_keys(doc, info, extra)["default_slicer_settings"]

    assert list(styled) == ["bambustudio", "qidistudio", "generic"]
    assert list(styled["generic"]) == ["first_layer_nozzle_temp", "nozzle_temp"]
    assert not extra & {"bambustudio", "qidistudio", "generic"}


def test_style_orders_slicer_ids_by_the_enum():
    info = build_key_order_map(SCHEMAS)["filament"]
    doc = filament({})
    doc["slicer_ids"] = {"orcaslicer": "GFL99", "prusaslicer": "P1"}

    extra: set[str] = set()
    styled = sort_json_keys(doc, info, extra)["slicer_ids"]

    assert list(styled) == ["prusaslicer", "orcaslicer"]
    assert not extra


def test_sync_writes_one_list_to_every_schema_when_they_drifted(project, tmp_path):
    path = project / "schemas" / "material_schema.json"
    doc = json.loads(path.read_text())
    doc["definitions"]["slicer_key"]["enum"] = [*reversed(SLICER_KEYS), "onlymaterial"]
    path.write_text(json.dumps(doc), encoding="utf-8")

    result = run_sync(project, lock(*SLICER_KEYS, "newslicer"), tmp_path)
    assert result.success, result.message
    assert result.data["added"] == ["newslicer"]

    expected = [*SLICER_KEYS, "onlymaterial", "newslicer"]
    for name in SCHEMA_FILES:
        enum = json.loads((project / "schemas" / name).read_text())["definitions"]["slicer_key"][
            "enum"
        ]
        assert enum == expected, name
    check = SyncSlicerKeysScript(project).run(argparse.Namespace(check=True, engines=None))
    assert check.success, check.message


def test_sync_refuses_to_guess_between_differing_labels(project, tmp_path):
    path = project / "schemas" / "material_schema.json"
    doc = json.loads(path.read_text())
    doc["definitions"]["slicer_key"]["x-labels"]["cura"]["label"] = "Something else"
    path.write_text(json.dumps(doc), encoding="utf-8")
    before = {n: (project / "schemas" / n).read_bytes() for n in SCHEMA_FILES}

    result = run_sync(project, lock(*SLICER_KEYS, "newslicer"), tmp_path)
    assert not result.success
    assert "material_schema.json" in result.message
    assert {n: (project / "schemas" / n).read_bytes() for n in SCHEMA_FILES} == before
