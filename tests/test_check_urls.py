"""The check_urls script (ofd/scripts/check_urls.py)."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

from ofd.scripts import check_urls
from ofd.scripts.check_urls import CheckUrlsScript


def _response(status_code):
    response = MagicMock()
    response.status_code = status_code
    return response


def _run_args(**overrides):
    values = {
        "workers": 1,
        "per_host": 1,
        "timeout": 5.0,
        "limit": 0,
        "output": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_walk_urls_collects_nested_http_urls_and_skips_reference_keys():
    node = {
        "url": "https://a.example ",
        "$schema": "https://skip-schema.example",
        "$id": "https://skip-id.example",
        "nested": [
            {"buy": "http://b.example"},
            123,
            None,
            "not-a-url",
            ["https://c.example"],
        ],
        "$ref": "https://skip-ref.example",
        "sub": "https://d.example",
    }

    assert list(check_urls._walk_urls(node)) == [
        "https://a.example",
        "http://b.example",
        "https://c.example",
        "https://d.example",
    ]
    assert list(check_urls._walk_urls("https://solo.example")) == ["https://solo.example"]
    assert list(check_urls._walk_urls(" https://leading-space.example")) == []
    assert list(check_urls._walk_urls(123)) == []


def test_collect_urls_maps_sorted_files_and_skips_unreadable_json(tmp_path):
    data = tmp_path / "data"
    stores = tmp_path / "stores"
    (data / "sub").mkdir(parents=True)
    stores.mkdir()
    (data / "a.json").write_text(
        json.dumps(
            {
                "url": "https://x.example",
                "nested": [{"link": "https://y.example"}],
                "$schema": "https://ignored.example",
            }
        )
    )
    (data / "sub" / "b.json").write_text(
        json.dumps({"$schema": "https://schema.example", "url": "https://x.example"})
    )
    (data / "list.json").write_text(json.dumps(["https://list.example"]))
    (stores / "c.json").write_text(json.dumps({"store": "http://s.example"}))
    (data / "bad.json").write_text("{not json")
    (data / "broken.json").mkdir()
    (data / "notes.txt").write_text("https://ignored-file.example")

    urls = check_urls.collect_urls([data, stores], tmp_path)

    assert urls == {
        "https://x.example": ["data/a.json", "data/sub/b.json"],
        "https://y.example": ["data/a.json"],
        "https://list.example": ["data/list.json"],
        "http://s.example": ["stores/c.json"],
    }


def test_check_url_uses_head_and_closes_response():
    session = MagicMock()
    head_response = _response(200)
    session.head.return_value = head_response

    assert check_urls.check_url(session, "https://ok.example", 12.5) is None

    session.head.assert_called_once_with("https://ok.example", timeout=12.5, allow_redirects=True)
    session.get.assert_not_called()
    head_response.close.assert_called_once_with()


def test_check_url_falls_back_to_get_when_head_is_rejected():
    session = MagicMock()
    head_response = _response(405)
    get_response = _response(200)
    session.head.return_value = head_response
    session.get.return_value = get_response

    assert check_urls.check_url(session, "https://ok.example", 5.0) is None

    head_response.close.assert_called_once_with()
    session.get.assert_called_once_with(
        "https://ok.example", timeout=5.0, allow_redirects=True, stream=True
    )
    get_response.close.assert_called_once_with()


def test_check_url_reports_http_error_from_get():
    session = MagicMock()
    head_response = _response(405)
    get_response = _response(410)
    session.head.return_value = head_response
    session.get.return_value = get_response

    assert check_urls.check_url(session, "https://gone.example", 5.0) == "HTTP 410"
    get_response.close.assert_called_once_with()


def test_check_url_retries_with_get_after_head_read_timeout():
    session = MagicMock()
    session.head.side_effect = requests.exceptions.ReadTimeout("slow head")
    get_response = _response(200)
    session.get.return_value = get_response

    assert check_urls.check_url(session, "https://slow-head.example", 5.0) is None
    session.get.assert_called_once()


def test_check_url_retries_with_get_after_head_connection_error():
    session = MagicMock()
    session.head.side_effect = requests.exceptions.ConnectionError("reset")
    get_response = _response(503)
    session.get.return_value = get_response

    assert check_urls.check_url(session, "https://flaky.example", 5.0) == "HTTP 503"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (requests.exceptions.SSLError("bad certificate"), "SSL error"),
        (requests.exceptions.ConnectTimeout("no route"), "connect timeout"),
        (requests.exceptions.TooManyRedirects("loop"), "too many redirects"),
    ],
)
def test_check_url_maps_head_errors_without_falling_back(error, expected):
    session = MagicMock()
    session.head.side_effect = error

    assert check_urls.check_url(session, "https://head-fails.example", 5.0) == expected
    session.get.assert_not_called()


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (requests.exceptions.SSLError("bad certificate"), "SSL error"),
        (requests.exceptions.ConnectTimeout("no route"), "connect timeout"),
        (requests.exceptions.ReadTimeout("slow"), "read timeout"),
        (requests.exceptions.TooManyRedirects("loop"), "too many redirects"),
        (requests.exceptions.ConnectionError("Name or service not known"), "DNS failure"),
        (requests.exceptions.ConnectionError("getaddrinfo failed"), "DNS failure"),
        (requests.exceptions.ConnectionError("nodename nor servname"), "DNS failure"),
        (requests.exceptions.ConnectionError("connection refused"), "connection error"),
        (requests.exceptions.InvalidURL("bad url"), "error: InvalidURL"),
    ],
)
def test_check_url_maps_get_errors(error, expected):
    session = MagicMock()
    session.head.return_value = _response(404)
    session.get.side_effect = error

    assert check_urls.check_url(session, "https://broken.example", 5.0) == expected


def test_configure_parser_defaults_and_options():
    script = CheckUrlsScript(project_root=MagicMock())
    parser = script.get_parser()

    defaults = parser.parse_args([])
    assert defaults.workers == 32
    assert defaults.per_host == 2
    assert defaults.timeout == 15.0
    assert defaults.limit == 0
    assert defaults.output is None

    custom = parser.parse_args(
        [
            "--workers",
            "4",
            "--per-host",
            "1",
            "--timeout",
            "2.5",
            "--limit",
            "10",
            "--output",
            "broken.txt",
            "--json",
            "--progress",
        ]
    )
    assert custom.workers == 4
    assert custom.per_host == 1
    assert custom.timeout == 2.5
    assert custom.limit == 10
    assert custom.output == check_urls.Path("broken.txt")
    assert custom.json is True
    assert custom.progress is True
    assert script.name == "check_urls"


def test_run_without_data_or_stores_reports_failure(tmp_path):
    script = CheckUrlsScript(project_root=tmp_path)

    result = script.run(_run_args())

    assert result.success is False
    assert result.message == "No data/ or stores/ directory found"


def test_run_checks_urls_reports_failures_and_writes_output(tmp_path, monkeypatch, capsys):
    (tmp_path / "data").mkdir()
    (tmp_path / "stores").mkdir()
    (tmp_path / "data" / "a.json").write_text(
        json.dumps(
            {
                "ok": "https://ok.example",
                "fail": "https://fail.example",
                "slow": "https://slow.example",
            }
        )
    )
    (tmp_path / "stores" / "b.json").write_text(json.dumps({"fail": "https://fail.example"}))
    sessions = []

    class FakeSession:
        def __init__(self):
            self.headers = {}
            sessions.append(self)

    monkeypatch.setattr(check_urls.requests, "Session", FakeSession)
    calls = []

    def fake_check_url(session, url, timeout):
        calls.append((session, url, timeout))
        assert session.headers["User-Agent"] == check_urls.USER_AGENT
        if url == "https://fail.example":
            return "HTTP 404"
        if url == "https://slow.example":
            return "read timeout"
        return None

    monkeypatch.setattr(check_urls, "check_url", fake_check_url)
    script = CheckUrlsScript(project_root=tmp_path)
    script.emit_progress = MagicMock()
    output = tmp_path / "broken.txt"

    result = script.run(_run_args(timeout=3.5, output=output))

    assert result.success is True
    assert result.message == "2 of 3 URLs failed to load"
    report = [
        {
            "url": "https://fail.example",
            "error": "HTTP 404",
            "files": ["data/a.json", "stores/b.json"],
        },
        {
            "url": "https://slow.example",
            "error": "read timeout",
            "files": ["data/a.json"],
        },
    ]
    assert result.data == {"checked": 3, "failed": 2, "failures": report}
    assert len(sessions) == 1
    assert [url for _, url, _ in calls] == [
        "https://fail.example",
        "https://ok.example",
        "https://slow.example",
    ]
    assert all(timeout == 3.5 for _, _, timeout in calls)
    script.emit_progress.assert_called_once_with("checking", 100, "3/3")
    assert output.read_text() == (
        "HTTP 404\thttps://fail.example\n"
        "\t\tdata/a.json\n"
        "\t\tstores/b.json\n"
        "read timeout\thttps://slow.example\n"
        "\t\tdata/a.json\n"
    )
    stdout = capsys.readouterr().out
    assert "Checking 3 unique URLs..." in stdout
    assert "Failing URLs:" in stdout
    assert f"Wrote {output}" in stdout
    assert "2 of 3 URLs failed to load" in stdout


def test_run_limit_checks_only_the_first_sorted_url(tmp_path, monkeypatch, capsys):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.json").write_text(
        json.dumps(
            {
                "z": "https://z.example",
                "a": "https://a.example",
                "m": "https://m.example",
            }
        )
    )
    checked = []

    def fake_check_url(session, url, timeout):
        checked.append(url)
        return None

    monkeypatch.setattr(check_urls, "check_url", fake_check_url)
    script = CheckUrlsScript(project_root=tmp_path)
    script.emit_progress = MagicMock()

    result = script.run(_run_args(limit=1))

    assert checked == ["https://a.example"]
    assert result.success is True
    assert result.message == "0 of 1 URLs failed to load"
    assert result.data == {"checked": 1, "failed": 0, "failures": []}
    script.emit_progress.assert_called_once_with("checking", 100, "1/1")
    stdout = capsys.readouterr().out
    assert "Failing URLs:" not in stdout
    assert "0 of 1 URLs failed to load" in stdout


def test_run_with_no_urls_writes_empty_output(tmp_path, monkeypatch, capsys):
    (tmp_path / "stores").mkdir()
    monkeypatch.setattr(
        check_urls, "check_url", MagicMock(side_effect=AssertionError("not called"))
    )
    script = CheckUrlsScript(project_root=tmp_path)
    script.emit_progress = MagicMock()
    output = tmp_path / "empty.txt"

    result = script.run(_run_args(output=output))

    assert result.success is True
    assert result.message == "0 of 0 URLs failed to load"
    assert result.data == {"checked": 0, "failed": 0, "failures": []}
    assert output.read_text() == ""
    script.emit_progress.assert_not_called()
    assert "Checking 0 unique URLs..." in capsys.readouterr().out
