"""The shared script base class, result helper and script registry."""

import argparse
import io
import json
from pathlib import Path

import pytest

import ofd.base as base


class DemoScript(base.BaseScript):
    name = "demo"
    description = "Demo script"

    def configure_parser(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--count", type=int, default=1)
        parser.add_argument("-q", "--quiet", action="store_true")

    def run(self, args: argparse.Namespace) -> base.ScriptResult:
        return base.ScriptResult(message=f"count={args.count}", data={"count": args.count})


@pytest.fixture(autouse=True)
def isolated_registry(monkeypatch):
    monkeypatch.setattr(base, "_script_registry", {})


def test_script_result_defaults_and_to_dict_merges_data():
    result = base.ScriptResult()
    assert result.success is True
    assert result.message == ""
    assert result.data == {}
    assert result.to_dict() == {"success": True, "message": ""}

    assert base.ScriptResult(data={"value": 3, "success": False}).to_dict() == {
        "success": False,
        "message": "",
        "value": 3,
    }


def test_paths_come_from_the_project_root(tmp_path):
    root = tmp_path / "project"
    script = DemoScript(root)
    assert script.project_root == root
    assert script.data_dir == root / "data"
    assert script.stores_dir == root / "stores"
    assert script.schemas_dir == root / "schemas"
    assert script.json_mode is False
    assert script.progress_mode is False
    assert DemoScript().project_root == Path(base.__file__).parent.parent


def test_get_parser_adds_common_and_subclass_options():
    parser = DemoScript().get_parser()
    assert parser.prog == "ofd script demo"
    assert parser.description == "Demo script"

    args = parser.parse_args(["--json", "--progress", "--count", "4", "-q"])
    assert args.json is True
    assert args.progress is True
    assert args.count == 4
    assert args.quiet is True


def test_emit_progress_prints_a_json_event_only_in_progress_mode(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(base.sys, "stdout", out)
    script = DemoScript()
    script.progress_mode = True

    script.emit_progress("build", 50, "halfway")

    assert json.loads(out.getvalue()) == {
        "type": "progress",
        "stage": "build",
        "percent": 50,
        "message": "halfway",
    }


def test_emit_progress_is_silent_without_progress_mode_or_on_a_tty(monkeypatch):
    out = io.StringIO()
    monkeypatch.setattr(base.sys, "stdout", out)
    script = DemoScript()

    script.emit_progress("build", 50)
    assert out.getvalue() == ""

    written = []

    class Tty:
        def isatty(self):
            return True

        def write(self, text):
            written.append(text)

        def flush(self):
            pass

    script.progress_mode = True
    monkeypatch.setattr(base.sys, "stdout", Tty())
    script.emit_progress("build", 50)
    assert written == []


def test_log_respects_json_mode(capsys):
    script = DemoScript()
    script.log("hello")
    assert capsys.readouterr().out == "hello\n"

    script.json_mode = True
    script.log("hidden")
    assert capsys.readouterr().out == ""


def test_main_success_returns_zero_and_prints_nothing(capsys):
    script = DemoScript()
    assert script.main(["--count", "2"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    assert script.json_mode is False
    assert script.progress_mode is False


def test_main_failure_prints_to_stderr_and_returns_one(capsys):
    class Failing(DemoScript):
        def run(self, args):
            return base.ScriptResult(success=False, message="it broke")

    assert Failing().main([]) == 1
    assert capsys.readouterr().err == "Error: it broke\n"


def test_main_catches_an_exception_and_reports_it(capsys):
    class Raising(DemoScript):
        def run(self, args):
            raise RuntimeError("boom")

    assert Raising().main([]) == 1
    assert capsys.readouterr().err == "Error: Script failed with error: boom\n"


def test_main_json_output_is_pretty_or_compact_with_progress(capsys):
    script = DemoScript()

    assert script.main(["--json", "--count", "3"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out) == {"success": True, "message": "count=3", "count": 3}
    assert "\n  " in out

    assert script.main(["--json", "--progress", "--count", "5"]) == 0
    out = capsys.readouterr().out
    assert json.loads(out) == {"success": True, "message": "count=5", "count": 5}
    assert out.count("\n") == 1


def test_main_handles_a_custom_parser_without_mode_flags():
    class Custom(DemoScript):
        def get_parser(self):
            parser = argparse.ArgumentParser()
            return parser

        def run(self, args):
            return base.ScriptResult()

    script = Custom()
    assert script.main([]) == 0
    assert script.json_mode is False
    assert script.progress_mode is False


def test_register_get_and_overwrite_scripts():
    class First(base.BaseScript):
        name = "test_script"
        description = "First"

        def configure_parser(self, parser):
            pass

        def run(self, args):
            return base.ScriptResult()

    assert base.register_script(First) is First
    assert base.get_script("test_script") is First
    assert base.get_script("missing") is None

    class Replacement(First):
        description = "Second"

    base.register_script(Replacement)
    assert base.get_script("test_script") is Replacement


def test_list_scripts_is_sorted_and_lists_long_options_without_common_ones():
    @base.register_script
    class Zeta(base.BaseScript):
        name = "zeta"
        description = "Zeta script"

        def configure_parser(self, parser):
            parser.add_argument("-q", "--quiet", action="store_true")
            parser.add_argument("--threshold", type=int)

        def run(self, args):
            return base.ScriptResult()

    @base.register_script
    class Alpha(base.BaseScript):
        name = "alpha"
        description = "Alpha script"

        def configure_parser(self, parser):
            parser.add_argument("-x", action="store_true")
            parser.add_argument("positional", nargs="?")

        def run(self, args):
            return base.ScriptResult()

    assert base.list_scripts() == [
        ("alpha", "Alpha script", ["-x"]),
        ("zeta", "Zeta script", ["--quiet", "--threshold"]),
    ]


def test_base_script_is_abstract():
    with pytest.raises(TypeError):
        base.BaseScript()
