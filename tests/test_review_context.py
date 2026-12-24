"""Tests for the review prompt context builders (ofd/review/context.py)."""

import pytest

from ofd.automerge.proof import OFFICIAL_WIKIS, Leaf
from ofd.review.checks import Finding
from ofd.review.context import (
    MAX_FILE_CHARS,
    MAX_PROOF_LINES,
    _cap,
    _fence,
    _file_section,
    build_context,
    is_uuid_pointer,
    values_section,
)
from ofd.review.flipflop import Change, FlipFlop
from ofd.review.gitdata import ChangedFile

PATH = "data/acme/PLA/basic/filament.json"


def test_fence_uses_triple_backticks_and_strips_trailing_whitespace():
    assert _fence("hello\n") == "```\nhello\n```"
    assert _fence('{"a": 1}', "json") == '```json\n{"a": 1}\n```'


def test_fence_switches_to_four_backticks_when_text_contains_a_fence():
    assert _fence("before\n```\ncode", "diff") == "````diff\nbefore\n```\ncode\n````"


def test_cap_leaves_short_text_alone_and_marks_truncation():
    assert _cap("abc", 3) == "abc"
    assert _cap("abcdef", 3) == ("abc\n... (3 more characters; Read the file for the rest)")
    long_text = "x" * (MAX_FILE_CHARS + 1)
    assert _cap(long_text).endswith("(1 more characters; Read the file for the rest)")


def test_file_section_for_added_file_uses_json_and_head_text():
    change = ChangedFile(status="A", path=PATH, head_text='{"id": "basic"}')

    assert _file_section(change) == (f'### `{PATH}` (added)\n\n```json\n{{"id": "basic"}}\n```\n')


def test_file_section_for_deleted_file_dumps_before_as_json():
    change = ChangedFile(status="D", path=PATH, before={"name": "Grün"})

    assert _file_section(change) == (
        f'### `{PATH}` (deleted)\n\n```json\n{{\n  "name": "Grün"\n}}\n```\n'
    )


def test_file_section_for_modified_file_shows_a_unified_diff():
    change = ChangedFile(status="M", path=PATH, before={"name": "Old"}, after={"name": "New"})

    section = _file_section(change)

    assert section.startswith(f"### `{PATH}` (modified)\n\n```diff\n--- before\n+++ after\n")
    assert '-  "name": "Old"' in section
    assert '+  "name": "New"' in section
    assert section.endswith("\n```\n")


def test_file_section_falls_back_to_status_as_title():
    change = ChangedFile(status="R", path=PATH, before={"a": 1}, after={"a": 2})

    assert _file_section(change).startswith(f"### `{PATH}` (R)\n\n```diff\n")


def test_build_context_includes_pr_metadata_and_all_sections():
    pr = {"number": 42, "title": "Add PLA Basic", "body": "Updates temps."}
    changes = [
        ChangedFile(status="A", path=PATH, head_text='{"id": "basic"}'),
    ]
    finding = Finding("temps", "warning", PATH, "Check this", "/max_print_temperature")
    flipflop = FlipFlop(
        path=PATH,
        pointer="/max_print_temperature",
        kind="revert",
        new_value=210,
        timeline=[Change(220, "Alice", "abcdef123456", "2026-01-01")],
    )
    gaps = [
        {"path": PATH, "pointer": "/density", "missing": ["density", "diameter_tolerance"]},
        {"path": PATH, "pointer": "", "missing": ["note"]},
    ]
    hints = [Finding("trait", "hint", PATH, "Maybe silk", "")]

    text = build_context(pr, changes, ["docs/manual.md"], [finding], [flipflop], gaps, hints)

    assert text.startswith("# Pull request #42\n")
    assert "Title: Add PLA Basic\n\nUpdates temps." in text
    assert f"- [warning] `{PATH}` /max_print_temperature: Check this" in text
    assert f"- `{PATH}`: `/max_print_temperature` is going back to `210`" in text
    assert f"- `{PATH}` /density: density, diameter_tolerance" in text
    assert f"- `{PATH}` (root): note" in text
    assert "## Research leads (check the product page; propose what holds, never report)" in text
    assert f"- `{PATH}` (root): Maybe silk" in text
    assert "- `docs/manual.md`" in text
    assert f"### `{PATH}` (added)" in text


