"""Tests for the ``ofd uuid`` commands, incl. moved_from resolution."""

import argparse
import json
import shutil
import subprocess

import pytest

from ofd.commands.uuid import (
    CONTINUITY_HINT,
    register_subcommand,
    run_assign,
    run_check,
    run_continuity,
    run_find,
    run_list,
    run_new,
)
from ofd.uuids import UUID_RE, find_lost_uuids, iter_entities

U1 = "11111111-1111-4111-8111-111111111111"
U2 = "22222222-2222-4222-8222-222222222222"
U3 = "33333333-3333-4333-8333-333333333333"
U4 = "44444444-4444-4444-8444-444444444444"


def make_tree(tmp_path, brands):
    """Create data/ + stores/ trees; each brand is {name, uuid?, moved_from?}."""
    data = tmp_path / "data"
    stores = tmp_path / "stores"
    data.mkdir()
    stores.mkdir()
    for b in brands:
        brand_dir = data / b["name"]
        brand_dir.mkdir()
        obj = {"id": b["name"], "name": b["name"]}
        if "uuid" in b:
            obj["uuid"] = b["uuid"]
        if "moved_from" in b:
            obj["moved_from"] = b["moved_from"]
        (brand_dir / "brand.json").write_text(json.dumps(obj), encoding="utf-8")
    return data, stores


def make_args(data, stores, **kw):
    kw.setdefault("json", False)
    kw.setdefault("allow_missing_uuids", False)
    return argparse.Namespace(data_dir=str(data), stores_dir=str(stores), **kw)


# --------------------------------------------------------------------------- #
# find
# --------------------------------------------------------------------------- #
def test_find_direct(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U1}])
    rc = run_find(make_args(data, stores, uuid=U1, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["matched_via"] == "uuid"
    assert out["moved"] is False
    assert out["matches"][0]["current_uuid"] == U1


def test_find_redirect_json(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U2, "moved_from": [U1]}])
    rc = run_find(make_args(data, stores, uuid=U1, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["matched_via"] == "moved_from"
    assert out["moved"] is True
    assert out["matches"][0]["current_uuid"] == U2


def test_find_redirect_text(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U2, "moved_from": [U1]}])
    rc = run_find(make_args(data, stores, uuid=U1, json=False))
    captured = capsys.readouterr().out
    assert rc == 0
    assert f"(moved; now {U2})" in captured


