"""The contribution terms: acceptance detection and that every copy of the version agrees."""

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ofd.contribution_terms import TERMS_PATH, VERSION, accepted, main

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "body",
    [
        "- [x] I agree to the [contribution terms](https://example.com)",
        "Summary\n\n## Contribution terms\n- [X] I agree to the [contribution terms](x): ...",
        "* [x] I agree to the [contribution terms](x)",
        "Changes...\n*The submitter accepted the [contribution terms](x) (version 1.0).*",
    ],
)
def test_accepted(body):
    assert accepted(body, "User")


@pytest.mark.parametrize(
    "body",
    [
        None,
        "",
        "- [ ] I agree to the [contribution terms](https://example.com)",
        "I agree to the contribution terms",
        "Quoting: `[x] I agree` somewhere else",
    ],
)
def test_not_accepted(body):
    assert not accepted(body, "User")


def test_bots_are_exempt():
    assert accepted("", "Bot")


def test_the_terms_file_for_this_version_exists():
    text = (ROOT / TERMS_PATH).read_text(encoding="utf-8")
    assert f"*Version {VERSION}," in text


# Published terms never change: contributors accepted this exact text. If this fails,
# undo the edit and publish a new version (docs/contribution-terms/vX.Y.md) instead.
# Only update a hash here for a version that hasn't been merged to main yet.
PUBLISHED = {
    "docs/contribution-terms/v1.0.md": "3dde1e7b0967a79cadcf716727218215badbd6948350c950496daf959deb1f4e",
}


@pytest.mark.parametrize("rel", sorted(PUBLISHED))
def test_published_terms_are_unchanged(rel):
    # Line endings normalised, so a Windows checkout with CRLF passes too.
    digest = hashlib.sha256((ROOT / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    assert digest == PUBLISHED[rel], f"{rel} was edited after it was published"


def test_the_web_editor_uses_the_same_version():
    ts = (ROOT / "webui/src/lib/contributionTerms.ts").read_text(encoding="utf-8")
    assert re.search(rf"CONTRIBUTION_TERMS_VERSION = '{re.escape(VERSION)}'", ts)
    assert TERMS_PATH in ts


def test_templates_and_guides_link_the_current_terms():
    for rel in (
        "CONTRIBUTING.md",
        ".github/pull_request_template.md",
        ".github/PULL_REQUEST_TEMPLATE/data-addition.md",
        ".github/PULL_REQUEST_TEMPLATE/webui-changes.md",
        ".github/PULL_REQUEST_TEMPLATE/used-by-listing.md",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert TERMS_PATH.rsplit("/", 1)[-1] in text, rel


def test_main_accepts_terms_from_env(monkeypatch, capsys):
    monkeypatch.setenv(
        "PR_BODY",
        "- [x] I agree to the [contribution terms](https://example.com): ...",
    )
    monkeypatch.delenv("PR_AUTHOR_TYPE", raising=False)

    assert main() == 0
    assert "The contribution terms were accepted." in capsys.readouterr().out


def test_main_exempts_bots(monkeypatch, capsys):
    monkeypatch.delenv("PR_BODY", raising=False)
    monkeypatch.setenv("PR_AUTHOR_TYPE", "Bot")

    assert main() == 0
    assert "The contribution terms were accepted." in capsys.readouterr().out


def test_main_fails_with_actionable_message(monkeypatch, capsys):
    monkeypatch.setenv("PR_BODY", "")
    monkeypatch.delenv("PR_AUTHOR_TYPE", raising=False)

    assert main() == 1
    out = capsys.readouterr().out
    assert "::error title=Contribution terms::" in out
    assert TERMS_PATH in out


@pytest.mark.parametrize(
    ("body", "author_type", "returncode", "needle"),
    [
        (
            "- [x] I agree to the [contribution terms](https://example.com): ...",
            "User",
            0,
            "The contribution terms were accepted.",
        ),
        ("", "User", 1, "::error title=Contribution terms::"),
    ],
)
def test_script_entrypoint_runs_with_isolated_python(body, author_type, returncode, needle):
    """CI runs `python -I ofd/contribution_terms.py` with only the standard library."""
    env = {**os.environ, "PR_BODY": body, "PR_AUTHOR_TYPE": author_type}
    result = subprocess.run(
        [sys.executable, "-I", str(ROOT / "ofd" / "contribution_terms.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == returncode
    assert needle in result.stdout
