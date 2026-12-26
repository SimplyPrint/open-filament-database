"""Tests for the HTML landing page exporter (ofd/builder/exporters/html_exporter.py)."""

from pathlib import Path

from ofd.builder.exporters.html_exporter import (
    build_abstract_file_tree,
    export_html,
    generate_stats_html,
    process_template,
)
from ofd.builder.models import Database

VERSION = "2026.1.1"
GENERATED_AT = "2026-01-01T00:00:00Z"
TEMPLATE = "<title><VERSION/></title><time><GENERATED_AT/></time><STATS/><OUTPUTFILES/>"


def test_generate_stats_html_lists_all_entity_counts():
    db = Database(
        brands=[{"id": "b1"}, {"id": "b2"}],
        materials=[{"id": "m1"}],
        filaments=[{"id": "f1"}, {"id": "f2"}, {"id": "f3"}],
        variants=[],
        sizes=[{"id": "s1"}],
        stores=[{"id": "st1"}, {"id": "st2"}, {"id": "st3"}, {"id": "st4"}],
    )

    html = generate_stats_html(db)

    assert html.startswith('<div class="stats">\n')
    assert html.endswith("\n</div>")
    for value, label in (
        (2, "Brands"),
        (1, "Materials"),
        (3, "Filaments"),
        (0, "Variants"),
        (1, "Sizes"),
        (4, "Stores"),
    ):
        assert (
            f'<div class="stat-value">{value}</div>\n    <div class="stat-label">{label}</div>'
            in html
        )
    assert html.count('<div class="stat">') == 6


def test_process_template_replaces_every_placeholder(tmp_path):
    db = Database(brands=[{"id": "b1"}])

    html = process_template(TEMPLATE, db, VERSION, GENERATED_AT, tmp_path)

    assert html.startswith(f"<title>{VERSION}</title><time>{GENERATED_AT}</time>")
    assert "<VERSION/>" not in html
    assert "<GENERATED_AT/>" not in html
    assert "<STATS/>" not in html
    assert "<OUTPUTFILES/>" not in html
    assert generate_stats_html(db) in html
    assert build_abstract_file_tree(db, tmp_path) in html


def test_export_html_writes_page_and_copies_stylesheets(tmp_path, capsys):
    templates_dir = tmp_path / "templates"
    templates_dir.mkdir()
    (templates_dir / "index.html").write_text(TEMPLATE, encoding="utf-8")
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "adwaita.css").write_text("body { color: black; }", encoding="utf-8")
    (config_dir / "theme.css").write_text("body { accent-color: blue; }", encoding="utf-8")
    output_dir = tmp_path / "out"
    db = Database(brands=[{"id": "b1"}])

    export_html(
        db,
        str(output_dir),
        VERSION,
        GENERATED_AT,
        templates_dir=str(templates_dir),
        config_dir=str(config_dir),
    )

    html = (output_dir / "index.html").read_text(encoding="utf-8")
    assert f"<title>{VERSION}</title>" in html
    assert generate_stats_html(db) in html
    assert (output_dir / "adwaita.css").read_text(encoding="utf-8") == "body { color: black; }"
    assert (output_dir / "theme.css").read_text(encoding="utf-8") == "body { accent-color: blue; }"
    output = capsys.readouterr().out
    assert f"Written: {output_dir / 'index.html'}" in output
    assert f"Written: {output_dir / 'adwaita.css'}" in output
    assert f"Written: {output_dir / 'theme.css'}" in output


def test_export_html_without_stylesheets_skips_them(tmp_path):
    templates_dir = tmp_path / "templates"
    templates_dir.mkdir()
    (templates_dir / "index.html").write_text(TEMPLATE, encoding="utf-8")
    output_dir = tmp_path / "out"

    export_html(
        Database(),
        str(output_dir),
        VERSION,
        GENERATED_AT,
        templates_dir=str(templates_dir),
        config_dir=str(tmp_path / "missing-config"),
    )

    assert (output_dir / "index.html").is_file()
    assert not (output_dir / "adwaita.css").exists()
    assert not (output_dir / "theme.css").exists()


def test_export_html_without_template_warns_and_skips(tmp_path, capsys):
    output_dir = tmp_path / "out"

    export_html(
        Database(),
        str(output_dir),
        VERSION,
        GENERATED_AT,
        templates_dir=str(tmp_path / "missing-templates"),
    )

    assert not (output_dir / "index.html").exists()
    assert "Warning: Template not found" in capsys.readouterr().out


def test_abstract_tree_includes_spoolman_only_when_output_has_it(tmp_path):
    db = Database()

    tree_without_output = build_abstract_file_tree(db)
    tree_with_empty_output = build_abstract_file_tree(db, tmp_path)
    assert "spoolman/filaments.json" in tree_without_output
    assert "spoolman/filaments.json" not in tree_with_empty_output

    spoolman_dir = tmp_path / "spoolman"
    spoolman_dir.mkdir()
    (spoolman_dir / "filaments.json").write_text("{}", encoding="utf-8")
    assert "spoolman/filaments.json" in build_abstract_file_tree(db, Path(tmp_path))
