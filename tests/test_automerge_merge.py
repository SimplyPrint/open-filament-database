"""Tests for the Auto-merge record and the merge sweep, with GitHub mocked.

The record only times the hour; everything else is re-checked when merging. These
cases cover the ways a merge must still not happen at the last moment.
"""

import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from ofd.automerge import merge, record, schedule
from ofd.automerge.eligibility import Eligibility, Item

SHA = "c" * 40
APP = 4242
ROOT = Path(__file__).resolve().parents[1]


def result(eligible=True):
    return Eligibility(eligible, SHA, [Item("E1", True, "on"), Item("E4", eligible, "hold")])


def run(conclusion="success", since=None, app=APP, sha=SHA, rid=1):
    rec = {"v": 1, "sha": sha, "eligible": conclusion == "success", "since": since}
    return {
        "id": rid,
        "app": {"id": app},
        "head_sha": sha,
        "conclusion": conclusion,
        "output": {"text": f"```json\n{json.dumps(rec)}\n```"},
    }


# --- record ---------------------------------------------------------------------


def test_only_the_apps_own_runs_on_this_commit_count(monkeypatch):
    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    runs = [
        run(since=hour_ago, app=1, rid=9),  # another app: forged
        run(since=hour_ago, sha="d" * 40, rid=8),  # another commit
        run(since=hour_ago, rid=3),
    ]
    monkeypatch.setattr(record.github, "api", lambda *a, **k: {"check_runs": runs})
    latest = record.latest("o/r", SHA, APP)
    assert latest["id"] == 3
    assert record.eligible_since(latest, SHA) == datetime.fromisoformat(hour_ago)
    assert record.eligible_since(run("neutral", hour_ago), SHA) is None


def test_writing_keeps_the_streak_and_a_break_restarts_it(monkeypatch):
    posted = []
    monkeypatch.setattr(
        record.github, "api", lambda path, method="GET", payload=None: posted.append(payload)
    )
    start = datetime(2026, 10, 28, 10, tzinfo=timezone.utc)
    record.write("o/r", result(True), run(since=start.isoformat()), "on")
    assert posted[-1]["conclusion"] == "success"
    assert (
        json.loads(re.search(r"\{.*\}", posted[-1]["output"]["text"]).group())["since"]
        == start.isoformat()
    )
    assert "22:00 Copenhagen time on 28 Oct" in posted[-1]["output"]["title"]

    record.write("o/r", result(False), run(since=start.isoformat()), "on")
    assert posted[-1]["conclusion"] == "neutral"
    record.write("o/r", result(True), run("neutral"), "shadow")
    new_since = json.loads(re.search(r"\{.*\}", posted[-1]["output"]["text"]).group())["since"]
    assert datetime.fromisoformat(new_since) > start
    assert "(shadow mode)" in posted[-1]["output"]["title"]


# --- merge ----------------------------------------------------------------------


class FakeGitHub:
    """Records every write; `head` and `labels` can change between calls."""

    def __init__(self, head=SHA, labels=()):
        self.head, self.labels, self.writes = head, list(labels), []

    def pull_request(self, repo, number):
        return {
            "number": number,
            "head": {"sha": self.head},
            "labels": [{"name": n} for n in self.labels],
        }

    def api(self, path, method="GET", payload=None):
        if method != "GET":
            self.writes.append((method, path))
        return {}


def setup_merge(
    monkeypatch, gh, eligible=True, mode="on", since="2026-10-28T10:00:00+00:00", outcome=None
):
    monkeypatch.setattr(merge, "github", gh)
    monkeypatch.setattr(record, "latest", lambda *a: run(since=since))
    monkeypatch.setattr(record, "write", lambda *a, **k: gh.writes.append(("record", "")))
    snapshot = type("S", (), {"leaves": [], "pr": {"mergeable": True}})()
    gh.collected = 0

    def collect(*a, **k):
        gh.collected += 1
        return snapshot, {}

    monkeypatch.setattr(merge, "collect", collect)
    monkeypatch.setattr(merge, "evaluate", lambda *a, **k: outcome or result(eligible))
    return {"mode": mode, "app_id": APP}, snapshot


