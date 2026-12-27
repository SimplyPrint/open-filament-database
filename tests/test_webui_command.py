"""The ``ofd webui`` command (ofd/commands/webui.py)."""

import argparse
from types import SimpleNamespace

import pytest

from ofd.commands import webui


def _parser():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    webui.register_subcommand(subparsers)
    return parser


def _args(**overrides):
    values = {
        "port": 5173,
        "host": "localhost",
        "open": False,
        "install": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_parser_defaults():
    args = _parser().parse_args(["webui"])

    assert args.command == "webui"
    assert args.port == 5173
    assert args.host == "localhost"
    assert args.open is False
    assert args.install is False
    assert args.func is webui.run_webui


def test_parser_options():
    args = _parser().parse_args(
        ["webui", "--port", "3000", "--host", "0.0.0.0", "--open", "--install"]
    )

    assert args.port == 3000
    assert args.host == "0.0.0.0"
    assert args.open is True
    assert args.install is True


def test_parser_short_port():
    args = _parser().parse_args(["webui", "-p", "3001"])
    assert args.port == 3001


def test_get_npm_cmd_prefers_resolved_path(monkeypatch):
    monkeypatch.setattr(webui.shutil, "which", lambda name: "/usr/bin/npm")
    assert webui.get_npm_cmd() == ["/usr/bin/npm"]


def test_get_npm_cmd_falls_back_to_name(monkeypatch):
    monkeypatch.setattr(webui.shutil, "which", lambda name: None)
    assert webui.get_npm_cmd() == ["npm"]


@pytest.mark.parametrize(("found", "expected"), [("/usr/bin/npm", True), (None, False)])
def test_check_npm(monkeypatch, found, expected):
    monkeypatch.setattr(webui.shutil, "which", lambda name: found)
    assert webui.check_npm() is expected


def test_check_node_modules(tmp_path, monkeypatch):
    monkeypatch.setattr(webui, "project_root", tmp_path)

    assert webui.check_node_modules() is False

    (tmp_path / "webui" / "node_modules").mkdir(parents=True)
    assert webui.check_node_modules() is True


def test_run_npm_ci(monkeypatch, capsys, tmp_path):
    calls = []

    def fake_run(cmd, cwd):
        calls.append({"cmd": cmd, "cwd": cwd})
        return SimpleNamespace(returncode=3)

    monkeypatch.setattr(webui, "get_npm_cmd", lambda: ["/opt/npm"])
    monkeypatch.setattr(webui.subprocess, "run", fake_run)
    webui_dir = tmp_path / "webui"

    assert webui.run_npm_ci(webui_dir) == 3

    assert calls == [{"cmd": ["/opt/npm", "ci"], "cwd": webui_dir}]
    assert capsys.readouterr().out == "Installing Node.js dependencies...\n"


def test_run_webui_missing_directory(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(webui, "project_root", tmp_path)

    assert webui.run_webui(_args()) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (f"Error: WebUI directory '{tmp_path / 'webui'}' does not exist\n")


def test_run_webui_missing_npm(monkeypatch, capsys, tmp_path):
    (tmp_path / "webui").mkdir()
    monkeypatch.setattr(webui, "project_root", tmp_path)
    monkeypatch.setattr(webui, "check_npm", lambda: False)

    assert webui.run_webui(_args()) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        "Error: npm is not installed or not in PATH\n"
        "\nPlease install Node.js from: https://nodejs.org/\n"
        "Or see: docs/installing-software.md\n"
    )


def test_run_webui_installs_missing_node_modules(monkeypatch, capsys, tmp_path):
    webui_dir = tmp_path / "webui"
    webui_dir.mkdir()
    monkeypatch.setattr(webui, "project_root", tmp_path)
    monkeypatch.setattr(webui, "check_npm", lambda: True)
    monkeypatch.setattr(webui, "check_node_modules", lambda: False)
    monkeypatch.setattr(webui, "get_npm_cmd", lambda: ["npm"])
    ci_calls = []
    dev_calls = []

    def fake_ci(directory):
        ci_calls.append(directory)
        return 0

    def fake_run(cmd, cwd):
        dev_calls.append({"cmd": cmd, "cwd": cwd})
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(webui, "run_npm_ci", fake_ci)
    monkeypatch.setattr(webui.subprocess, "run", fake_run)

    assert webui.run_webui(_args()) == 0

    assert ci_calls == [webui_dir]
    assert dev_calls == [
        {
            "cmd": ["npm", "run", "dev", "--", "--host", "localhost"],
            "cwd": webui_dir,
        }
    ]
    assert capsys.readouterr().out == (
        "Node modules not found, running npm ci...\n"
        "============================================================\n"
        "Open Filament Database - WebUI Development Server\n"
        "============================================================\n"
        "  Starting server at: http://localhost:5173\n"
        "  Press Ctrl+C to stop\n"
        "============================================================\n"
    )


def test_run_webui_install_and_custom_options(monkeypatch, capsys, tmp_path):
    webui_dir = tmp_path / "webui"
    (webui_dir / "node_modules").mkdir(parents=True)
    monkeypatch.setattr(webui, "project_root", tmp_path)
    monkeypatch.setattr(webui, "check_npm", lambda: True)
    monkeypatch.setattr(webui, "get_npm_cmd", lambda: ["npm"])
    ci_calls = []
    dev_calls = []

    def fake_ci(directory):
        ci_calls.append(directory)
        return 0

    def fake_run(cmd, cwd):
        dev_calls.append({"cmd": cmd, "cwd": cwd})
        return SimpleNamespace(returncode=4)

    monkeypatch.setattr(webui, "run_npm_ci", fake_ci)
    monkeypatch.setattr(webui.subprocess, "run", fake_run)
    args = _args(port=3000, host="0.0.0.0", open=True, install=True)

    assert webui.run_webui(args) == 4

    assert ci_calls == [webui_dir]
    assert dev_calls == [
        {
            "cmd": [
                "npm",
                "run",
                "dev",
                "--",
                "--port",
                "3000",
                "--host",
                "0.0.0.0",
                "--open",
            ],
            "cwd": webui_dir,
        }
    ]
    out = capsys.readouterr().out
    assert "Node modules not found" not in out
    assert "Starting server at: http://0.0.0.0:3000" in out


def test_run_webui_npm_ci_failure(monkeypatch, capsys, tmp_path):
    webui_dir = tmp_path / "webui"
    (webui_dir / "node_modules").mkdir(parents=True)
    monkeypatch.setattr(webui, "project_root", tmp_path)
    monkeypatch.setattr(webui, "check_npm", lambda: True)
    monkeypatch.setattr(webui, "run_npm_ci", lambda directory: 5)
    monkeypatch.setattr(
        webui.subprocess,
        "run",
        lambda *a, **k: pytest.fail("dev server must not start"),
    )

    assert webui.run_webui(_args(install=True)) == 5

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "Error: npm ci failed\n"


def test_run_webui_shuts_down_on_keyboard_interrupt(monkeypatch, capsys, tmp_path):
    webui_dir = tmp_path / "webui"
    (webui_dir / "node_modules").mkdir(parents=True)
    monkeypatch.setattr(webui, "project_root", tmp_path)
    monkeypatch.setattr(webui, "check_npm", lambda: True)
    monkeypatch.setattr(webui, "get_npm_cmd", lambda: ["npm"])

    def interrupt(cmd, cwd):
        raise KeyboardInterrupt

    monkeypatch.setattr(webui.subprocess, "run", interrupt)

    assert webui.run_webui(_args()) == 0

    out = capsys.readouterr().out
    assert "Starting server at: http://localhost:5173" in out
    assert out.endswith("\n\nShutting down WebUI server...\n")
