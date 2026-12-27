"""The ``ofd serve`` command (ofd/commands/serve.py)."""

import argparse
import errno
import io

from ofd.commands import serve


def _parser():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    serve.register_subcommand(subparsers)
    return parser


def _args(tmp_path, **overrides):
    values = {
        "directory": str(tmp_path / "dist"),
        "port": 8000,
        "host": "",
    }
    values.update(overrides)
    return argparse.Namespace(**values)


class FakeTCPServer:
    def __init__(self, address, handler, failures):
        self.address = address
        self.handler = handler
        self.instances = []
        if failures:
            raise failures.pop(0)
        self.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def serve_forever(self):
        raise KeyboardInterrupt


def _patch_server(monkeypatch, failures=()):
    queued = list(failures)
    created = []

    def factory(address, handler):
        server = FakeTCPServer(address, handler, queued)
        created.append(server)
        return server

    monkeypatch.setattr(serve.socketserver, "TCPServer", factory)
    return created


def test_parser_defaults():
    args = _parser().parse_args(["serve"])

    assert args.command == "serve"
    assert args.directory == "dist"
    assert args.port == 8000
    assert args.host == ""
    assert args.func is serve.run_serve


def test_parser_options():
    args = _parser().parse_args(["serve", "-d", "dist/api", "-p", "3000", "--host", "127.0.0.1"])

    assert args.directory == "dist/api"
    assert args.port == 3000
    assert args.host == "127.0.0.1"


def test_cors_headers_are_added_to_responses():
    handler = object.__new__(serve.CORSRequestHandler)
    handler.request_version = "HTTP/1.1"
    handler._headers_buffer = []
    handler.wfile = io.BytesIO()

    handler.end_headers()

    headers = handler.wfile.getvalue().decode("latin-1")
    assert "Access-Control-Allow-Origin: *\r\n" in headers
    assert "Access-Control-Allow-Methods: GET, OPTIONS\r\n" in headers
    assert "Access-Control-Allow-Headers: Content-Type\r\n" in headers
    assert "Cache-Control: no-store, no-cache, must-revalidate\r\n" in headers


def test_options_preflight_returns_200_and_ends_headers():
    handler = object.__new__(serve.CORSRequestHandler)
    handler.send_response = lambda status: setattr(handler, "status", status)
    handler.end_headers = lambda: setattr(handler, "ended", True)

    handler.do_OPTIONS()

    assert handler.status == 200
    assert handler.ended is True


def test_log_message_prints_human_readable_line(capsys):
    handler = object.__new__(serve.CORSRequestHandler)
    handler.log_date_time_string = lambda: "12:00:00"

    handler.log_message("GET %s %s", "/api/v1/index.json", "200")

    assert capsys.readouterr().out == "[12:00:00] GET /api/v1/index.json 200\n"


def test_missing_directory_returns_error(tmp_path, capsys):
    missing = tmp_path / "dist"
    args = _args(tmp_path)

    assert serve.run_serve(args) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == (
        f"Error: Directory '{missing}' does not exist\n"
        "\nRun 'ofd build' first to generate the API files\n"
    )


def test_serves_directory_until_interrupted(tmp_path, monkeypatch, capsys):
    dist = tmp_path / "dist"
    dist.mkdir()
    created = _patch_server(monkeypatch)
    seen_handlers = []

    class FakeHandler:
        def __init__(self, *args, directory=None, **kwargs):
            seen_handlers.append(directory)

    monkeypatch.setattr(serve, "CORSRequestHandler", FakeHandler)
    args = _args(tmp_path)

    assert serve.run_serve(args) == 0

    (server,) = created
    assert server.address == ("", 8000)
    server.handler()
    assert seen_handlers == [str(dist.resolve())]
    out = capsys.readouterr().out
    assert "  Serving directory: " + str(dist.resolve()) in out
    assert "Server address:    http://localhost:8000" in out
    assert "CORS:              Enabled (all origins)" in out
    assert "Shutting down server..." in out


def test_relative_directory_resolves_from_project_root(tmp_path, monkeypatch, capsys):
    fake_root = tmp_path / "repo"
    (fake_root / "dist").mkdir(parents=True)
    monkeypatch.setattr(serve, "__file__", str(fake_root / "ofd" / "commands" / "serve.py"))
    created = _patch_server(monkeypatch)
    directories = []

    class FakeHandler:
        def __init__(self, *args, directory=None, **kwargs):
            directories.append(directory)

    monkeypatch.setattr(serve, "CORSRequestHandler", FakeHandler)
    args = _args(tmp_path, directory="dist")

    assert serve.run_serve(args) == 0

    (server,) = created
    server.handler()
    resolved = str((fake_root / "dist").resolve())
    assert directories == [resolved]
    assert f"  Serving directory: {resolved}" in capsys.readouterr().out


def test_busy_port_retries_next_port(tmp_path, monkeypatch, capsys):
    (tmp_path / "dist").mkdir()
    created = _patch_server(monkeypatch, failures=[OSError(errno.EADDRINUSE, "address in use")])
    args = _args(tmp_path)

    assert serve.run_serve(args) == 0

    (server,) = created
    assert server.address == ("", 8001)
    out = capsys.readouterr().out
    assert "(Port 8000 was in use, using 8001 instead)" in out
    assert "Server address:    http://localhost:8001" in out


def test_gives_up_after_ten_busy_ports(tmp_path, monkeypatch, capsys):
    (tmp_path / "dist").mkdir()
    failures = [OSError(errno.EADDRINUSE, "address in use") for _ in range(10)]
    created = _patch_server(monkeypatch, failures=failures)
    args = _args(tmp_path, host="127.0.0.1")

    assert serve.run_serve(args) == 1

    assert created == []
    assert capsys.readouterr().err == (
        "Error: Could not find an available port (tried 8000-8009)\n"
    )


def test_other_socket_error_reports_failure(tmp_path, monkeypatch, capsys):
    (tmp_path / "dist").mkdir()
    created = _patch_server(monkeypatch, failures=[OSError(errno.EACCES, "permission denied")])
    args = _args(tmp_path)

    assert serve.run_serve(args) == 1

    assert created == []
    assert capsys.readouterr().err == ("Error starting server: [Errno 13] permission denied\n")
