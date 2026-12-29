"""The ``ofd claims`` command (ofd/commands/claims.py)."""

import argparse
import json
import os
from types import SimpleNamespace

import pytest

from ofd.commands import claims

HEAD = "a" * 40
REPO = "o/r"
MARKER = claims.COMMENT_MARKER
_UNSET = object()


def _review(login, state, commit=HEAD):
    return {"user": {"login": login}, "state": state, "commit_id": commit}


def _claims_file(tmp_path, claims_data=None):
    data = claims_data or {
        "claims": {
            "acme": {"representatives": ["AcmeRep", "AcmeRep2"]},
            "other": {"representatives": ["OtherRep"]},
        }
    }
    path = tmp_path / "claims.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _parser():
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    claims.register_subcommand(subparsers)
    return parser


def _gh_args(*, post=True):
    return SimpleNamespace(pr=5, repo=REPO, post=post, claims_file=None)


class FakeGh:
    """Stands in for ``claims._gh`` and records every call."""

    def __init__(
        self,
        *,
        pr=None,
        files=None,
        reviews=None,
        comments=None,
        reviewer_result=_UNSET,
        patch_result=_UNSET,
    ):
        self.pr = pr or {
            "head": {"sha": HEAD},
            "user": {"login": "author"},
            "labels": [],
            "changed_files": 1,
        }
        self.files = files if files is not None else [{"filename": "data/acme/x"}]
        self.reviews = reviews if reviews is not None else []
        self.comments = list(comments or [])
        self.reviewer_result = {} if reviewer_result is _UNSET else reviewer_result
        self.patch_result = {} if patch_result is _UNSET else patch_result
        self.calls = []

    def __call__(self, *args, input=None, paginate=False, check=True, token=None):
        call = {
            "args": args,
            "input": input,
            "paginate": paginate,
            "check": check,
            "token": token,
        }
        self.calls.append(call)
        endpoint = args[0]
        if endpoint.startswith(f"repos/{REPO}/pulls/") and endpoint.rsplit("/", 1)[-1].isdigit():
            return self.pr
        if "/pulls/" in endpoint and endpoint.endswith("/files?per_page=100"):
            return self.files
        if "/pulls/" in endpoint and endpoint.endswith("/reviews?per_page=100"):
            return self.reviews
        if endpoint.endswith("/requested_reviewers"):
            return self.reviewer_result
        if "/statuses/" in endpoint:
            return {}
        if endpoint.endswith("/comments?per_page=100"):
            return self.comments
        if endpoint.startswith(f"repos/{REPO}/issues/comments/"):
            return self.patch_result
        if endpoint.endswith("/comments") and args[1:3] == ("-X", "POST"):
            self.comments.append({"id": 99, "body": input["body"], "user": {"type": "Bot"}})
            return {}
        raise AssertionError(f"unexpected gh call: {args}")

    def named(self, suffix):
        return [c for c in self.calls if any(suffix in a for a in c["args"])]


def test_parser_validate_defaults():
    args = _parser().parse_args(["claims", "validate"])

    assert args.command == "claims"
    assert args.claims_action == "validate"
    assert args.func is claims.run_validate
    assert args.claims_file == str(claims.project_root / claims.CLAIMS_FILE)
    assert args.data_dir == str(claims.project_root / "data")


def test_parser_check_options():
    args = _parser().parse_args(["claims", "check", "--pr", "791", "--repo", "o/r", "--post"])

    assert args.claims_action == "check"
    assert args.func is claims.run_check
    assert args.pr == 791
    assert args.repo == "o/r"
    assert args.post is True


def test_parser_without_action_prints_help(capsys):
    args = _parser().parse_args(["claims"])

    assert args.func(args) == 1
    assert "ofd claims validate" in capsys.readouterr().out


