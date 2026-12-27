"""The ``ofd script`` command (ofd/commands/script.py)."""

import argparse
import sys

import pytest

import ofd.base as base
import ofd.scripts  # noqa: F401
from ofd.commands import script


def _parser():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    script.register_subcommand(subparsers)
    return parser


def test_parser_defaults():
    args = _parser().parse_args(["script"])

    assert args.command == "script"
    assert args.list is False
    assert args.script_name is None
    assert args.script_args == []
    assert args.func is script.run_script


def test_parser_list_flag():
    args = _parser().parse_args(["script", "--list"])
    assert args.list is True
    assert args.script_name is None
    assert args.script_args == []


def test_parser_script_name_and_arguments():
    args = _parser().parse_args(["script", "style_data", "--dry-run", "--json"])

    assert args.list is False
    assert args.script_name == "style_data"
    assert args.script_args == ["--dry-run", "--json"]


def test_script_name_completer_matches_registry(monkeypatch):
    monkeypatch.setattr(
        base,
        "_script_registry",
        {"style_data": object, "other": object, "sync": object},
    )

    assert script._script_name_completer("st", None) == ["style_data"]
    assert script._script_name_completer("", None) == [
        "other",
        "style_data",
        "sync",
    ]


def test_script_name_completer_returns_empty_when_import_fails(monkeypatch):
    monkeypatch.setitem(sys.modules, "ofd.scripts", None)

    assert script._script_name_completer("", None) == []


@pytest.mark.parametrize(("list_flag", "name"), [(True, None), (False, None)])
def test_run_script_lists_when_no_scripts_exist(monkeypatch, capsys, list_flag, name):
    monkeypatch.setattr(script, "list_scripts", lambda: [])
    args = argparse.Namespace(list=list_flag, script_name=name, script_args=[])

    assert script.run_script(args) == 0

    assert capsys.readouterr().out == (
        "No scripts available.\n\n"
        "Scripts can be added by creating classes that extend BaseScript\n"
        "in the ofd/scripts/ directory and decorating them with @register_script\n"
    )


def test_run_script_lists_scripts_and_key_args(monkeypatch, capsys):
    listed = [
        ("alpha", "Alpha description", ["--a", "--b"]),
        ("beta", "Beta description", ["--x", "--y", "--z", "--w"]),
        ("gamma", "Gamma description", []),
    ]
    monkeypatch.setattr(script, "list_scripts", lambda: listed)
    args = argparse.Namespace(list=True, script_name=None, script_args=[])

    assert script.run_script(args) == 0

    assert capsys.readouterr().out == (
        "Available scripts:\n\n"
        "  alpha\n"
        "      Alpha description\n"
        "      Args: [--a] [--b]\n\n"
        "  beta\n"
        "      Beta description\n"
        "      Args: [--x] [--y] [--z] ...\n\n"
        "  gamma\n"
        "      Gamma description\n\n"
        "Usage: ofd script <script_name> [options]\n"
        "Use 'ofd script <script_name> --help' for script-specific options.\n"
    )


def test_run_script_unknown_script(monkeypatch, capsys):
    monkeypatch.setattr(script, "get_script", lambda name: None)
    args = argparse.Namespace(list=False, script_name="nope", script_args=[])

    assert script.run_script(args) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "Error: Unknown script 'nope'\n\nUse 'ofd script --list' to see available scripts.\n"
    )


def test_run_script_instantiates_and_runs_script(monkeypatch):
    calls = []

    class FakeScript:
        def __init__(self):
            calls.append("init")

        def main(self, args):
            calls.append(("main", args))
            return 7

    monkeypatch.setattr(script, "get_script", lambda name: FakeScript if name == "demo" else None)
    args = argparse.Namespace(list=False, script_name="demo", script_args=["--dry-run", "--x", "1"])

    assert script.run_script(args) == 7
    assert calls == ["init", ("main", ["--dry-run", "--x", "1"])]


def test_run_script_warns_when_scripts_module_cannot_be_imported(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "ofd.scripts", None)
    monkeypatch.setattr(script, "list_scripts", lambda: [])
    args = argparse.Namespace(list=True, script_name=None, script_args=[])

    assert script.run_script(args) == 0

    captured = capsys.readouterr()
    assert captured.err.startswith("Warning: Could not import scripts module:")
    assert captured.out.startswith("No scripts available.")