PR = {"number": 7, "head": {"sha": SHA}}


def test_merges_with_the_sha_pinned_then_says_lgtm(monkeypatch):
    gh = FakeGitHub()
    cfg, _ = setup_merge(monkeypatch, gh)
    monkeypatch.setattr(merge, "context_for", lambda *a: None)
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None) == "merged"
    assert gh.writes[0] == ("PUT", "repos/o/r/pulls/7/merge")
    assert gh.writes[1] == ("POST", "repos/o/r/issues/7/comments")


def test_a_push_or_hold_at_the_last_moment_wins(monkeypatch):
    for gh in (FakeGitHub(head="e" * 40), FakeGitHub(labels=["hold"])):
        cfg, _ = setup_merge(monkeypatch, gh)
        assert (
            merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None)
            == "changed at the last moment"
        )
        assert gh.writes == []


def test_shadow_mode_and_dry_runs_never_merge(monkeypatch):
    gh = FakeGitHub()
    cfg, _ = setup_merge(monkeypatch, gh, mode="shadow")
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None) == "would merge"
    cfg, _ = setup_merge(monkeypatch, gh)
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=True, window=None) == "would merge"
    assert gh.writes == []


UNLABEL = ("DELETE", "repos/o/r/issues/7/labels/auto-merge")
LABELLED = {**PR, "labels": [{"name": "auto-merge"}]}


def test_the_sweep_unlabels_a_pr_with_no_eligible_record_at_its_head(monkeypatch):
    """A push after labelling whose AI review never produced a record: the old head's
    label would promise a merge forever."""
    gh = FakeGitHub()
    cfg, _ = setup_merge(monkeypatch, gh)
    monkeypatch.setattr(record, "latest", lambda *a: None)
    assert merge._merge_one("o/r", ROOT, LABELLED, cfg, dry_run=True, window=None) == (
        "not eligible"
    )
    assert gh.writes == []  # a dry run changes nothing
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None) == "not eligible"
    assert gh.writes == []  # no label, no call
    assert merge._merge_one("o/r", ROOT, LABELLED, cfg, dry_run=False, window=None) == (
        "not eligible"
    )
    assert gh.writes == [UNLABEL]


def test_shadow_mode_takes_down_labels_left_from_on_mode(monkeypatch):
    gh = FakeGitHub()
    cfg, _ = setup_merge(monkeypatch, gh, mode="shadow")
    assert merge._merge_one("o/r", ROOT, LABELLED, cfg, dry_run=False, window=None) == (
        "would merge"
    )
    assert gh.writes == [UNLABEL]


def test_no_longer_eligible_records_why_and_does_not_merge(monkeypatch):
    gh = FakeGitHub()
    cfg, _ = setup_merge(monkeypatch, gh, eligible=False)
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None).startswith(
        "no longer eligible"
    )
    assert gh.writes == [("record", ""), UNLABEL]


def test_a_sweep_before_the_hour_waits_and_keeps_the_clock(monkeypatch):
    """Evaluating early would fail E20 and record "not eligible", ending the streak
    for good: nothing re-evaluates an idle PR (#890)."""
    gh = FakeGitHub()
    since = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    cfg, _ = setup_merge(monkeypatch, gh, since=since)
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None).startswith(
        "waiting until"
    )
    assert gh.writes == [] and gh.collected == 0


def test_tonights_window_merges_only_what_was_due_by_22(monkeypatch):
    """A PR must be eligible by 21:00 to merge at 22:00; later ones wait a night."""
    gh = FakeGitHub()
    window = datetime(2026, 11, 26, 22, tzinfo=schedule.MERGE_TZ)
    late = (window - timedelta(minutes=30)).isoformat()
    cfg, _ = setup_merge(monkeypatch, gh, since=late)
    out = merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=window)
    assert out == "waiting for 22:00 Copenhagen time on 27 Nov"
    assert gh.writes == [] and gh.collected == 0

    monkeypatch.setattr(merge, "context_for", lambda *a: None)
    early = (window - timedelta(minutes=60)).isoformat()
    cfg, _ = setup_merge(monkeypatch, gh, since=early)
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=window) == "merged"


