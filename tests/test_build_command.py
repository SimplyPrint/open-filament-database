"""The ``ofd build`` command (ofd/commands/build.py)."""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from ofd.commands import build

EXPORTERS = (
    "export_json",
    "export_sqlite",
    "export_sqlite_stores",
    "export_csv",
    "export_api",
    "export_orca",
    "export_spoolman",
    "export_uuid_index",
    "export_html",
    "export_credit_kit",
    "export_badges",
    "export_directory_listings",
)


def _parser():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    build.register_subcommand(subparsers)
    return parser


def _args(tmp_path, **overrides):
    values = {
        "data_dir": str(tmp_path / "data"),
        "stores_dir": str(tmp_path / "stores"),
        "output_dir": str(tmp_path / "out"),
        "version": "1.2.3",
        "skip_json": False,
        "skip_sqlite": False,
        "skip_csv": False,
        "skip_api": False,
        "skip_orca": False,
        "skip_spoolman": False,
        "skip_html": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _install_fakes(
    monkeypatch,
    *,
    commit="0123456789abcdef0123456789abcdef",
    error_count=0,
    warning_count=0,
    has_errors=False,
):
    db = object()
    crawl_result = object()
    mocks = {}

    def fake(name, **attrs):
        mock = MagicMock()
        for key, value in attrs.items():
            setattr(mock, key, value)
        monkeypatch.setattr(build, name, mock)
        mocks[name] = mock
        return mock

    mocks["crawl_data"] = fake("crawl_data", return_value=(db, crawl_result))
    for name in EXPORTERS:
        mocks[name] = fake(name)
    mocks["calculate_checksums"] = fake("calculate_checksums", return_value={"a.json": "abc"})
    mocks["write_manifest"] = fake("write_manifest")
    mocks["get_current_timestamp"] = fake(
        "get_current_timestamp", return_value="2026-12-29T12:00:00+00:00"
    )
    mocks["get_git_commit"] = fake("get_git_commit", return_value=commit)

    instances = []

    class FakeBuildResult:
        def __init__(self):
            self.merged = []
            self.errors = [object()] if has_errors else []
            self.error_count = error_count
            self.warning_count = warning_count
            self.has_errors = has_errors
            self.summary_printed = False
            instances.append(self)

        def merge(self, other):
            self.merged.append(other)

        def print_summary(self):
            self.summary_printed = True

    monkeypatch.setattr(build, "BuildResult", FakeBuildResult)
    mocks["BuildResult"] = FakeBuildResult
    return mocks, db, crawl_result, instances


def test_parser_defaults():
    args = _parser().parse_args(["build"])

    assert args.command == "build"
    assert args.output_dir == "dist"
    assert args.data_dir == "data"
    assert args.stores_dir == "stores"
    assert args.version is None
    assert args.skip_json is False
    assert args.skip_sqlite is False
    assert args.skip_csv is False
    assert args.skip_api is False
    assert args.skip_orca is False
    assert args.skip_spoolman is False
    assert args.skip_html is False
    assert args.func is build.run_build


def test_parser_short_options_and_all_skip_flags():
    args = _parser().parse_args(
        [
            "build",
            "-o",
            "custom-out",
            "-d",
            "custom-data",
            "-s",
            "custom-stores",
            "-v",
            "2026.12.29",
            "--skip-json",
            "--skip-sqlite",
            "--skip-csv",
            "--skip-api",
            "--skip-orca",
            "--skip-spoolman",
            "--skip-html",
        ]
    )

    assert args.output_dir == "custom-out"
    assert args.data_dir == "custom-data"
    assert args.stores_dir == "custom-stores"
    assert args.version == "2026.12.29"
    assert args.skip_json is True
    assert args.skip_sqlite is True
    assert args.skip_csv is True
    assert args.skip_api is True
    assert args.skip_orca is True
    assert args.skip_spoolman is True
    assert args.skip_html is True


def test_parser_long_options():
    args = _parser().parse_args(
        [
            "build",
            "--output-dir",
            "long-out",
            "--data-dir",
            "long-data",
            "--stores-dir",
            "long-stores",
            "--version",
            "9.9.9",
        ]
    )

    assert args.output_dir == "long-out"
    assert args.data_dir == "long-data"
    assert args.stores_dir == "long-stores"
    assert args.version == "9.9.9"


def test_generate_version_uses_utc_date(monkeypatch):
    class FixedDatetime:
        @staticmethod
        def now(tz):
            assert tz is timezone.utc
            return datetime(2026, 12, 29, 23, 59, tzinfo=timezone.utc)

    monkeypatch.setattr(build, "datetime", FixedDatetime)

    assert build.generate_version() == "2026.12.29"


def test_calculate_checksums_hashes_files_and_skips_sha256_files(tmp_path):
    (tmp_path / "a.txt").write_bytes(b"hello")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.bin").write_bytes(b"\x00\x01\x02")
    (tmp_path / "ignored.sha256").write_text("deadbeef")
    (tmp_path / "empty").mkdir()

    checksums = build.calculate_checksums(str(tmp_path))

    assert checksums == {
        "a.txt": hashlib.sha256(b"hello").hexdigest(),
        "sub/b.bin": hashlib.sha256(b"\x00\x01\x02").hexdigest(),
    }
    assert build.calculate_checksums(str(tmp_path / "empty")) == {}


def test_write_manifest_lists_sorted_artifacts(tmp_path, capsys):
    out = tmp_path / "out"
    out.mkdir()
    (out / "a.txt").write_bytes(b"aaa")
    (out / "b.txt").write_bytes(b"bbbbb")

    manifest_file = build.write_manifest(
        str(out), "2026.12.29", "2026-12-29T12:00:00+00:00", {"b.txt": "bbb", "a.txt": "aaa"}
    )

    assert manifest_file == out / "manifest.json"
    manifest = json.loads((out / "manifest.json").read_text())
    assert manifest == {
        "dataset_version": "2026.12.29",
        "generated_at": "2026-12-29T12:00:00+00:00",
        "artifact_count": 2,
        "artifacts": [
            {"path": "a.txt", "sha256": "aaa", "size": 3},
            {"path": "b.txt", "sha256": "bbb", "size": 5},
        ],
    }
    assert f"Written: {manifest_file}" in capsys.readouterr().out


def test_run_build_reports_missing_data_dir(tmp_path, capsys):
    (tmp_path / "stores").mkdir()

    assert build.run_build(_args(tmp_path)) == 1

    err = capsys.readouterr().err
    assert "Data directory" in err and "does not exist" in err
    assert str(tmp_path / "data") in err
    assert not (tmp_path / "out").exists()


def test_run_build_reports_missing_stores_dir(tmp_path, capsys):
    (tmp_path / "data").mkdir()

    assert build.run_build(_args(tmp_path)) == 1

    err = capsys.readouterr().err
    assert "Stores directory" in err and "does not exist" in err
    assert str(tmp_path / "stores") in err
    assert not (tmp_path / "out").exists()


def test_run_build_runs_every_export_by_default(tmp_path, monkeypatch, capsys):
    (tmp_path / "data").mkdir()
    (tmp_path / "stores").mkdir()
    mocks, db, crawl_result, instances = _install_fakes(monkeypatch)
    args = _args(tmp_path)

    assert build.run_build(args) == 0

    out = str(tmp_path / "out")
    data = str(tmp_path / "data")
    stores = str(tmp_path / "stores")
    generated_at = "2026-12-29T12:00:00+00:00"
    commit = "0123456789abcdef0123456789abcdef"
    templates_dir = str(Path(build.__file__).parent.parent / "builder" / "templates")
    builder_schemas_dir = str(Path(build.__file__).parent.parent / "builder" / "schemas")
    config_dir = str(build.project_root / "config")
    reference_dir = str(build.project_root / "reference")
    schemas_dir = str(build.project_root / "schemas")
    docs_badges = str(build.project_root / "docs" / "badges")

    mocks["crawl_data"].assert_called_once_with(data, stores)
    mocks["export_json"].assert_called_once_with(db, out, "1.2.3", generated_at)
    mocks["export_sqlite"].assert_called_once_with(db, out, "1.2.3", generated_at)
    mocks["export_sqlite_stores"].assert_called_once_with(db, out, "1.2.3", generated_at)
    mocks["export_csv"].assert_called_once_with(db, out, "1.2.3", generated_at)
    mocks["export_api"].assert_called_once_with(
        db,
        out,
        "1.2.3",
        generated_at,
        schemas_dir=schemas_dir,
        builder_schemas_dir=builder_schemas_dir,
        data_dir=data,
        stores_dir=stores,
        commit=commit,
        reference_dir=reference_dir,
    )
    mocks["export_orca"].assert_called_once_with(db, out, "1.2.3", generated_at)
    mocks["export_spoolman"].assert_called_once_with(db, out, "1.2.3", generated_at)
    mocks["export_uuid_index"].assert_called_once_with(
        data, stores, str(Path(out) / "api" / "v1" / "uuid-index.json"), "1.2.3", generated_at
    )
    mocks["export_html"].assert_called_once_with(
        db, out, "1.2.3", generated_at, templates_dir, config_dir
    )
    mocks["export_credit_kit"].assert_called_once_with(out, docs_badges)
    mocks["export_badges"].assert_called_once_with(db, out)
    mocks["export_directory_listings"].assert_called_once_with(out, templates_dir)
    mocks["calculate_checksums"].assert_called_once_with(out)
    mocks["write_manifest"].assert_called_once_with(out, "1.2.3", generated_at, {"a.json": "abc"})
    assert instances[0].merged == [crawl_result]
    assert instances[0].summary_printed is True
    assert (tmp_path / "out").is_dir()

    stdout = capsys.readouterr().out
    assert "Open Filament Database Builder" in stdout
    assert "Version: 1.2.3" in stdout
    assert "Commit: 0123456789ab" in stdout
    assert f"Data directory: {data}" in stdout
    assert f"Stores directory: {stores}" in stdout
    assert f"Output directory: {out}" in stdout
    assert "Exporting JSON..." in stdout
    assert "Exporting UUID redirect index..." in stdout
    assert "Generating directory listings..." in stdout
    assert "Build complete!" in stdout
    assert "Total artifacts: 1" in stdout
    assert "Build issues:" not in stdout


def test_run_build_skips_exports_and_returns_one_on_build_errors(tmp_path, monkeypatch, capsys):
    (tmp_path / "data").mkdir()
    (tmp_path / "stores").mkdir()
    mocks, db, crawl_result, instances = _install_fakes(
        monkeypatch, commit=None, error_count=2, warning_count=1, has_errors=True
    )
    mocks["generate_version"] = MagicMock(return_value="2026.12.29")
    monkeypatch.setattr(build, "generate_version", mocks["generate_version"])
    args = _args(
        tmp_path,
        version=None,
        skip_json=True,
        skip_sqlite=True,
        skip_csv=True,
        skip_api=True,
        skip_orca=True,
        skip_spoolman=True,
        skip_html=True,
    )

    assert build.run_build(args) == 1

    out = str(tmp_path / "out")
    data = str(tmp_path / "data")
    stores = str(tmp_path / "stores")
    generated_at = "2026-12-29T12:00:00+00:00"
    for name in EXPORTERS:
        if name not in ("export_uuid_index", "export_badges"):
            assert not mocks[name].called, name
    mocks["generate_version"].assert_called_once_with()
    mocks["export_uuid_index"].assert_called_once_with(
        data, stores, str(Path(out) / "api" / "v1" / "uuid-index.json"), "2026.12.29", generated_at
    )
    mocks["export_badges"].assert_called_once_with(db, out)
    mocks["calculate_checksums"].assert_called_once_with(out)
    mocks["write_manifest"].assert_called_once_with(
        out, "2026.12.29", generated_at, {"a.json": "abc"}
    )
    assert instances[0].merged == [crawl_result]

    stdout = capsys.readouterr().out
    for text in (
        "Skipping JSON export",
        "Skipping SQLite export",
        "Skipping SQLite stores export",
        "Skipping CSV export",
        "Skipping Static API export",
        "Skipping OrcaSlicer preset export",
        "Skipping Spoolman catalog export",
        "Skipping HTML export",
        "Skipping directory listings",
        "Exporting UUID redirect index...",
        "Exporting badges...",
        "Build issues: 2 errors, 1 warnings",
    ):
        assert text in stdout
    assert "Version: 2026.12.29" in stdout
    assert "Commit:" not in stdout
