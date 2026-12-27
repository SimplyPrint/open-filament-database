"""The ``ofd validate`` command (ofd/commands/validate.py)."""

import argparse
import io
import json
import os
from types import SimpleNamespace

import pytest

from ofd.commands import validate
from ofd.validation import ValidationError, ValidationLevel


class FakeResult:
    def __init__(self, errors=()):
        self.errors = list(errors)

    @property
    def is_valid(self):
        return self.error_count == 0

    @property
    def error_count(self):
        return sum(1 for e in self.errors if e.level.value == "ERROR")

    @property
    def warning_count(self):
        return sum(1 for e in self.errors if e.level.value == "WARNING")

    def merge(self, other):
        self.errors.extend(other.errors)

    def to_dict(self):
        return {
            "valid": self.is_valid,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "errors": [e.to_dict() for e in self.errors],
        }


class FakeOrchestrator:
    def __init__(self, **kwargs):
        self.init_kwargs = kwargs
        self.calls = []
        self.results = {}

    def _record(self, name, *args):
        self.calls.append((name, *args))
        return self.results.get(name, FakeResult())

    def validate_all(self, changes_json=None):
        return self._record("validate_all", changes_json)

    def validate_json_files(self):
        return self._record("validate_json_files")

    def validate_logo_files(self):
        return self._record("validate_logo_files")

    def validate_folder_names(self):
        return self._record("validate_folder_names")

    def validate_store_ids(self):
        return self._record("validate_store_ids")

    def validate_gtin(self):
        return self._record("validate_gtin")

    def validate_fiber_consistency(self):
        return self._record("validate_fiber_consistency")

    def validate_data_quality(self):
        return self._record("validate_data_quality")


@pytest.fixture(autouse=True)
def fake_results(monkeypatch):
    monkeypatch.setattr(validate, "ValidationResult", FakeResult)
    monkeypatch.setattr(validate, "_color", False)


@pytest.fixture
def orchestrators(monkeypatch):
    created = []
    results = {}

    class RecordingOrchestrator(FakeOrchestrator):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.results.update(results)
            created.append(self)

    monkeypatch.setattr(validate, "ValidationOrchestrator", RecordingOrchestrator)
    return SimpleNamespace(created=created, results=results)


def _error(level, category, message, path=None):
    return ValidationError(level, category, message, path)


def _args(tmp_path, **overrides):
    values = {
        "json_files": False,
        "logos": False,
        "folder_names": False,
        "store_ids": False,
        "gtin": False,
        "fiber_consistency": False,
        "data_quality": False,
        "json": False,
        "progress": False,
        "data_dir": str(tmp_path / "data"),
        "stores_dir": str(tmp_path / "stores"),
        "apply_changes": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def _prepared(tmp_path, **overrides):
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "stores").mkdir(exist_ok=True)
    return _args(tmp_path, **overrides)


def _parser():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate.register_subcommand(subparsers)
    return parser


def test_parser_defaults():
    args = _parser().parse_args(["validate"])

    assert args.command == "validate"
    assert args.json_files is False
    assert args.logos is False
    assert args.folder_names is False
    assert args.store_ids is False
    assert args.gtin is False
    assert args.fiber_consistency is False
    assert args.data_quality is False
    assert args.json is False
    assert args.progress is False
    assert args.data_dir == "data"
    assert args.stores_dir == "stores"
    assert args.apply_changes is None
    assert args.func is validate.run_validate


def test_parser_options():
    args = _parser().parse_args(
        [
            "validate",
            "--json-files",
            "--logo-files",
            "--folder-names",
            "--store-ids",
            "--gtin",
            "--fiber-consistency",
            "--data-quality",
            "--json",
            "--progress",
            "--data-dir",
            "custom-data",
            "--stores-dir",
            "custom-stores",
            "--apply-changes",
            "pending.json",
        ]
    )

    assert (
        args.json_files,
        args.logos,
        args.folder_names,
        args.store_ids,
        args.gtin,
        args.fiber_consistency,
        args.data_quality,
    ) == (True,) * 7
    assert (args.json, args.progress) == (True, True)
    assert (args.data_dir, args.stores_dir) == ("custom-data", "custom-stores")
    assert args.apply_changes == "pending.json"


def test_parser_logos_alias():
    args = _parser().parse_args(["validate", "--logos"])
    assert args.logos is True


@pytest.mark.parametrize(
    ("helper", "code"),
    [
        (validate._red, "31"),
        (validate._green, "32"),
        (validate._yellow, "33"),
        (validate._cyan, "36"),
        (validate._bold, "1"),
        (validate._dim, "2"),
    ],
)
def test_colour_helpers(monkeypatch, helper, code):
    monkeypatch.setattr(validate, "_color", False)
    assert helper("text") == "text"

    monkeypatch.setattr(validate, "_color", True)
    assert helper("text") == f"\033[{code}mtext\033[0m"