def test_run_validate_reports_ok(tmp_path, capsys):
    (tmp_path / "data" / "acme").mkdir(parents=True)
    (tmp_path / "data" / "acme" / "brand.json").write_text("{}")
    path = _claims_file(tmp_path, {"claims": {"acme": {"representatives": ["AcmeRep"]}}})

    rc = claims.run_validate(
        SimpleNamespace(claims_file=str(path), data_dir=str(tmp_path / "data"))
    )

    assert rc == 0
    assert "1 claimed brand(s), registry OK" in capsys.readouterr().out


def test_run_validate_reports_errors(tmp_path, capsys):
    path = tmp_path / "claims.json"
    path.write_text(json.dumps([]), encoding="utf-8")

    rc = claims.run_validate(
        SimpleNamespace(claims_file=str(path), data_dir=str(tmp_path / "data"))
    )

    assert rc == 1
    out = capsys.readouterr().out
    assert out.startswith("ERROR: ") and "top-level 'claims' must be an object" in out


class FakeRun:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_gh_returns_parsed_json(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return FakeRun(stdout='{"id": 7}')

    monkeypatch.setattr(claims.subprocess, "run", fake_run)

    assert claims._gh("repos/o/r/pulls/5") == {"id": 7}
    assert seen["cmd"] == ["gh", "api", "repos/o/r/pulls/5"]
    assert seen["kwargs"]["input"] is None
    assert seen["kwargs"]["env"] is None
    assert seen["kwargs"]["capture_output"] is True
    assert seen["kwargs"]["text"] is True


def test_gh_empty_output_returns_none(monkeypatch):
    monkeypatch.setattr(claims.subprocess, "run", lambda *a, **k: FakeRun(stdout=" \n"))

    assert claims._gh("repos/o/r/pulls/5") is None


def test_gh_paginates_and_flattens_pages(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        return FakeRun(stdout=json.dumps([[{"a": 1}, {"a": 2}], [{"b": 3}]]))

    monkeypatch.setattr(claims.subprocess, "run", fake_run)

    assert claims._gh("repos/o/r/pulls/5/files", paginate=True) == [
        {"a": 1},
        {"a": 2},
        {"b": 3},
    ]
    assert seen["cmd"] == [
        "gh",
        "api",
        "--paginate",
        "--slurp",
        "repos/o/r/pulls/5/files",
    ]


def test_gh_sends_json_input_and_token(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return FakeRun(stdout="{}")

    monkeypatch.setattr(claims.subprocess, "run", fake_run)

    claims._gh("repos/o/r/statuses/x", "-X", "POST", input={"state": "success"}, token="tok")

    assert seen["cmd"] == [
        "gh",
        "api",
        "repos/o/r/statuses/x",
        "-X",
        "POST",
        "--input",
        "-",
    ]
    assert json.loads(seen["kwargs"]["input"]) == {"state": "success"}
    assert seen["kwargs"]["env"]["GH_TOKEN"] == "tok"
    assert seen["kwargs"]["env"]["PATH"] == os.environ["PATH"]


def test_gh_failure_raises_when_checked(monkeypatch):
    monkeypatch.setattr(
        claims.subprocess,
        "run",
        lambda *a, **k: FakeRun(returncode=1, stderr="not found\n"),
    )

    with pytest.raises(RuntimeError, match="gh api repos/o/r/pulls/5 failed: not found"):
        claims._gh("repos/o/r/pulls/5")


def test_gh_failure_warns_when_not_checked(monkeypatch, capsys):
    monkeypatch.setattr(
        claims.subprocess,
        "run",
        lambda *a, **k: FakeRun(returncode=1, stderr="permission denied"),
    )

    assert claims._gh("repos/o/r/x", check=False) is None
    assert "::warning::gh api repos/o/r/x failed: permission denied" in (capsys.readouterr().out)


def test_default_repo_prefers_the_env(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "env-owner/env-repo")
    monkeypatch.setattr(claims.subprocess, "run", lambda *a, **k: pytest.fail("should not call gh"))

    assert claims._default_repo() == "env-owner/env-repo"


def test_default_repo_falls_back_to_gh(monkeypatch):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return FakeRun(stdout="cli-owner/cli-repo\n")

    monkeypatch.setattr(claims.subprocess, "run", fake_run)

    assert claims._default_repo() == "cli-owner/cli-repo"
    assert seen["cmd"] == [
        "gh",
        "repo",
        "view",
        "--json",
        "nameWithOwner",
        "-q",
        ".nameWithOwner",
    ]
    assert seen["kwargs"]["check"] is True
    assert seen["kwargs"]["capture_output"] is True


def test_render_comment_table_states_and_footer():
    changes = {
        "acme": {
            "representatives": ["AcmeRep", "AcmeRep2"],
            "signed_off_by": "AcmeRep",
            "changes_requested_by": ["AcmeRep2"],
        }
    }
    body = claims._render_comment(changes, HEAD, "blocked", ["MissingRep"])

    assert "| `acme` | @AcmeRep, @AcmeRep2 | changes requested by @AcmeRep2 |" in body
    assert "could not request a review from MissingRep" in body

    signed = {
        "acme": {
            "representatives": ["AcmeRep"],
            "signed_off_by": "AcmeRep",
            "changes_requested_by": [],
        }
    }
    assert "| `acme` | @AcmeRep | signed off by @AcmeRep |" in claims._render_comment(
        signed, HEAD, "signed_off", []
    )

    awaiting = {
        "acme": {
            "representatives": ["AcmeRep"],
            "signed_off_by": None,
            "changes_requested_by": [],
        }
    }
    assert "awaiting approval" in claims._render_comment(awaiting, HEAD, "blocked", [])


def test_run_check_registry_error_returns_one(tmp_path, capsys):
    args = SimpleNamespace(pr=5, repo=REPO, post=False, claims_file=str(tmp_path / "missing.json"))

    assert claims.run_check(args) == 1
    assert "ERROR: cannot load the claims registry" in capsys.readouterr().out


def test_run_check_signed_off_is_success(tmp_path, monkeypatch, capsys):
    path = _claims_file(tmp_path)
    fake = FakeGh(reviews=[_review("AcmeRep", "APPROVED")])
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=False)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    out = capsys.readouterr().out
    assert '"brands": {' in out
    assert "Brand sign-off: success - Signed off by AcmeRep (acme)" in out
    assert not fake.named("/statuses/")


def test_run_check_pending_returns_one(tmp_path, monkeypatch, capsys):
    path = _claims_file(tmp_path)
    monkeypatch.setattr(claims, "_gh", FakeGh())
    args = _gh_args(post=False)
    args.claims_file = str(path)

    assert claims.run_check(args) == 1
    assert (
        "Brand sign-off: pending - Awaiting brand representative: acme" in capsys.readouterr().out
    )


def test_run_check_unclaimed_paths_are_success(tmp_path, monkeypatch, capsys):
    path = _claims_file(tmp_path)
    fake = FakeGh(files=[{"filename": "data/nobody/x"}])
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=False)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    assert "Brand sign-off: success - No claimed brands touched" in capsys.readouterr().out


def test_run_check_counts_previous_filenames(tmp_path, monkeypatch, capsys):
    path = _claims_file(tmp_path)
    fake = FakeGh(files=[{"filename": "moved.json", "previous_filename": "data/acme/x"}])
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=False)
    args.claims_file = str(path)

    assert claims.run_check(args) == 1
    assert '"acme"' in capsys.readouterr().out