def test_a_sweep_outside_the_window_touches_nothing(monkeypatch):
    gh = FakeGitHub()
    monkeypatch.setattr(merge, "github", gh)
    monkeypatch.setattr(merge, "settings", lambda: {"mode": "on", "app_id": APP})
    monkeypatch.setattr(schedule, "window_start", lambda now: None)
    monkeypatch.setattr(gh, "api_list", lambda *a: [PR], raising=False)
    monkeypatch.setattr(merge, "_merge_one", lambda *a: pytest.fail("swept outside the window"))
    assert merge.sweep("o/r", ROOT) == {}


def test_a_daytime_dry_run_previews_instead_of_returning_nothing(monkeypatch):
    gh = FakeGitHub()
    seen = []
    monkeypatch.setattr(merge, "github", gh)
    monkeypatch.setattr(merge, "settings", lambda: {"mode": "on", "app_id": APP})
    monkeypatch.setattr(schedule, "window_start", lambda now: None)
    monkeypatch.setattr(gh, "api_list", lambda *a: [PR], raising=False)
    monkeypatch.setattr(merge, "_merge_one", lambda *a: seen.append(a[-1]) or "would merge")
    assert merge.sweep("o/r", ROOT, dry_run=True) == {7: "would merge"}
    assert seen[0].hour == schedule.MERGE_HOUR


def test_git_decides_whether_a_pr_merges_cleanly(tmp_path):
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
    _git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "f").write_text("a\n")
    subprocess.run([*git, "add", "."], cwd=tmp_path, check=True)
    subprocess.run([*git, "commit", "-qm", "base"], cwd=tmp_path, check=True)
    for branch, text in (("pr", "pr\n"), ("main", "main\n")):
        _git(tmp_path, "checkout", "-q", "-B", branch, "main")
        (tmp_path / "f").write_text(text)
        subprocess.run([*git, "commit", "-qam", branch], cwd=tmp_path, check=True)
    assert merge.merges_cleanly(tmp_path, "main", "pr") is False
    assert merge.merges_cleanly(tmp_path, "main", "main~1") is True
    assert merge.merges_cleanly(tmp_path, "main", "no-such-ref") is None


def test_mergeability_not_computed_yet_waits_and_keeps_the_clock(monkeypatch):
    """GitHub's lazily computed ``mergeable: null`` once ended the streak of PRs that
    were fine in every other way (#928, #927, #921, #899, #897, #895)."""
    gh = FakeGitHub()
    unknown = Eligibility(False, SHA, [Item("E1", True, "on"), Item("E18", False, "None")])
    cfg, snapshot = setup_merge(monkeypatch, gh, outcome=unknown)
    snapshot.pr = {"mergeable": None}
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None).startswith("waiting")
    assert gh.writes == []

    snapshot.pr = {"mergeable": False}  # a real conflict is recorded
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None).startswith(
        "no longer eligible"
    )
    assert gh.writes == [("record", ""), UNLABEL]


def test_mergeable_is_re_read_until_github_has_computed_it(monkeypatch):
    answers = iter([None, None, True])
    calls = []

    class GH:
        @staticmethod
        def pull_request(repo, number):
            calls.append(number)
            return {"state": "open", "mergeable": next(answers)}

    monkeypatch.setattr(merge, "github", GH)
    monkeypatch.setattr(merge.time, "sleep", lambda s: None)
    assert merge.settled_pull_request("o/r", 7)["mergeable"] is True
    assert len(calls) == 3

    answers = iter([None] * 10)
    calls.clear()
    assert merge.settled_pull_request("o/r", 7)["mergeable"] is None
    assert len(calls) == merge.MERGEABLE_TRIES