def test_missing_data_directory(tmp_path, orchestrators, capsys):
    args = _args(tmp_path)

    assert validate.run_validate(args) == 1

    assert capsys.readouterr().err == (
        f"Error: Data directory '{tmp_path / 'data'}' does not exist\n"
    )
    assert orchestrators.created == []


def test_missing_stores_directory(tmp_path, orchestrators, capsys):
    (tmp_path / "data").mkdir()
    args = _args(tmp_path)

    assert validate.run_validate(args) == 1

    assert capsys.readouterr().err == (
        f"Error: Stores directory '{tmp_path / 'stores'}' does not exist\n"
    )
    assert orchestrators.created == []


def test_runs_all_validations_by_default(tmp_path, orchestrators, capsys):
    args = _prepared(tmp_path)

    assert validate.run_validate(args) == 0

    (orch,) = orchestrators.created
    assert orch.init_kwargs == {
        "data_dir": tmp_path / "data",
        "stores_dir": tmp_path / "stores",
        "max_workers": os.cpu_count(),
        "progress_mode": False,
    }
    assert orch.calls == [("validate_all", None)]
    captured = capsys.readouterr()
    assert captured.out == ("Running all validations...\n\n+ All validations passed!\n")
    assert captured.err == ""


def test_runs_every_specific_validation(tmp_path, orchestrators, capsys):
    args = _prepared(
        tmp_path,
        json_files=True,
        logos=True,
        folder_names=True,
        store_ids=True,
        gtin=True,
        fiber_consistency=True,
        data_quality=True,
        progress=True,
    )

    assert validate.run_validate(args) == 0

    (orch,) = orchestrators.created
    assert orch.init_kwargs["progress_mode"] is True
    assert orch.calls == [
        ("validate_json_files",),
        ("validate_logo_files",),
        ("validate_folder_names",),
        ("validate_store_ids",),
        ("validate_gtin",),
        ("validate_fiber_consistency",),
        ("validate_data_quality",),
    ]
    captured = capsys.readouterr()
    assert captured.out == "\n+ All validations passed!\n"
    assert captured.err == ""


def test_apply_changes_file_skips_on_disk_only_checks(tmp_path, orchestrators, capsys):
    changes = tmp_path / "pending.json"
    changes.write_text('{"changes": []}', encoding="utf-8")
    args = _prepared(
        tmp_path,
        json_files=True,
        fiber_consistency=True,
        data_quality=True,
        apply_changes=str(changes),
    )

    assert validate.run_validate(args) == 0

    (orch,) = orchestrators.created
    assert orch.calls == [("validate_json_files",)]
    assert capsys.readouterr().err == (
        "Skipping fiber-consistency: it runs against on-disk data and "
        "cannot apply --apply-changes.\n"
        "Skipping data-quality: it runs against on-disk data and "
        "cannot apply --apply-changes.\n"
    )


def test_apply_changes_from_stdin(tmp_path, orchestrators, monkeypatch):
    monkeypatch.setattr(validate.sys, "stdin", io.StringIO('{"answer": "changes"}'))
    args = _prepared(tmp_path, apply_changes="-")

    assert validate.run_validate(args) == 0

    (orch,) = orchestrators.created
    assert orch.calls == [("validate_all", '{"answer": "changes"}')]


def test_apply_changes_stdin_skips_on_disk_only_checks(
    tmp_path, orchestrators, monkeypatch, capsys
):
    monkeypatch.setattr(validate.sys, "stdin", io.StringIO("{}"))
    args = _prepared(
        tmp_path,
        fiber_consistency=True,
        data_quality=True,
        apply_changes="-",
    )

    assert validate.run_validate(args) == 0

    (orch,) = orchestrators.created
    assert orch.calls == []
    captured = capsys.readouterr()
    assert captured.out == "\n+ All validations passed!\n"
    assert captured.err == (
        "Skipping fiber-consistency: it runs against on-disk data and "
        "cannot apply --apply-changes.\n"
        "Skipping data-quality: it runs against on-disk data and "
        "cannot apply --apply-changes.\n"
    )


def test_apply_changes_file_is_passed_to_validate_all(tmp_path, orchestrators):
    changes = tmp_path / "pending.json"
    changes.write_text("pending payload", encoding="utf-8")
    args = _prepared(tmp_path, apply_changes=str(changes))

    assert validate.run_validate(args) == 0

    (orch,) = orchestrators.created
    assert orch.calls == [("validate_all", "pending payload")]


def test_missing_changes_file(tmp_path, orchestrators, capsys):
    missing = tmp_path / "missing.json"
    args = _prepared(tmp_path, apply_changes=str(missing))

    assert validate.run_validate(args) == 1

    assert capsys.readouterr().err == (f"Error: Changes file '{missing}' does not exist\n")
    assert orchestrators.created[0].calls == []


