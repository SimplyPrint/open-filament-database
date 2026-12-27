"""Tests for the ``ofd automerge`` command."""

import argparse
import json
from types import SimpleNamespace

import pytest

from ofd.commands import automerge
from ofd.commands.automerge import register_subcommand, run_evaluate, run_sweep
from ofd.review.github import DEFAULT_REPO


def parse(*argv):
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    register_subcommand(subparsers)
    return parser.parse_args(["automerge", *argv])


def test_parser_defaults_and_env_repo(monkeypatch):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    args = parse("evaluate", "--pr", "12")
    assert args.func is run_evaluate
    assert (args.pr, args.repo, args.review, args.post, args.json) == (
        12,
        DEFAULT_REPO,
        None,
        False,
        False,
    )

    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/from-env")
    args = parse("sweep")
    assert args.func is run_sweep
    assert (args.repo, args.dry_run, args.ignore_window) == (
        "owner/from-env",
        False,
        False,
    )


def test_parser_explicit_options():
    args = parse(
        "evaluate",
        "--pr",
        "7",
        "--repo",
        "owner/repo",
        "--review",
        "review.json",
        "--post",
        "--json",
    )
    assert args.repo == "owner/repo"
    assert str(args.review) == "review.json"
    assert (args.post, args.json) == (True, True)

    args = parse("sweep", "--repo", "owner/repo", "--dry-run", "--ignore-window")
    assert args.repo == "owner/repo"
    assert (args.dry_run, args.ignore_window) == (True, True)


def test_run_evaluate_json_output_and_arguments(tmp_path, monkeypatch, capsys):
    calls = {}

    def fake_evaluate(repo, root, pr, review, post=False):
        calls.update(repo=repo, root=root, pr=pr, review=review, post=post)
        return SimpleNamespace(
            eligible=True,
            head_sha="abcdef1234567890",
            items=[SimpleNamespace(id="build", ok=True)],
            failures=[],
        )

    monkeypatch.setattr("ofd.automerge.merge.evaluate_pr", fake_evaluate)
    review_path = tmp_path / "review.json"
    review_path.write_text('{"verdict": "pass"}', encoding="utf-8")

    rc = run_evaluate(
        argparse.Namespace(
            repo="owner/repo",
            pr=12,
            review=review_path,
            post=True,
            json=True,
        )
    )
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out == {
        "eligible": True,
        "head_sha": "abcdef1234567890",
        "items": [{"id": "build", "ok": True}],
    }
    assert calls == {
        "repo": "owner/repo",
        "root": automerge.project_root,
        "pr": 12,
        "review": {"verdict": "pass"},
        "post": True,
    }


@pytest.mark.parametrize(
    ("eligible", "failures", "expected"),
    [
        (True, [], "#12 at abcdef1: eligible"),
        (False, ["one", "two"], "#12 at abcdef1: not eligible (2 reasons)"),
    ],
)
def test_run_evaluate_text_output_for_both_verdicts(
    monkeypatch, capsys, eligible, failures, expected
):
    result = SimpleNamespace(
        eligible=eligible,
        head_sha="abcdef1234567890",
        items=[],
        failures=failures,
    )
    monkeypatch.setattr("ofd.automerge.merge.evaluate_pr", lambda *a, **k: result)
    args = argparse.Namespace(repo="owner/repo", pr=12, review=None, post=False, json=False)

    assert run_evaluate(args) == 0
    assert capsys.readouterr().out.strip() == expected


def test_run_sweep_prints_changes_and_fails_on_errors(monkeypatch, capsys):
    calls = {}

    def fake_sweep(repo, root, dry_run=False, ignore_window=False):
        calls.update(repo=repo, root=root, dry_run=dry_run, ignore_window=ignore_window)
        return {5: "merged", 3: "not eligible", 7: "error: boom", 2: "posted"}

    monkeypatch.setattr("ofd.automerge.merge.sweep", fake_sweep)
    args = argparse.Namespace(repo="owner/repo", dry_run=True, ignore_window=True)
    assert run_sweep(args) == 1
    assert capsys.readouterr().out.splitlines() == [
        "#2: posted",
        "#5: merged",
        "#7: error: boom",
    ]
    assert calls == {
        "repo": "owner/repo",
        "root": automerge.project_root,
        "dry_run": True,
        "ignore_window": True,
    }


def test_run_sweep_returns_zero_without_errors(monkeypatch, capsys):
    monkeypatch.setattr(
        "ofd.automerge.merge.sweep",
        lambda *a, **k: {1: "not eligible", 4: "merged"},
    )
    args = argparse.Namespace(repo="owner/repo", dry_run=False, ignore_window=False)
    assert run_sweep(args) == 0
    assert capsys.readouterr().out.splitlines() == ["#4: merged"]