def test_find_miss(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U1}])
    rc = run_find(make_args(data, stores, uuid=U4, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["success"] is False
    assert out["matched_via"] is None


def test_find_empty_uuid_matches_nothing(tmp_path, capsys):
    # An empty/whitespace argument must not resolve to every unassigned entity.
    data, stores = make_tree(tmp_path, [{"name": "acme"}, {"name": "beta"}])  # no uuids
    rc = run_find(make_args(data, stores, uuid="  ", json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["success"] is False
    assert out["matches"] == []


# --------------------------------------------------------------------------- #
# check
# --------------------------------------------------------------------------- #
def test_check_clean_moved_from(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U2, "moved_from": [U1]}])
    rc = run_check(make_args(data, stores, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["success"] is True


def test_check_malformed_moved_from(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U2, "moved_from": ["nope"]}])
    rc = run_check(make_args(data, stores, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["moved_from"]["malformed"]


def test_check_duplicate_moved_from(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [
            {"name": "acme", "uuid": U2, "moved_from": [U1]},
            {"name": "beta", "uuid": U3, "moved_from": [U1]},
        ],
    )
    rc = run_check(make_args(data, stores, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert U1 in out["moved_from"]["duplicates"]


def test_check_moved_from_collides_with_live(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [
            {"name": "acme", "uuid": U1},  # U1 is live
            {"name": "beta", "uuid": U2, "moved_from": [U1]},  # ...and claimed as former
        ],
    )
    rc = run_check(make_args(data, stores, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["moved_from"]["conflicts_with_live"]


def test_check_self_referential_moved_from(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U2, "moved_from": [U2]}])
    rc = run_check(make_args(data, stores, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["moved_from"]["self_references"]


def test_check_intra_entity_duplicate_not_flagged_as_cross_entity(tmp_path, capsys):
    # One entity listing the same former UUID twice is a harmless intra-array
    # duplicate, not a cross-entity collision — it must not be reported as one.
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U2, "moved_from": [U1, U1]}])
    rc = run_check(make_args(data, stores, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["success"] is True
    assert out["moved_from"]["duplicates"] == {}


# --------------------------------------------------------------------------- #
# continuity (base vs. head)
# --------------------------------------------------------------------------- #
FIL = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
VAR = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
SPOOL = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf-8")


def make_filament(root, filament_id="flex", variant_id="blanco", *, fil=FIL, var=VAR, spool=SPOOL):
    """data/acme/TPE/<filament_id>/<variant_id>/ with optional uuids (None = unassigned)."""
    data, stores = root / "data", root / "stores"
    stores.mkdir(parents=True, exist_ok=True)
    fdir = data / "acme" / "TPE" / filament_id
    write_json(data / "acme" / "brand.json", {"id": "acme", "name": "Acme"})
    write_json(fdir / "filament.json", {"id": filament_id, **({"uuid": fil} if fil else {})})
    write_json(
        fdir / variant_id / "variant.json", {"id": variant_id, **({"uuid": var} if var else {})}
    )
    write_json(
        fdir / variant_id / "sizes.json",
        [{"filament_weight": 1000, "diameter": 1.75, **({"uuid": spool} if spool else {})}],
    )
    return data, stores


def lost(base_root, head_root):
    base = iter_entities(base_root / "data", base_root / "stores")
    head = iter_entities(head_root / "data", head_root / "stores")
    return sorted(e.raw_uuid for e in find_lost_uuids(base, head))


def test_continuity_rename_keeping_uuids_passes(tmp_path):
    make_filament(tmp_path / "base")
    make_filament(tmp_path / "head", "flex_920", "natural")
    assert lost(tmp_path / "base", tmp_path / "head") == []


def test_continuity_pr636_shape_flags_children(tmp_path):
    # Filament kept its (copied) uuid at the new path; variant + spool were recreated.
    make_filament(tmp_path / "base")
    make_filament(tmp_path / "head", "flex_920", "natural", var=None, spool=None)
    assert lost(tmp_path / "base", tmp_path / "head") == sorted([VAR, SPOOL])


def test_continuity_dropped_spool_uuid_fails(tmp_path):
    make_filament(tmp_path / "base")
    make_filament(tmp_path / "head", spool=None)
    assert lost(tmp_path / "base", tmp_path / "head") == [SPOOL]


def test_continuity_moved_from_redirect_passes(tmp_path):
    make_filament(tmp_path / "base")
    data, _ = make_filament(tmp_path / "head", var=None, spool=None)
    variant = data / "acme" / "TPE" / "flex" / "blanco" / "variant.json"
    write_json(variant, {"id": "blanco", "moved_from": [VAR.upper()]})  # unassigned + redirect
    sizes = variant.parent / "sizes.json"
    write_json(sizes, [{"filament_weight": 1000, "diameter": 1.75, "moved_from": [SPOOL]}])
    assert lost(tmp_path / "base", tmp_path / "head") == []


def test_continuity_ignores_unassigned_base(tmp_path):
    make_filament(tmp_path / "base", fil=None, var=None, spool=None)
    make_filament(tmp_path / "head", "other", fil=None, var=None, spool=None)
    assert lost(tmp_path / "base", tmp_path / "head") == []


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_run_continuity_against_git_ref(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    data, stores = make_filament(tmp_path)
    (stores / ".keep").write_text("", encoding="utf-8")  # git doesn't track empty dirs

    def git(*argv):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "base")

    shutil.rmtree(data / "acme" / "TPE" / "flex")
    make_filament(tmp_path, "flex_920", "natural", var=None, spool=None)

    rc = run_continuity(make_args(data, stores, base="HEAD", json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert sorted(r["uuid"] for r in out["lost"]) == sorted([VAR, SPOOL])
    assert {r["path"] for r in out["lost"]} == {
        "data/acme/TPE/flex/blanco/variant.json",
        "data/acme/TPE/flex/blanco/sizes.json[0]",
    }

    rc = run_continuity(make_args(data, stores, base="no-such-ref"))
    assert rc == 1


# --------------------------------------------------------------------------- #
# CLI wiring
# --------------------------------------------------------------------------- #
def test_register_subcommand_wires_every_action():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    register_subcommand(subparsers)

    args = parser.parse_args(["uuid", "new", "-n", "3", "--json"])
    assert args.func is run_new
    assert (args.count, args.json) == (3, True)

    args = parser.parse_args(
        [
            "uuid",
            "assign",
            "--check",
            "--json",
            "--data-dir",
            "d",
            "--stores-dir",
            "s",
        ]
    )
    assert args.func is run_assign
    assert (args.check, args.json) == (True, True)
    assert (args.data_dir, args.stores_dir) == ("d", "s")

    args = parser.parse_args(["uuid", "find", U1, "--json"])
    assert args.func is run_find
    assert args.uuid == U1
    assert (args.data_dir, args.stores_dir) == ("data", "stores")

    args = parser.parse_args(["uuid", "check", "--allow-missing-uuids", "--json"])
    assert args.func is run_check
    assert args.allow_missing_uuids is True
    assert args.json is True

    args = parser.parse_args(["uuid", "continuity", "--base", "origin/main", "--json"])
    assert args.func is run_continuity
    assert args.base == "origin/main"

    args = parser.parse_args(["uuid", "list", "--json"])
    assert args.func is run_list
    assert args.json is True


def test_uuid_without_action_prints_help_and_fails(capsys):
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    register_subcommand(subparsers)

    args = parser.parse_args(["uuid"])
    assert args.func(args) == 1
    assert "usage:" in capsys.readouterr().out


# --------------------------------------------------------------------------- #
# new
# --------------------------------------------------------------------------- #
def test_run_new_prints_valid_unique_uuids(capsys):
    assert run_new(argparse.Namespace(count=3, json=True)) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["success"] is True
    assert len(result["uuids"]) == 3
    assert len(set(result["uuids"])) == 3
    assert all(UUID_RE.match(value) for value in result["uuids"])

    assert run_new(argparse.Namespace(count=2)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2
    assert all(UUID_RE.match(line) for line in lines)

    assert run_new(argparse.Namespace(count=0, json=False)) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1


# --------------------------------------------------------------------------- #
# assign
# --------------------------------------------------------------------------- #
def make_full_tree(tmp_path):
    """Create data/ + stores/ with one entity of every UUID-bearing type."""
    data = tmp_path / "data"
    stores = tmp_path / "stores"
    write_json(data / "acme" / "brand.json", {"id": "acme", "name": "Acme"})
    write_json(data / "acme" / "PLA" / "material.json", {"id": "PLA", "name": "PLA"})
    write_json(
        data / "acme" / "PLA" / "basic" / "filament.json",
        {"id": "basic", "name": "Basic PLA"},
    )
    write_json(
        data / "acme" / "PLA" / "basic" / "red" / "variant.json",
        {"id": "red", "name": "Red"},
    )
    write_json(
        data / "acme" / "PLA" / "basic" / "red" / "sizes.json",
        [{"filament_weight": 1000, "diameter": 1.75}],
    )
    write_json(stores / "shop" / "store.json", {"id": "shop", "name": "Shop"})
    return data, stores


def test_assign_fills_every_entity_type_and_writes_files(tmp_path, capsys):
    data, stores = make_full_tree(tmp_path)
    rc = run_assign(make_args(data, stores, check=False, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out == {
        "success": True,
        "assigned": 6,
        "files_written": 6,
        "parse_errors": [],
        "total": 6,
    }

    brand = json.loads((data / "acme" / "brand.json").read_text(encoding="utf-8"))
    material = json.loads((data / "acme" / "PLA" / "material.json").read_text(encoding="utf-8"))
    filament = json.loads(
        (data / "acme" / "PLA" / "basic" / "filament.json").read_text(encoding="utf-8")
    )
    variant = json.loads(
        (data / "acme" / "PLA" / "basic" / "red" / "variant.json").read_text(encoding="utf-8")
    )
    sizes = json.loads(
        (data / "acme" / "PLA" / "basic" / "red" / "sizes.json").read_text(encoding="utf-8")
    )
    store = json.loads((stores / "shop" / "store.json").read_text(encoding="utf-8"))
    uuids = [
        brand["uuid"],
        material["uuid"],
        filament["uuid"],
        variant["uuid"],
        sizes[0]["uuid"],
        store["uuid"],
    ]
    assert all(UUID_RE.match(value) for value in uuids)
    assert len(set(uuids)) == 6
    assert next(iter(brand)) == "uuid"
    assert sizes[0]["filament_weight"] == 1000
    assert (data / "acme" / "brand.json").read_text(encoding="utf-8").startswith('{\n  "uuid": ')


def test_assign_text_preserves_existing_and_is_idempotent(tmp_path, capsys):
    data, stores = make_full_tree(tmp_path)
    brand_path = data / "acme" / "brand.json"
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    brand["uuid"] = U1
    write_json(brand_path, brand)

    rc = run_assign(make_args(data, stores, check=False))
    assert rc == 0
    assert (
        capsys.readouterr().out.strip() == "Assigned 5 UUID(s) across 5 file(s) (6 entities total)."
    )
    assert json.loads(brand_path.read_text(encoding="utf-8"))["uuid"] == U1

    rc = run_assign(make_args(data, stores, check=False))
    assert rc == 0
    assert (
        capsys.readouterr().out.strip() == "Assigned 0 UUID(s) across 0 file(s) (6 entities total)."
    )


def test_assign_skips_collisions_with_existing_uuids(tmp_path, capsys, monkeypatch):
    data, stores = make_tree(
        tmp_path,
        [{"name": "acme", "uuid": U1}, {"name": "beta"}],
    )
    values = iter([U1, U2])
    monkeypatch.setattr("ofd.commands.uuid.generate_canonical_uuid", lambda: next(values))

    rc = run_assign(make_args(data, stores, check=False, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["assigned"] == 1
    beta = json.loads((data / "beta" / "brand.json").read_text(encoding="utf-8"))
    assert beta["uuid"] == U2


def test_assign_check_reports_missing_without_writing(tmp_path, capsys):
    data, stores = make_full_tree(tmp_path)
    before = {
        path.relative_to(tmp_path): path.read_text(encoding="utf-8")
        for path in tmp_path.rglob("*.json")
    }

    rc = run_assign(make_args(data, stores, check=True))
    out = capsys.readouterr().out
    assert rc == 1
    assert "6 entities missing a UUID:" in out

    rc = run_assign(make_args(data, stores, check=True, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["success"] is False
    assert out["missing_count"] == 6
    assert out["total"] == 6
    assert out["parse_errors"] == []
    assert {entry["type"] for entry in out["missing"]} == {
        "brand",
        "material",
        "filament",
        "variant",
        "size",
        "store",
    }

    after = {
        path.relative_to(tmp_path): path.read_text(encoding="utf-8")
        for path in tmp_path.rglob("*.json")
    }
    assert before == after


def test_assign_check_clean_and_singular_text(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [{"name": "acme", "uuid": U1}, {"name": "beta", "uuid": U2}],
    )
    rc = run_assign(make_args(data, stores, check=True))
    assert rc == 0
    assert capsys.readouterr().out.strip() == "All 2 entities have a UUID."

    root = tmp_path / "single"
    root.mkdir()
    data, stores = make_tree(root, [{"name": "acme"}])
    rc = run_assign(make_args(data, stores, check=True))
    assert rc == 1
    assert "1 entity missing a UUID:" in capsys.readouterr().out


def test_unparseable_json_is_reported_by_assign_and_check(tmp_path, capsys):
    data, stores = make_full_tree(tmp_path)
    (data / "acme" / "brand.json").write_text("{not json", encoding="utf-8")

    rc = run_assign(make_args(data, stores, check=True))
    out = capsys.readouterr().out
    assert rc == 1
    assert "1 unparseable file(s):" in out
    assert "brand.json" in out
    assert "5 entities missing a UUID:" in out

    rc = run_assign(make_args(data, stores, check=True, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["success"] is False
    assert len(out["parse_errors"]) == 1
    assert out["parse_errors"][0]["path"].endswith("brand.json")

    rc = run_assign(make_args(data, stores, check=False, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert out["success"] is False
    assert out["assigned"] == 5
    assert len(out["parse_errors"]) == 1


# --------------------------------------------------------------------------- #
# check text output
# --------------------------------------------------------------------------- #
def test_check_text_reports_clean_and_unassigned_summary(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [{"name": "acme", "uuid": U1}, {"name": "beta", "uuid": U2}],
    )
    rc = run_check(make_args(data, stores))
    assert rc == 0
    assert capsys.readouterr().out.strip() == "All 2 entities have valid, unique UUIDs."

    root = tmp_path / "mixed"
    root.mkdir()
    data, stores = make_tree(root, [{"name": "acme", "uuid": U1}, {"name": "beta"}])
    rc = run_check(make_args(data, stores, allow_missing_uuids=True))
    assert rc == 0
    assert (
        capsys.readouterr().out.strip()
        == "1 of 2 entities have valid, unique UUIDs (1 unassigned)."
    )


def test_check_text_reports_missing_and_malformed(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [{"name": "acme", "uuid": "bad-uuid"}, {"name": "beta"}],
    )
    rc = run_check(make_args(data, stores))
    out = capsys.readouterr().out
    assert rc == 1
    assert "1 malformed UUID(s):" in out
    assert "bad-uuid" in out
    assert "1 entity missing a UUID:" in out


def test_check_text_reports_duplicates(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [{"name": "acme", "uuid": U1}, {"name": "beta", "uuid": U1}],
    )
    rc = run_check(make_args(data, stores))
    out = capsys.readouterr().out
    assert rc == 1
    assert "1 duplicated UUID(s):" in out
    assert U1 in out


def test_check_text_reports_all_moved_from_problems(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [
            {"name": "self", "uuid": U2, "moved_from": ["nope", U2]},
            {"name": "live", "uuid": U1},
            {"name": "one", "uuid": U3, "moved_from": [U1]},
            {"name": "two", "uuid": U4, "moved_from": [U1]},
        ],
    )
    rc = run_check(make_args(data, stores))
    out = capsys.readouterr().out
    assert rc == 1
    assert "1 malformed moved_from UUID(s):" in out
    assert "1 self-referential moved_from UUID(s):" in out
    assert "2 moved_from UUID(s) colliding with a live UUID:" in out
    assert "1 moved_from UUID(s) claimed by multiple entities:" in out


def test_check_text_reports_parse_errors(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U1}])
    (data / "broken").mkdir()
    (data / "broken" / "brand.json").write_text("{broken", encoding="utf-8")
    rc = run_check(make_args(data, stores))
    out = capsys.readouterr().out
    assert rc == 1
    assert "1 unparseable file(s):" in out
    assert "broken" in out


# --------------------------------------------------------------------------- #
# find / list / missing dirs
# --------------------------------------------------------------------------- #
def test_find_text_direct_miss_and_case_insensitive_input(tmp_path, capsys):
    data, stores = make_tree(tmp_path, [{"name": "acme", "uuid": U1}])

    rc = run_find(make_args(data, stores, uuid=U1, json=False))
    out = capsys.readouterr().out
    assert rc == 0
    assert out == f"brand     {data / 'acme' / 'brand.json'}\n"

    rc = run_find(make_args(data, stores, uuid=U4, json=False))
    captured = capsys.readouterr()
    assert rc == 1
    assert captured.out == ""
    assert f"No entity found with UUID {U4}" in captured.err

    rc = run_find(make_args(data, stores, uuid=U1.upper(), json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["success"] is True
    assert out["matches"][0]["current_uuid"] == U1


def test_list_json_and_text_only_include_assigned(tmp_path, capsys):
    data, stores = make_tree(
        tmp_path,
        [{"name": "acme", "uuid": U1}, {"name": "beta"}],
    )
    rc = run_list(make_args(data, stores, json=True))
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["success"] is True
    assert out["count"] == 1
    assert out["entities"] == [
        {"uuid": U1, "type": "brand", "path": str(data / "acme" / "brand.json")}
    ]

    rc = run_list(make_args(data, stores, json=False))
    lines = capsys.readouterr().out.splitlines()
    assert rc == 0
    assert len(lines) == 1
    assert lines[0].startswith(f"{U1}  brand")
    assert lines[0].endswith(str(data / "acme" / "brand.json"))


@pytest.mark.parametrize(
    "func,extra",
    [
        (run_assign, {"check": False}),
        (run_find, {"uuid": U1}),
        (run_check, {}),
        (run_continuity, {"base": "HEAD"}),
        (run_list, {}),
    ],
)
def test_commands_report_missing_data_dir(tmp_path, capsys, func, extra):
    stores = tmp_path / "stores"
    stores.mkdir()
    args = argparse.Namespace(
        data_dir=str(tmp_path / "missing"),
        stores_dir=str(stores),
        json=True,
        **extra,
    )
    assert func(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Data directory" in captured.err


def test_commands_report_missing_stores_dir(tmp_path, capsys):
    data = tmp_path / "data"
    data.mkdir()
    args = make_args(data, tmp_path / "missing", check=False)
    assert run_assign(args) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Stores directory" in captured.err


# --------------------------------------------------------------------------- #
# continuity text output and step summary
# --------------------------------------------------------------------------- #
@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_run_continuity_text_and_step_summary(tmp_path, capsys, monkeypatch):
    data, stores = make_filament(tmp_path)
    (stores / ".keep").write_text("", encoding="utf-8")

    def git(*argv):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *argv],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "base")

    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    rc = run_continuity(make_args(data, stores, base="HEAD", json=False))
    assert rc == 0
    assert capsys.readouterr().out.strip() == "Every canonical UUID present at HEAD still resolves."

    shutil.rmtree(data / "acme" / "TPE" / "flex")
    make_filament(tmp_path, "flex_920", "natural", var=None, spool=None)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    rc = run_continuity(make_args(data, stores, base="HEAD", json=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "2 canonical UUID(s) present at HEAD no longer resolve:" in out
    assert VAR in out
    assert SPOOL in out
    assert CONTINUITY_HINT in out

    report = summary.read_text(encoding="utf-8")
    assert "### 2 canonical UUID(s) lost relative to `HEAD`" in report
    assert f"| `{VAR}` | variant | `data/acme/TPE/flex/blanco/variant.json` |" in report
    assert f"| `{SPOOL}` | size | `data/acme/TPE/flex/blanco/sizes.json[0]` |" in report
    assert CONTINUITY_HINT in report