@pytest.mark.parametrize(
    ("flag", "method"),
    [
        ("json_files", "validate_json_files"),
        ("logos", "validate_logo_files"),
        ("folder_names", "validate_folder_names"),
        ("store_ids", "validate_store_ids"),
        ("gtin", "validate_gtin"),
        ("fiber_consistency", "validate_fiber_consistency"),
        ("data_quality", "validate_data_quality"),
    ],
)
def test_specific_validator_errors_fail_the_command(tmp_path, orchestrators, capsys, flag, method):
    message = f"{method} broke"
    error = _error(ValidationLevel.Error, "schema", message, "data/x.json")
    orchestrators.results[method] = FakeResult([error])
    args = _prepared(tmp_path, **{flag: True})

    assert validate.run_validate(args) == 1

    (orch,) = orchestrators.created
    assert orch.calls == [(method,)]
    assert capsys.readouterr().out == (
        f"\nschema (1 errors):\n  ERROR  {message} data/x.json\n\nx Validation failed: 1 errors\n"
    )


@pytest.mark.parametrize("progress", [False, True], ids=["indented", "progress"])
@pytest.mark.parametrize("invalid", [False, True], ids=["valid", "invalid"])
def test_default_all_validations_json_output(tmp_path, orchestrators, capsys, progress, invalid):
    errors = [_error(ValidationLevel.Error, "schema", "bad json", "data/a.json")] if invalid else []
    result = FakeResult(errors)
    orchestrators.results["validate_all"] = result
    args = _prepared(tmp_path, json=True, progress=progress)

    assert validate.run_validate(args) == int(invalid)

    (orch,) = orchestrators.created
    assert orch.calls == [("validate_all", None)]
    assert orch.init_kwargs["progress_mode"] is progress
    out = capsys.readouterr().out
    assert json.loads(out) == result.to_dict()
    expected = json.dumps(result.to_dict()) if progress else json.dumps(result.to_dict(), indent=2)
    assert out == expected + "\n"


def test_relative_directories_resolve_from_project_root(tmp_path, orchestrators, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "stores").mkdir()
    monkeypatch.setattr(validate, "project_root", tmp_path)
    args = _args(tmp_path, data_dir="data", stores_dir="stores")

    assert validate.run_validate(args) == 0

    (orch,) = orchestrators.created
    assert orch.init_kwargs["data_dir"] == tmp_path / "data"
    assert orch.init_kwargs["stores_dir"] == tmp_path / "stores"


def test_json_output_for_warnings_only(tmp_path, orchestrators, capsys):
    warning = _error(ValidationLevel.Warning, "naming", "odd name", "data/x.json")
    result = FakeResult([warning])
    orchestrators.results["validate_json_files"] = result
    args = _prepared(tmp_path, json_files=True, json=True)

    assert validate.run_validate(args) == 0

    assert capsys.readouterr().out == json.dumps(result.to_dict(), indent=2) + "\n"


def test_json_output_compact_in_progress_mode(tmp_path, orchestrators, capsys):
    error = _error(ValidationLevel.Error, "schema", "bad json", "data/a.json")
    result = FakeResult([error])
    orchestrators.results["validate_json_files"] = result
    args = _prepared(tmp_path, json_files=True, json=True, progress=True)

    assert validate.run_validate(args) == 1

    assert capsys.readouterr().out == json.dumps(result.to_dict()) + "\n"


def test_text_output_groups_errors_and_warnings(tmp_path, orchestrators, capsys):
    errors = [
        _error(ValidationLevel.Error, "schema", "bad json", "data/a.json"),
        _error(ValidationLevel.Warning, "schema", "warn json", "data/b.json"),
        _error(ValidationLevel.Warning, "schema", "warn no path", None),
        _error(ValidationLevel.Error, "gtin", "bad gtin", "data/c.json"),
    ]
    orchestrators.results["validate_json_files"] = FakeResult(errors)
    args = _prepared(tmp_path, json_files=True)

    assert validate.run_validate(args) == 1

    assert capsys.readouterr().out == (
        "\ngtin (1 errors):\n"
        "  ERROR  bad gtin data/c.json\n"
        "\nschema (1 errors, 2 warnings):\n"
        "  ERROR  bad json data/a.json\n"
        "  WARN   warn json data/b.json\n"
        "  WARN   warn no path\n"
        "\nx Validation failed: 2 errors, 2 warnings\n"
    )


def test_text_output_warnings_only_passes(tmp_path, orchestrators, capsys):
    warning = _error(ValidationLevel.Warning, "naming", "odd name", None)
    orchestrators.results["validate_json_files"] = FakeResult([warning])
    args = _prepared(tmp_path, json_files=True)

    assert validate.run_validate(args) == 0

    assert capsys.readouterr().out == (
        "\nnaming (1 warnings):\n  WARN   odd name\n\n+ All validations passed (1 warnings)\n"
    )