# --- the auto-merge label -------------------------------------------------------


class LabelGitHub:
    """``github.api`` for the label calls: records them, fails the ones in ``errors``."""

    GitHubError = merge.github.GitHubError

    def __init__(self, errors=None):
        self.calls, self.errors = [], dict(errors or {})

    def api(self, path, method="GET", payload=None):
        self.calls.append((method, path, payload))
        if (method, path) in self.errors:
            raise self.GitHubError(f"{method} {path}: {self.errors[(method, path)]}")
        return {}


@pytest.fixture
def label_gh(monkeypatch):
    def make(errors=None):
        gh = LabelGitHub(errors)
        monkeypatch.setattr(merge, "github", gh)
        monkeypatch.setattr(merge, "_LABEL_READY", set())
        return gh

    return make


def test_an_eligible_pr_gets_the_label(label_gh):
    gh = label_gh()
    merge.sync_label("o/r", 7, True, "on")
    assert gh.calls == [
        ("GET", "repos/o/r/labels/auto-merge", None),
        ("POST", "repos/o/r/issues/7/labels", {"labels": ["auto-merge"]}),
    ]
    merge.sync_label("o/r", 8, True, "on")  # the label is looked up once per process
    assert gh.calls[-1] == ("POST", "repos/o/r/issues/8/labels", {"labels": ["auto-merge"]})
    assert len(gh.calls) == 3


def test_the_label_is_created_on_first_use(label_gh):
    gh = label_gh(errors={("GET", "repos/o/r/labels/auto-merge"): "gh: Not Found (HTTP 404)"})
    merge.sync_label("o/r", 7, True, "on")
    method, path, payload = gh.calls[1]
    assert (method, path) == ("POST", "repos/o/r/labels")
    assert payload["name"] == "auto-merge" and payload["color"] == "0e8a16"
    assert "unless labelled hold" in payload["description"]
    assert gh.calls[2][:2] == ("POST", "repos/o/r/issues/7/labels")


def test_an_ineligible_pr_loses_the_label_and_a_missing_one_is_fine(label_gh):
    gh = label_gh(
        errors={
            ("DELETE", "repos/o/r/issues/7/labels/auto-merge"): "Label does not exist (HTTP 404)"
        }
    )
    merge.sync_label("o/r", 7, False, "on")
    assert gh.calls == [("DELETE", "repos/o/r/issues/7/labels/auto-merge", None)]


def test_a_pr_known_to_be_unlabelled_is_left_alone(label_gh):
    """No DELETE for a label the PR doesn't carry: each one was a 403/404 in the log."""
    gh = label_gh()
    merge.sync_label("o/r", 7, False, "on", False)
    merge.sync_label("o/r", 7, True, "shadow", False)
    assert gh.calls == []
    merge.sync_label("o/r", 7, False, "on", True)
    assert gh.calls == [("DELETE", "repos/o/r/issues/7/labels/auto-merge", None)]


def test_shadow_and_off_modes_only_ever_unlabel(label_gh):
    """Nothing merges outside `on`, so a label left from it must not stay."""
    gh = label_gh()
    for mode in ("shadow", "off"):
        merge.sync_label("o/r", 7, True, mode)
        merge.sync_label("o/r", 7, False, mode)
    assert gh.calls == [("DELETE", "repos/o/r/issues/7/labels/auto-merge", None)] * 4


def test_a_label_created_by_a_parallel_evaluation_is_fine(monkeypatch):
    """gh reports "already exists" only as a bare HTTP 422 on stderr."""
    calls = []
    lookups = iter([merge.github.GitHubError("GET: gh: Not Found (HTTP 404)"), {}])

    class GH:
        GitHubError = merge.github.GitHubError

        def api(self, path, method="GET", payload=None):
            calls.append((method, path))
            if method == "GET":
                found = next(lookups)
                if isinstance(found, Exception):
                    raise found
                return found
            if path == "repos/o/r/labels":
                raise self.GitHubError("POST: gh: Validation Failed (HTTP 422)")
            return {}

    monkeypatch.setattr(merge, "github", GH())
    monkeypatch.setattr(merge, "_LABEL_READY", set())
    merge.sync_label("o/r", 7, True, "on")
    assert calls[-1] == ("POST", "repos/o/r/issues/7/labels")


