"""The ``ofd review`` command wrapper (ofd/commands/review.py)."""

import argparse
import json
from pathlib import Path

import pytest

from ofd.commands import review as command
from ofd.review import github
from ofd.review.github import GitHubError
from ofd.review.model import DEFAULT_BUDGET_USD, DEFAULT_MODEL


def _parser(monkeypatch, repo=None):
    if repo is None:
        monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    else:
        monkeypatch.setenv("GITHUB_REPOSITORY", repo)
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    command.register_subcommand(subparsers)
    return parser


def _args(**overrides):
    values = {
        "repo": "o/r",
        "pr": 12,
        "ai": "always",
        "model": "test/model",
        "budget": 1.5,
        "head_dir": Path("head"),
        "carry_from": None,
        "output": None,
        "post": False,
        "drop_override": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def _result():
    return {
        "comments": [{"path": "data/x.json", "line": 5, "body": "comment body"}],
        "sustainability": {
            "gate": {"state": "pass", "description": "verified"},
        },
    }


def test_run_parser_defaults(monkeypatch):
    args = _parser(monkeypatch).parse_args(["review", "run", "--pr", "699"])

    assert (args.command, args.action, args.pr) == ("review", "run", 699)
    assert args.repo == github.DEFAULT_REPO
    assert args.ai == "always"
    assert args.model == DEFAULT_MODEL
    assert args.budget == DEFAULT_BUDGET_USD
    assert args.head_dir is None
    assert args.carry_from is None
    assert args.output is None
    assert args.post is False
    assert args.drop_override is False
    assert args.func is command.run_review


def test_run_parser_uses_github_repository_and_all_options(monkeypatch):
    args = _parser(monkeypatch, repo="env/repo").parse_args(
        [
            "review",
            "run",
            "--pr",
            "699",
            "--repo",
            "o/r",
            "--ai",
            "auto",
            "--model",
            "test/model",
            "--budget",
            "2.5",
            "--head-dir",
            "head",
            "--carry-from",
            "abc123",
            "--output",
            "result.json",
            "--post",
            "--drop-override",
        ]
    )

    assert args.repo == "o/r"
    assert (args.ai, args.model, args.budget) == ("auto", "test/model", 2.5)
    assert (args.head_dir, args.output) == (Path("head"), Path("result.json"))
    assert args.carry_from == "abc123"
    assert args.post is True
    assert args.drop_override is True

    args = _parser(monkeypatch, repo="env/repo").parse_args(["review", "run", "--pr", "1"])
    assert args.repo == "env/repo"
    assert args.ai == "always"


def test_run_parser_no_ai_selects_never(monkeypatch):
    args = _parser(monkeypatch).parse_args(
        ["review", "run", "--pr", "1", "--ai", "auto", "--no-ai"]
    )
    assert args.ai == "never"


def test_post_parser_defaults_and_options(monkeypatch):
    args = _parser(monkeypatch).parse_args(["review", "post", "--input", "in.json"])
    assert (args.command, args.action) == ("review", "post")
    assert args.input == Path("in.json")
    assert args.repo == github.DEFAULT_REPO
    assert args.drop_override is False
    assert args.func is command.run_post

    args = _parser(monkeypatch, repo="env/repo").parse_args(
        [
            "review",
            "post",
            "--input",
            "in.json",
            "--repo",
            "o/r",
            "--drop-override",
        ]
    )
    assert args.repo == "o/r"
    assert args.drop_override is True


def test_applied_parser_defaults_and_options(monkeypatch):
    args = _parser(monkeypatch).parse_args(["review", "applied", "--pr", "7", "--head", "abc"])
    assert (args.command, args.action, args.pr) == ("review", "applied", 7)
    assert args.head == "abc"
    assert args.since is None
    assert args.repo == github.DEFAULT_REPO
    assert args.func is command.run_applied

    args = _parser(monkeypatch).parse_args(
        [
            "review",
            "applied",
            "--pr",
            "7",
            "--head",
            "abc",
            "--since",
            "def",
            "--repo",
            "o/r",
        ]
    )
    assert (args.since, args.repo) == ("def", "o/r")


def test_review_requires_an_action(monkeypatch):
    with pytest.raises(SystemExit):
        _parser(monkeypatch).parse_args(["review"])


def test_run_review_prints_result_comments_and_summary(monkeypatch, capsys):
    result = _result()
    calls = {}

    def fake_review(*args, **kwargs):
        calls["args"] = args
        calls["kwargs"] = kwargs
        return result

    monkeypatch.setattr(command, "review", fake_review)
    monkeypatch.setattr(command, "render", lambda value: "RENDERED")
    monkeypatch.setattr(command, "job_summary", lambda value: "JOB SUMMARY")
    args = _args()

    assert command.run_review(args) == 0
    assert calls == {
        "args": (command.project_root, "o/r", 12),
        "kwargs": {
            "ai": "always",
            "model": "test/model",
            "budget_usd": 1.5,
            "head_dir": Path("head"),
            "carry_from": None,
        },
    }
    captured = capsys.readouterr()
    assert captured.out == ("RENDERED\n--- inline: data/x.json:5\ncomment body\n\n")
    assert captured.err == "JOB SUMMARY\nPASS: Sustainability sources: verified\n"


def test_run_review_writes_unicode_json(monkeypatch, capsys, tmp_path):
    result = {
        "value": "mañana",
        "comments": [],
        "sustainability": {"gate": {"state": "pass", "description": "ok"}},
    }
    monkeypatch.setattr(command, "review", lambda *a, **k: result)
    monkeypatch.setattr(command, "render", lambda value: "RENDERED")
    monkeypatch.setattr(command, "job_summary", lambda value: "JOB SUMMARY")
    output = tmp_path / "result.json"

    assert command.run_review(_args(output=output)) == 0

    text = output.read_text(encoding="utf-8")
    assert text == json.dumps(result, indent=2, ensure_ascii=False)
    assert '"mañana"' in text


def test_run_review_post_posts_instead_of_printing(monkeypatch, capsys, tmp_path):
    result = _result()
    posted = []
    output = tmp_path / "result.json"
    monkeypatch.setattr(command, "review", lambda *a, **k: result)
    monkeypatch.setattr(command, "render", lambda value: pytest.fail("must not render"))
    monkeypatch.setattr(
        command,
        "post",
        lambda repo, value, drop: posted.append((repo, value, drop)) or 3,
    )

    args = _args(post=True, drop_override=True, output=output)
    assert command.run_review(args) == 3

    assert posted == [("o/r", result, True)]
    assert json.loads(output.read_text(encoding="utf-8")) == result
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "")