def test_run_check_truncated_pr_fails(tmp_path, monkeypatch, capsys):
    path = _claims_file(tmp_path)
    fake = FakeGh(
        pr={
            "head": {"sha": HEAD},
            "user": {"login": "author"},
            "labels": [],
            "changed_files": 4000,
        },
        files=[{"filename": "data/nobody/x"}],
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=False)
    args.claims_file = str(path)

    assert claims.run_check(args) == 1
    assert (
        "Brand sign-off: failure - PR too large to list every file; a maintainer must review and waive"
        in capsys.readouterr().out
    )


def test_run_check_waived_pr_succeeds(tmp_path, monkeypatch, capsys):
    path = _claims_file(tmp_path)
    fake = FakeGh(
        pr={
            "head": {"sha": HEAD},
            "user": {"login": "author"},
            "labels": [{"name": claims.WAIVER_LABEL}],
            "changed_files": 1,
        }
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=False)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    assert (
        "Brand sign-off: success - Waived by maintainer (brand-signoff-waived)"
        in capsys.readouterr().out
    )


def test_run_check_defaults_repo_when_not_given(tmp_path, monkeypatch):
    path = _claims_file(tmp_path)
    fake = FakeGh(files=[{"filename": "data/nobody/x"}])
    monkeypatch.setattr(claims, "_gh", fake)
    monkeypatch.setattr(claims, "_default_repo", lambda: REPO)
    args = SimpleNamespace(pr=5, repo=None, post=False, claims_file=str(path))

    assert claims.run_check(args) == 0
    assert fake.calls[0]["args"][0] == f"repos/{REPO}/pulls/5"