def test_the_label_is_set_with_the_label_token(monkeypatch):
    """GITHUB_TOKEN's label events start no workflow, so a flip re-runs no check."""
    seen = []
    monkeypatch.setattr(merge.github, "api", lambda *a, **k: seen.append(k.get("token")))
    monkeypatch.setattr(merge, "_LABEL_READY", {"o/r"})
    monkeypatch.setenv("OFD_LABEL_TOKEN", "ghs_label")
    merge.sync_label("o/r", 7, True, "on")
    merge.sync_label("o/r", 7, False, "on")
    monkeypatch.delenv("OFD_LABEL_TOKEN")
    merge.sync_label("o/r", 7, False, "on")
    assert seen == ["ghs_label", "ghs_label", None]


def test_a_label_failure_never_fails_the_evaluation(label_gh, capsys):
    adding = label_gh(errors={("POST", "repos/o/r/issues/7/labels"): "HTTP 500"})
    merge.sync_label("o/r", 7, True, "on")
    removing = label_gh(errors={("DELETE", "repos/o/r/issues/7/labels/auto-merge"): "HTTP 403"})
    merge.sync_label("o/r", 7, False, "on")
    assert adding.calls[-1][0] == "POST" and removing.calls[-1][0] == "DELETE"
    err = capsys.readouterr().err
    assert "couldn't add" in err and "couldn't remove" in err


def snapshot_with(labels=()):
    pr = {"head": {"sha": SHA}, "labels": [{"name": n} for n in labels]}
    return type("S", (), {"pr": pr, "checks": {}})()


def test_evaluate_pr_labels_right_after_recording(monkeypatch):
    calls = []
    monkeypatch.setattr(merge, "settings", lambda: {"mode": "on", "app_id": APP})
    monkeypatch.setattr(merge, "collect", lambda *a, **k: (snapshot_with(), {}))
    monkeypatch.setattr(merge, "evaluate", lambda *a, **k: result(True))
    monkeypatch.setattr(merge.github, "pull_request", lambda *a: {"head": {"sha": SHA}})
    monkeypatch.setattr(record, "latest", lambda *a: None)
    monkeypatch.setattr(record, "write", lambda *a, **k: calls.append("record"))
    monkeypatch.setattr(merge, "sync_label", lambda *a: calls.append(("label", *a)))
    merge.evaluate_pr("o/r", ROOT, 7, None, post=True)
    assert calls == ["record", ("label", "o/r", 7, True, "on", False)]
    calls.clear()
    merge.evaluate_pr("o/r", ROOT, 7, None, post=False)
    assert calls == []


def test_a_hold_added_while_proofs_were_fetched_counts(monkeypatch):
    """An evaluation started by the AI review runs alongside the one `hold` started;
    finishing last, it must not record or label from the labels it collected."""
    seen = []
    monkeypatch.setattr(merge, "settings", lambda: {"mode": "on", "app_id": APP})
    monkeypatch.setattr(merge, "collect", lambda *a, **k: (snapshot_with(), {}))
    monkeypatch.setattr(
        merge.github,
        "pull_request",
        lambda *a: {"head": {"sha": SHA}, "labels": [{"name": "hold"}], "draft": False},
    )

    def evaluate(snapshot, **_):
        seen.append({label["name"] for label in snapshot.pr["labels"]})
        return result("hold" not in seen[-1])

    monkeypatch.setattr(merge, "evaluate", evaluate)
    monkeypatch.setattr(record, "latest", lambda *a: None)
    monkeypatch.setattr(record, "write", lambda *a, **k: None)
    labelled = []
    monkeypatch.setattr(merge, "sync_label", lambda *a: labelled.append(a[2]))
    assert not merge.evaluate_pr("o/r", ROOT, 7, None, post=True).eligible
    assert seen == [{"hold"}] and labelled == [False]


