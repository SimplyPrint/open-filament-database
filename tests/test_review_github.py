"""The small ``gh`` CLI wrapper used by the PR review and auto-merge code."""

import json
from types import SimpleNamespace

import pytest

from ofd.review import github


def _proc(stdout="", stderr="", returncode=0):
    return SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def test_api_builds_a_get_without_payload(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _proc('{"ok": true}')

    monkeypatch.setattr(github.subprocess, "run", fake_run)

    assert github.api("repos/o/r/pulls/7") == {"ok": True}
    cmd, kwargs = calls[0]
    assert cmd == ["gh", "api", "-X", "GET", "repos/o/r/pulls/7"]
    assert kwargs == {
        "input": None,
        "capture_output": True,
        "text": True,
        "env": None,
    }


def test_api_posts_json_with_a_one_call_token(monkeypatch):
    monkeypatch.setenv("KEEP_ME", "yes")
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return _proc("")

    monkeypatch.setattr(github.subprocess, "run", fake_run)

    assert github.api("repos/o/r/issues", "POST", {"title": "x"}, token="tok") is None
    cmd, kwargs = calls[0]
    assert cmd == ["gh", "api", "-X", "POST", "repos/o/r/issues", "--input", "-"]
    assert kwargs["input"] == json.dumps({"title": "x"})
    assert kwargs["env"]["GH_TOKEN"] == "tok"
    assert kwargs["env"]["KEEP_ME"] == "yes"


@pytest.mark.parametrize(
    ("stderr", "stdout", "message"),
    [
        ("boom\n", "", "POST p: boom"),
        ("", "bad output\n", "POST p: bad output"),
    ],
)
def test_api_raises_github_error_with_the_command_output(monkeypatch, stderr, stdout, message):
    monkeypatch.setattr(github.subprocess, "run", lambda *a, **k: _proc(stdout, stderr, 1))

    with pytest.raises(github.GitHubError) as exc:
        github.api("p", "POST", {"a": 1})
    assert str(exc.value) == message


def test_api_list_parses_each_paginated_json_line(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return _proc('{"id": 1}\n\n{"id": 2}\n')

    monkeypatch.setattr(github.subprocess, "run", fake_run)

    assert github.api_list("repos/o/r/issues/1/comments") == [{"id": 1}, {"id": 2}]
    assert seen["cmd"] == ["gh", "api", "--paginate", "repos/o/r/issues/1/comments", "--jq", ".[]"]
    assert seen["kwargs"] == {"capture_output": True, "text": True}


def test_api_list_raises_on_a_failed_call(monkeypatch):
    monkeypatch.setattr(
        github.subprocess, "run", lambda *a, **k: _proc(stderr="nope\n", returncode=1)
    )

    with pytest.raises(github.GitHubError, match=r"GET p: nope"):
        github.api_list("p")


def test_pull_request_fetches_the_pr(monkeypatch):
    calls = []
    monkeypatch.setattr(github, "api", lambda *a, **k: calls.append((a, k)) or {"number": 7})

    assert github.pull_request("o/r", 7) == {"number": 7}
    assert calls == [(("repos/o/r/pulls/7",), {})]


def test_find_marker_comment_skips_missing_bodies_and_returns_the_first_match(monkeypatch):
    comments = [
        {"id": 1},
        {"id": 2, "body": "other"},
        {"id": 3, "body": "before MARK after"},
        {"id": 4, "body": "MARK again"},
    ]
    paths = []

    def fake_list(path):
        paths.append(path)
        return comments

    monkeypatch.setattr(github, "api_list", fake_list)

    assert github.find_marker_comment("o/r", 7, "MARK") == comments[2]
    monkeypatch.setattr(github, "api_list", lambda path: comments[:2])
    assert github.find_marker_comment("o/r", 7, "MARK") is None
    assert paths == ["repos/o/r/issues/7/comments?per_page=100"]


def test_upsert_comment_patches_an_existing_comment(monkeypatch):
    calls = []
    monkeypatch.setattr(github, "api", lambda *a, **k: calls.append((a, k)))

    github.upsert_comment("o/r", 7, {"id": 99}, "new body")

    assert calls == [
        (("repos/o/r/issues/comments/99", "PATCH", {"body": "new body"}), {}),
    ]


def test_upsert_comment_posts_a_new_comment(monkeypatch):
    calls = []
    monkeypatch.setattr(github, "api", lambda *a, **k: calls.append((a, k)))

    github.upsert_comment("o/r", 7, None, "new body")

    assert calls == [
        (("repos/o/r/issues/7/comments", "POST", {"body": "new body"}), {}),
    ]


def test_create_review_posts_the_comment_event(monkeypatch):
    calls = []
    monkeypatch.setattr(github, "api", lambda *a, **k: calls.append((a, k)))

    github.create_review("o/r", 7, "abc123", "summary", [{"path": "x"}])

    assert calls == [
        (
            (
                "repos/o/r/pulls/7/reviews",
                "POST",
                {
                    "commit_id": "abc123",
                    "event": "COMMENT",
                    "body": "summary",
                    "comments": [{"path": "x"}],
                },
            ),
            {},
        ),
    ]


def test_set_status_truncates_the_description_and_includes_a_url(monkeypatch):
    calls = []
    monkeypatch.setattr(github, "api", lambda *a, **k: calls.append((a, k)))

    github.set_status("o/r", "abc", "ofd/review", "success", "x" * 200, "https://run")

    assert calls == [
        (
            (
                "repos/o/r/statuses/abc",
                "POST",
                {
                    "state": "success",
                    "context": "ofd/review",
                    "description": "x" * 140,
                    "target_url": "https://run",
                },
            ),
            {},
        ),
    ]


def test_set_status_omits_an_empty_url(monkeypatch):
    calls = []
    monkeypatch.setattr(github, "api", lambda *a, **k: calls.append((a, k)))

    github.set_status("o/r", "abc", "ofd/review", "failure", "broken")

    payload = calls[0][0][2]
    assert "target_url" not in payload
    assert payload["description"] == "broken"


def test_remove_label_deletes_the_label(monkeypatch):
    calls = []
    monkeypatch.setattr(github, "api", lambda *a, **k: calls.append((a, k)))

    github.remove_label("o/r", 7, "auto-merge")

    assert calls == [(("repos/o/r/issues/7/labels/auto-merge", "DELETE"), {})]


def test_remove_label_ignores_a_missing_label(monkeypatch):
    def fail(*args, **kwargs):
        raise github.GitHubError("404")

    monkeypatch.setattr(github, "api", fail)

    github.remove_label("o/r", 7, "gone")


def test_last_labeler_returns_who_added_the_label_last(monkeypatch):
    events = [
        {"event": "labeled", "label": {"name": "auto-merge"}, "actor": {"login": "first"}},
        {"event": "labeled", "label": {"name": "other"}, "actor": {"login": "ignored"}},
        {"event": "labeled", "label": {"name": "auto-merge"}, "actor": {"login": "second"}},
        {"event": "unlabeled", "label": {"name": "auto-merge"}, "actor": {"login": "third"}},
    ]
    paths = []

    def fake_list(path):
        paths.append(path)
        return events

    monkeypatch.setattr(github, "api_list", fake_list)

    assert github.last_labeler("o/r", 7, "auto-merge") == "second"
    assert paths == ["repos/o/r/issues/7/events?per_page=100"]


def test_last_labeler_handles_no_matching_or_missing_actor(monkeypatch):
    monkeypatch.setattr(github, "api_list", lambda path: [])
    assert github.last_labeler("o/r", 7, "auto-merge") is None

    events = [{"event": "labeled", "label": {"name": "auto-merge"}}]
    monkeypatch.setattr(github, "api_list", lambda path: events)
    assert github.last_labeler("o/r", 7, "auto-merge") is None


@pytest.mark.parametrize("permission", ["admin", "maintain", "write"])
def test_can_write_accepts_collaborators_with_write_access(monkeypatch, permission):
    paths = []

    def fake_api(path):
        paths.append(path)
        return {"permission": permission}

    monkeypatch.setattr(github, "api", fake_api)

    assert github.can_write("o/r", "user") is True
    assert paths == ["repos/o/r/collaborators/user/permission"]


@pytest.mark.parametrize("permission", ["triage", "read", "none", None])
def test_can_write_rejects_other_permissions(monkeypatch, permission):
    monkeypatch.setattr(github, "api", lambda path: {"permission": permission})

    assert github.can_write("o/r", "user") is False


def test_can_write_rejects_a_null_permission_response(monkeypatch):
    seen = []

    def fake_api(path):
        seen.append(path)
        return None

    monkeypatch.setattr(github, "api", fake_api)

    assert github.can_write("o/r", "user") is False
    assert seen == ["repos/o/r/collaborators/user/permission"]


def test_can_write_is_false_when_the_check_fails(monkeypatch):
    def fail(*args, **kwargs):
        raise github.GitHubError("nope")

    monkeypatch.setattr(github, "api", fail)

    assert github.can_write("o/r", "user") is False
