"""The top-level ``ofd`` parser and dispatch (ofd/__main__.py)."""

import argparse
from types import SimpleNamespace

import pytest

from ofd import __main__ as cli
from ofd.commands import uuid

COMMANDS = (
    "validate",
    "build",
    "serve",
    "script",
    "webui",
    "uuid",
    "claims",
    "review",
    "enrich",
    "automerge",
)


def test_create_parser_registers_every_command():
    parser = cli.create_parser()

    assert parser.prog == "ofd"
    subparsers = next(
        action for action in parser._actions if isinstance(action, argparse._SubParsersAction)
    )
    assert set(COMMANDS) <= set(subparsers.choices)

    args = parser.parse_args(["review", "run", "--pr", "699"])
    assert (args.command, args.action, args.pr) == ("review", "run", 699)


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.create_parser().parse_args(["--version"])

    assert exc.value.code == 0
    assert capsys.readouterr().out == "ofd 1.0.0\n"


def test_help_formatter_metavars():
    parser = argparse.ArgumentParser(prog="ofd", formatter_class=cli.CommandHelpFormatter)
    parser.add_argument("mode", choices=["a", "b"])
    parser.add_argument("sha", metavar="SHA")
    parser.add_argument("--pair", metavar=("A", "B"), nargs=2)
    parser.add_argument("plain")

    help_text = parser.format_help()

    assert "{a,b}" in help_text
    assert "SHA" in help_text
    assert "A B" in help_text
    assert "plain" in help_text


def test_main_dispatches_to_parsed_handler(monkeypatch):
    seen = {}

    def fake_parse(argv):
        seen["argv"] = argv
        return SimpleNamespace(func=lambda args: 7)

    parser = SimpleNamespace(parse_args=fake_parse)

    def fake_autocomplete(value):
        seen["autocomplete"] = value

    monkeypatch.setattr(cli, "create_parser", lambda: parser)
    monkeypatch.setattr(cli.argcomplete, "autocomplete", fake_autocomplete)

    assert cli.main(["--anything"]) == 7

    assert seen == {"autocomplete": parser, "argv": ["--anything"]}


def test_main_prints_help_without_handler(monkeypatch, capsys):
    parser = SimpleNamespace(
        parse_args=lambda argv: SimpleNamespace(),
        print_help=lambda: print("HELP", end=""),
    )
    monkeypatch.setattr(cli, "create_parser", lambda: parser)
    monkeypatch.setattr(cli.argcomplete, "autocomplete", lambda value: None)

    assert cli.main([]) == 1
    assert capsys.readouterr().out == "HELP"


def test_main_builds_parser_and_runs_real_command(monkeypatch):
    monkeypatch.setattr(uuid, "run_new", lambda args: 5)

    assert cli.main(["uuid", "new"]) == 5