def test_lgtm_text_matches_the_webui():
    ts = (ROOT / "webui/src/lib/config/reviewMessages.ts").read_text(encoding="utf-8")
    quoted = re.search(r'LGTM_MESSAGE\s*=\s*"((?:[^"\\]|\\.)*)"', ts).group(1)
    assert json.loads(f'"{quoted}"') == merge.LGTM_MESSAGE


# --- E19: the merged tree -------------------------------------------------------

ROOT = Path(__file__).parent.parent


def _git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_merged_tree_is_validated_outside_a_checkout(tmp_path, monkeypatch):
    """The merged tree is extracted to a plain folder; continuity once failed there on
    every PR ("not a git repository"), so nothing could ever merge (#798)."""
    shutil.copytree(ROOT / "data" / "3dfox", tmp_path / "data" / "3dfox")
    shutil.copytree(ROOT / "stores", tmp_path / "stores")
    shutil.copytree(ROOT / "schemas", tmp_path / "schemas")  # validate reads them from cwd
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "add", ".")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "main")
    monkeypatch.setenv("PYTHONPATH", str(ROOT))

    fil = tmp_path / "data/3dfox/PLA/pla_refill/filament.json"
    doc = json.loads(fil.read_text())
    doc["max_print_temperature"] += 1  # a real edit whatever the data says
    fil.write_text(json.dumps(doc, indent=2) + "\n")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "edit")
    assert merge.merged_tree_errors(tmp_path, "main~1", "HEAD") == []

    shutil.rmtree(tmp_path / "data/3dfox/PLA/pla_refill/blue")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "drop")
    errors = merge.merged_tree_errors(tmp_path, "main~2", "HEAD")
    assert any(e.startswith("`ofd uuid continuity`") for e in errors), errors


def test_checks_still_running_wait_and_keep_the_clock(monkeypatch):
    """The bot's own `auto-merge` label re-runs some required checks; catching them
    mid-run must not end the streak and drop the label."""
    gh = FakeGitHub()
    running = Eligibility(False, SHA, [Item("E1", True, "on"), Item("E16", False, "not green")])
    cfg, snapshot = setup_merge(monkeypatch, gh, outcome=running)
    snapshot.pr = {"mergeable": True}
    snapshot.checks = {"Validate data - uuid continuity": "pending", "Brand sign-off": "success"}
    out = merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None)
    assert out == "waiting: checks are still running"
    assert gh.writes == []

    snapshot.checks = {"Validate data - uuid continuity": "failure"}  # a real failure is recorded
    assert merge._merge_one("o/r", ROOT, PR, cfg, dry_run=False, window=None).startswith(
        "no longer eligible"
    )
    assert gh.writes == [("record", ""), UNLABEL]


def test_checks_only_pending():
    assert merge.checks_only_pending({"a": "pending", "b": "success", "Auto-merge": "neutral"})
    assert not merge.checks_only_pending({"a": "pending", "b": "failure"})
    assert not merge.checks_only_pending({"a": "success"})


def test_the_review_reads_the_same_auto_merge_settings_as_the_check():
    """The review comment's "Auto-merge:" line is worked out by ``ofd review post``,
    through ``merge.settings()``; without the variables it reads auto-merge as off and
    says so on every PR."""
    import yaml

    def steps(path):
        doc = yaml.safe_load((ROOT / ".github/workflows" / path).read_text())
        return [step for job in doc["jobs"].values() for step in job.get("steps", [])]

    def settings(step):
        return {k: v for k, v in (step.get("env") or {}).items() if k.startswith("OFD_AUTOMERGE")}

    wanted = {}
    for step in steps("auto_merge.yaml"):
        wanted |= settings(step)
    assert {"OFD_AUTOMERGE", "OFD_AUTOMERGE_APP_ID", "OFD_AUTOMERGE_BLOCKED_USERS"} <= set(wanted)
    posts = [s for s in steps("ai_review.yaml") if "ofd review post" in s.get("run", "")]
    assert posts
    for step in posts:
        assert settings(step) == wanted, step["name"]