def test_run_review_reports_github_errors(monkeypatch, capsys, tmp_path):
    def fail(*args, **kwargs):
        raise GitHubError("boom")

    monkeypatch.setattr(command, "review", fail)
    monkeypatch.setattr(command, "render", lambda value: pytest.fail("must not render"))
    output = tmp_path / "result.json"

    assert command.run_review(_args(output=output)) == 1

    assert capsys.readouterr().err == "Error: boom\n"
    assert not output.exists()


def test_run_post_loads_result_and_posts(monkeypatch, tmp_path):
    result = _result()
    source = tmp_path / "result.json"
    source.write_text(json.dumps(result), encoding="utf-8")
    calls = []
    monkeypatch.setattr(
        command, "post", lambda repo, value, drop: calls.append((repo, value, drop)) or 0
    )

    args = argparse.Namespace(input=source, repo="o/r", drop_override=True)
    assert command.run_post(args) == 0
    assert calls == [("o/r", result, True)]


def test_run_post_reports_github_errors(monkeypatch, capsys, tmp_path):
    source = tmp_path / "result.json"
    source.write_text("{}", encoding="utf-8")

    def fail(*args, **kwargs):
        raise GitHubError("posting failed")

    monkeypatch.setattr(command, "post", fail)
    args = argparse.Namespace(input=source, repo="o/r", drop_override=False)

    assert command.run_post(args) == 1
    assert capsys.readouterr().err == (
        "::error title=AI review::Posting the review failed: posting failed\n"
    )


@pytest.mark.parametrize(
    ("sha", "reason", "stdout", "stderr"),
    [
        (
            "abcdef",
            "only bot suggestions",
            "carry=abcdef\n",
            "#12: carry the review forward: only bot suggestions\n",
        ),
        ("", "changed files", "carry=\n", "#12: full review: changed files\n"),
    ],
)
def test_run_applied_prints_carry_for_github_output(
    monkeypatch, capsys, sha, reason, stdout, stderr
):
    calls = []

    def fake_check(repo, pr, head, since):
        calls.append((repo, pr, head, since))
        return sha, reason

    monkeypatch.setattr(command.applied, "check", fake_check)
    args = argparse.Namespace(repo="o/r", pr=12, head="headsha", since="since")

    assert command.run_applied(args) == 0

    assert calls == [("o/r", 12, "headsha", "since")]
    captured = capsys.readouterr()
    assert captured.out == stdout
    assert captured.err == stderr
