"""Tests for the build error/warning collector."""

from pathlib import Path

from ofd.builder.errors import BuildError, BuildErrorLevel, BuildResult


def test_build_error_string_includes_optional_path():
    without_path = BuildError(BuildErrorLevel.ERROR, "Parser", "bad json")
    with_path = BuildError(BuildErrorLevel.WARNING, "Parser", "bad value", Path("data/a.json"))

    assert str(without_path) == "ERROR - Parser: bad json"
    assert str(with_path) == "WARNING - Parser: bad value [data/a.json]"


def test_empty_result_counts_and_summary(capsys):
    result = BuildResult()

    assert result.errors == []
    assert result.has_errors is False
    assert result.error_count == 0
    assert result.warning_count == 0

    result.print_summary()
    assert capsys.readouterr().out == ""


def test_add_helpers_set_levels_and_merge_results():
    first = BuildResult()
    first.add_warning("Data", "missing field", Path("data/a.json"))
    first.add_err("Data", "invalid id")

    second = BuildResult()
    explicit = BuildError(BuildErrorLevel.ERROR, "Build", "failed")
    second.add_error(explicit)
    first.merge(second)

    assert first.errors[1] == BuildError(BuildErrorLevel.ERROR, "Data", "invalid id", path=None)
    assert first.errors[-1] is explicit
    assert first.has_errors is True
    assert first.error_count == 2
    assert first.warning_count == 1


def test_warning_only_result_has_no_errors():
    result = BuildResult()
    result.add_warning("Data", "warn")

    assert result.has_errors is False
    assert result.error_count == 0
    assert result.warning_count == 1


def test_merge_with_empty_result_keeps_errors():
    result = BuildResult()
    result.add_err("Data", "bad")

    result.merge(BuildResult())

    assert result.error_count == 1


def test_print_summary_groups_categories_alphabetically(capsys):
    result = BuildResult()
    path = Path("data/acme/filament.json")
    result.add_warning("Zeta", "warn one", path)
    result.add_err("Alpha", "boom")
    result.add_err("Alpha", "boom two", path)

    result.print_summary()

    assert capsys.readouterr().out == (
        "\nAlpha (2):\n"
        + "-" * 80
        + "\n  ERROR - Alpha: boom\n"
        + "  ERROR - Alpha: boom two [data/acme/filament.json]\n"
        + "\nZeta (1):\n"
        + "-" * 80
        + "\n  WARNING - Zeta: warn one [data/acme/filament.json]\n"
    )