# --- contribution terms warning ---------------------------------------------------


def test_checks_only_pending_ignores_the_contribution_terms_check():
    assert merge.checks_only_pending({"a": "pending", "Contribution terms": "failure"})
    assert not merge.checks_only_pending({"Contribution terms": "pending"})


def test_a_cancelled_check_counts_as_failed(monkeypatch):
    runs = {
        "check_runs": [
            {"name": "a", "status": "completed", "conclusion": "cancelled"},
            {"name": "b", "status": "completed", "conclusion": "skipped"},
            {"name": "c", "status": "completed", "conclusion": "neutral"},
        ]
    }
    monkeypatch.setattr(
        merge.github, "api", lambda path, *a, **k: runs if "check-runs" in path else {}
    )
    assert merge.check_states("o/r", SHA) == {"a": "failure", "b": "skipped", "c": "neutral"}


def test_the_newest_run_of_a_check_wins(monkeypatch):
    """GitHub lists check runs newest first: a re-run's result must beat the old one."""
    runs = {
        "check_runs": [
            {"id": 30, "name": "a", "status": "completed", "conclusion": "success"},
            {"id": 21, "name": "b", "status": "in_progress", "conclusion": None},
            {"id": 20, "name": "b", "status": "completed", "conclusion": "success"},
            {"id": 10, "name": "a", "status": "completed", "conclusion": "failure"},
        ]
    }
    monkeypatch.setattr(
        merge.github, "api", lambda path, *a, **k: runs if "check-runs" in path else {}
    )
    assert merge.check_states("o/r", SHA) == {"a": "success", "b": "pending"}


def _gh(monkeypatch, runs, statuses=()):
    def api(path, *a, **k):
        if "check-runs" in path:
            return {"check_runs": runs}
        if path.endswith("/status?per_page=100"):
            return {"statuses": list(statuses)}
        return {}

    monkeypatch.setattr(merge.github, "api", api)


def test_a_passing_check_cant_hide_another_apps_failing_check_of_the_same_name(monkeypatch):
    run = {"status": "completed", "name": "test"}
    _gh(
        monkeypatch,
        [
            {**run, "id": 11, "app": {"id": 2}, "conclusion": "success"},
            {**run, "id": 10, "app": {"id": 1}, "conclusion": "failure"},
        ],
    )
    assert merge.check_states("o/r", SHA) == {"test": "failure"}


def test_a_skipped_twin_doesnt_turn_a_success_grey(monkeypatch):
    run = {"status": "completed", "name": "test"}
    _gh(
        monkeypatch,
        [
            {**run, "id": 11, "app": {"id": 2}, "conclusion": "skipped"},
            {**run, "id": 10, "app": {"id": 1}, "conclusion": "success"},
        ],
    )
    assert merge.check_states("o/r", SHA) == {"test": "success"}


def test_a_status_and_a_check_run_of_the_same_name_both_count(monkeypatch):
    run = {"id": 1, "name": "lint", "status": "completed", "conclusion": "failure"}
    _gh(monkeypatch, [run], [{"context": "lint", "state": "success"}])
    assert merge.check_states("o/r", SHA) == {"lint": "failure"}
    run = {**run, "conclusion": "success"}
    _gh(monkeypatch, [run], [{"context": "lint", "state": "error"}])
    assert merge.check_states("o/r", SHA) == {"lint": "failure"}