def test_run_check_post_requests_reviews_and_comments(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("OFD_BOT_TOKEN", raising=False)
    path = _claims_file(tmp_path)
    fake = FakeGh(
        pr={
            "head": {"sha": HEAD},
            "user": {"login": "AcmeRep2"},
            "labels": [],
            "changed_files": 1,
        },
        reviews=[_review("AcmeRep", "CHANGES_REQUESTED")],
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0

    status_call = fake.named("/statuses/")[0]
    assert status_call["input"] == {
        "state": "pending",
        "context": "Brand sign-off",
        "description": "Awaiting brand representative: acme",
    }
    review_calls = fake.named("/requested_reviewers")
    assert len(review_calls) == 1
    assert review_calls[0]["input"] == {"reviewers": ["AcmeRep"]}
    assert review_calls[0]["check"] is False
    assert review_calls[0]["token"] is None

    comment_calls = [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ]
    assert len(comment_calls) == 1
    body = comment_calls[0]["input"]["body"]
    assert body.startswith(MARKER)
    assert "Merging is blocked until a brand representative signs off" in body
    assert "changes requested by @AcmeRep" in body
    assert comment_calls[0]["token"] is None


def test_run_check_post_uses_bot_token_run_url_and_reports_failed_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "12345")
    monkeypatch.setenv("OFD_BOT_TOKEN", "bot-token")
    path = _claims_file(tmp_path, {"claims": {"acme": {"representatives": ["MissingRep"]}}})
    fake = FakeGh(reviewer_result=None)
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0

    status_call = fake.named("/statuses/")[0]
    assert status_call["input"]["state"] == "pending"
    assert status_call["input"]["target_url"] == f"https://github.com/{REPO}/actions/runs/12345"
    review_call = fake.named("/requested_reviewers")[0]
    assert review_call["input"] == {"reviewers": ["MissingRep"]}
    assert review_call["token"] == "bot-token"

    posted = [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ][0]
    assert posted["token"] == "bot-token"
    assert "could not request a review from MissingRep" in posted["input"]["body"]


def test_run_check_post_skips_unchanged_comment(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("OFD_BOT_TOKEN", raising=False)
    path = _claims_file(tmp_path)
    fake = FakeGh(reviews=[_review("AcmeRep", "APPROVED")])
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    posts = [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ]
    assert len(posts) == 1
    assert "Brand sign-off complete" in posts[0]["input"]["body"]

    fake.calls.clear()
    assert claims.run_check(args) == 0
    assert not fake.named("/issues/comments/")
    assert not [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ]


def test_run_check_post_edits_existing_comment(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.setenv("OFD_BOT_TOKEN", "bot-token")
    path = _claims_file(tmp_path)
    fake = FakeGh(
        reviews=[_review("AcmeRep", "APPROVED")],
        comments=[{"id": 42, "body": MARKER + "\nold", "user": {"type": "Bot"}}],
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0

    patch_calls = [c for c in fake.calls if c["args"][0] == f"repos/{REPO}/issues/comments/42"]
    assert len(patch_calls) == 1
    assert patch_calls[0]["args"][1:] == ("-X", "PATCH")
    assert patch_calls[0]["check"] is False
    assert patch_calls[0]["token"] == "bot-token"
    assert "Brand sign-off complete" in patch_calls[0]["input"]["body"]
    assert not [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ]


def test_run_check_post_falls_back_to_new_comment_when_edit_fails(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.setenv("OFD_BOT_TOKEN", "bot-token")
    path = _claims_file(tmp_path)
    fake = FakeGh(
        reviews=[_review("AcmeRep", "APPROVED")],
        comments=[{"id": 42, "body": MARKER + "\nold", "user": {"type": "Bot"}}],
        patch_result=None,
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0

    patch_calls = fake.named("/issues/comments/42")
    assert len(patch_calls) == 1
    assert patch_calls[0]["check"] is False
    assert patch_calls[0]["token"] == "bot-token"
    posts = [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ]
    assert len(posts) == 1
    assert posts[0]["token"] == "bot-token"


def test_run_check_post_cleared_without_comment_posts_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("OFD_BOT_TOKEN", raising=False)
    path = _claims_file(tmp_path)
    fake = FakeGh(files=[{"filename": "data/nobody/x"}])
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0

    status_call = fake.named("/statuses/")[0]
    assert status_call["input"]["state"] == "success"
    assert status_call["input"]["description"] == "No claimed brands touched"
    assert not [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ]


def test_run_check_post_ignores_marked_comments_not_from_a_bot(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("OFD_BOT_TOKEN", raising=False)
    path = _claims_file(tmp_path)
    fake = FakeGh(
        comments=[
            {"id": 1, "body": MARKER + "\nuser copy", "user": {"type": "User"}},
            {"id": 2, "body": "just a comment"},
            {"id": 3, "body": MARKER, "user": None},
        ]
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    assert [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ]


def test_run_check_post_waived_does_not_request_reviews(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("OFD_BOT_TOKEN", raising=False)
    path = _claims_file(tmp_path)
    fake = FakeGh(
        pr={
            "head": {"sha": HEAD},
            "user": {"login": "author"},
            "labels": [{"name": claims.WAIVER_LABEL}],
            "changed_files": 1,
        }
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    assert not fake.named("/requested_reviewers")
    posted = [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ][0]
    assert "waived by a maintainer" in posted["input"]["body"]


def test_run_check_post_truncated_comments_and_returns(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("OFD_BOT_TOKEN", raising=False)
    path = _claims_file(tmp_path)
    fake = FakeGh(
        pr={
            "head": {"sha": HEAD},
            "user": {"login": "author"},
            "labels": [],
            "changed_files": 4000,
        },
        files=[{"filename": "data/nobody/x"}],
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    status_call = fake.named("/statuses/")[0]
    assert status_call["input"]["state"] == "failure"
    posted = [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ][0]
    assert "too large to check" in posted["input"]["body"]


def test_run_check_post_waived_truncated_pr_uses_waived_comment(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("OFD_BOT_TOKEN", raising=False)
    path = _claims_file(tmp_path)
    fake = FakeGh(
        pr={
            "head": {"sha": HEAD},
            "user": {"login": "author"},
            "labels": [{"name": claims.WAIVER_LABEL}],
            "changed_files": 4000,
        },
        files=[{"filename": "data/nobody/x"}],
    )
    monkeypatch.setattr(claims, "_gh", fake)
    args = _gh_args(post=True)
    args.claims_file = str(path)

    assert claims.run_check(args) == 0
    status_call = fake.named("/statuses/")[0]
    assert status_call["input"]["state"] == "success"
    assert status_call["input"]["description"] == "Waived by maintainer (brand-signoff-waived)"
    assert not fake.named("/requested_reviewers")
    posted = [
        c
        for c in fake.calls
        if c["args"][0] == f"repos/{REPO}/issues/5/comments" and c["args"][1:3] == ("-X", "POST")
    ][0]
    body = posted["input"]["body"]
    assert "too large to check for changes to claimed brands" in body
    assert "brand-signoff-waived" in body
    assert "| Brand |" not in body