def test_build_context_defaults_empty_lists_and_missing_title_body():
    text = build_context({"number": 7}, [], [], [], [], [])

    assert text.startswith("# Pull request #7\n")
    assert "Title: \n\n(no description)" in text
    assert text.count("- none") == 3
    assert "## Research leads" not in text
    assert "## Other changed files" not in text


def test_build_context_caps_each_file_section():
    long_text = "x" * (MAX_FILE_CHARS + 5)
    change = ChangedFile(status="A", path=PATH, head_text=long_text)

    text = build_context({"number": 1, "title": "t", "body": "b"}, [change], [], [], [], [])

    assert "(5 more characters; Read the file for the rest)" in text


def test_build_context_caps_total_size_and_lists_remaining_files(monkeypatch):
    monkeypatch.setattr("ofd.review.context.MAX_CONTEXT_CHARS", 1_000)
    changes = [
        ChangedFile(status="A", path=f"data/acme/PLA/f{i}/filament.json", head_text="{}")
        for i in range(20)
    ]

    text = build_context({"number": 1, "title": "t", "body": "b"}, changes, [], [], [], [])

    assert "more changed files not shown; Read them as needed:" in text
    marker = "more changed files not shown; Read them as needed:"
    listed = text.split(marker, 1)[1].strip().splitlines()
    assert listed[0].startswith("- `data/acme/PLA/f")
    assert listed[-1] == "- `data/acme/PLA/f19/filament.json`"
    assert len(listed) < len(changes)


@pytest.mark.parametrize(
    ("pointer", "expected"),
    [
        ("/uuid", True),
        ("/0/uuid", True),
        ("/moved_from", True),
        ("/moved_from/1", True),
        ("uuid", True),
        ("/name", False),
        ("/uuid_other", False),
        ("", False),
    ],
)
def test_is_uuid_pointer(pointer, expected):
    assert is_uuid_pointer(pointer) is expected


def test_values_section_returns_empty_for_no_leaves():
    assert values_section([]) == ""


def test_values_section_lists_provable_judged_and_human_values():
    leaves = [
        Leaf(PATH, "/max_print_temperature", "modify", 210, 220, "filament", "M"),
        Leaf(PATH, "/name", "modify", "Old", "New", "filament", "M"),
        Leaf(PATH, "/uuid", "modify", "old", "new", "filament", "M"),
    ]

    text = values_section(leaves)

    expected_wikis = ", ".join(f"`{w}`" for w in sorted(OFFICIAL_WIKIS))
    assert "## Values to prove" in text
    assert f"Brand wikis that count as the brand's own site: {expected_wikis}." in text
    assert f"- `{PATH}` `/max_print_temperature` = `220`" in text
    assert "## Judged by you alone" in text
    assert f'- `{PATH}` `/name` = `"New"`' in text
    assert "## Needs a maintainer (don't research these)" in text
    assert f"- `{PATH}` `/uuid` (modify)" in text


def test_values_section_with_no_provable_leaves_says_proofs_empty():
    leaves = [Leaf(PATH, "/name", "modify", "Old", "New", "filament", "M")]

    text = values_section(leaves)

    assert "- none: leave `proofs` empty" in text
    assert "## Judged by you alone" in text
    assert "## Needs a maintainer" not in text


def test_values_section_limits_each_list():
    provable = [Leaf(PATH, "/max_print_temperature", "modify", 210, 220, "filament", "M")] * (
        MAX_PROOF_LINES + 2
    )
    judged = [Leaf(PATH, "/name", "modify", "Old", "New", "filament", "M")] * (MAX_PROOF_LINES + 2)
    human = [Leaf(PATH, "/uuid", "modify", "old", "new", "filament", "M")] * (MAX_PROOF_LINES + 2)

    text = values_section(provable + judged + human)

    assert text.count(f"- `{PATH}` `/max_print_temperature`") == MAX_PROOF_LINES
    assert text.count(f"- `{PATH}` `/name`") == MAX_PROOF_LINES
    assert text.count(f"- `{PATH}` `/uuid`") == MAX_PROOF_LINES
    assert "- ... and 2 more (skip them)" in text
    assert "- ... and 2 more\n" in text
    assert text.count("- ... and 2 more") == 3