def test_check_runs_past_the_first_hundred_still_count(monkeypatch):
    first = [
        {"id": 1000 - i, "name": f"c{i}", "status": "completed", "conclusion": "success"}
        for i in range(100)
    ]
    second = [{"id": 1, "name": "old", "status": "completed", "conclusion": "failure"}]
    pages = []

    def api(path, *a, **k):
        if "check-runs" in path:
            pages.append(path)
            return {"check_runs": first if path.endswith("page=1") else second}
        return {}

    monkeypatch.setattr(merge.github, "api", api)
    states = merge.check_states("o/r", SHA)
    assert len(pages) == 2
    assert states["old"] == "failure" and len(states) == 101


def held_by(*ids):
    return Eligibility(False, SHA, [Item("E1", True, "on")] + [Item(i, False, "no") for i in ids])


@pytest.fixture
def terms_gh(monkeypatch):
    """``evaluate_pr`` with GitHub mocked; returns (set_outcome, comments posted)."""
    state = {"result": held_by("E23"), "checks": {}, "mode": "on"}
    comments = []
    monkeypatch.setattr(merge, "settings", lambda: {"mode": state["mode"], "app_id": APP})

    def collect(*a, **k):
        snapshot = snapshot_with()
        snapshot.checks = state["checks"]
        return snapshot, {}

    monkeypatch.setattr(merge, "collect", collect)
    monkeypatch.setattr(merge, "evaluate", lambda *a, **k: state["result"])
    monkeypatch.setattr(merge.github, "pull_request", lambda *a: {"head": {"sha": SHA}})
    monkeypatch.setattr(record, "latest", lambda *a: None)
    monkeypatch.setattr(record, "write", lambda *a, **k: None)
    monkeypatch.setattr(merge, "sync_label", lambda *a: None)
    monkeypatch.setattr(
        merge.github,
        "find_marker_comment",
        lambda repo, number, marker: next((c for c in comments if marker in c["body"]), None),
    )

    def api(path, method="GET", payload=None, **_):
        assert (path, method) == ("repos/o/r/issues/7/comments", "POST")
        comments.append(payload)

    monkeypatch.setattr(merge.github, "api", api)
    return state, comments


def test_terms_as_the_last_blocker_are_asked_for_once(terms_gh):
    state, comments = terms_gh
    merge.evaluate_pr("o/r", ROOT, 7, None, post=True)
    merge.evaluate_pr("o/r", ROOT, 7, None, post=True)
    assert len(comments) == 1
    assert comments[0]["body"].startswith(merge.TERMS_MARKER)
    assert "- [x] I agree to the [contribution terms](" in comments[0]["body"]


def test_checks_still_running_dont_stop_the_terms_warning(terms_gh):
    state, comments = terms_gh
    state["result"] = held_by("E16", "E23")
    state["checks"] = {"Validate data - uuids": "pending"}
    merge.evaluate_pr("o/r", ROOT, 7, None, post=True)
    assert len(comments) == 1


@pytest.mark.parametrize(
    ("mode", "held", "checks", "post"),
    [
        ("shadow", ("E23",), {}, True),  # shadow mode stays quiet
        ("on", ("E12", "E23"), {}, True),  # something else needs a maintainer anyway
        ("on", ("E16", "E23"), {"Validate data - uuids": "failure"}, True),
        ("on", ("E4",), {}, True),  # terms accepted
        ("on", ("E23",), {}, False),  # not posting at all
    ],
)
def test_no_terms_warning_unless_the_terms_are_the_last_blocker(terms_gh, mode, held, checks, post):
    state, comments = terms_gh
    state.update(mode=mode, result=held_by(*held), checks=checks)
    merge.evaluate_pr("o/r", ROOT, 7, None, post=post)
    assert comments == []


def test_a_terms_warning_that_fails_never_fails_the_evaluation(terms_gh, monkeypatch, capsys):
    def refuse(*a, **k):
        raise merge.github.GitHubError("403")

    monkeypatch.setattr(merge.github, "api", refuse)
    assert not merge.evaluate_pr("o/r", ROOT, 7, None, post=True).eligible
    assert "couldn't post the contribution terms warning" in capsys.readouterr().err
