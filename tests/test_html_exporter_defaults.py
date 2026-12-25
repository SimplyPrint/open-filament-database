"""Regression test for the HTML exporter's default template and stylesheet paths."""

from pathlib import Path

from ofd.builder.exporters.html_exporter import export_html, generate_stats_html
from ofd.builder.models import Database

ROOT = Path(__file__).resolve().parent.parent
VERSION = "2026.1.1"
GENERATED_AT = "2026-01-01T00:00:00Z"


def test_export_html_uses_default_template_and_config_locations(tmp_path, capsys):
    output_dir = tmp_path / "out"
    db = Database(brands=[{"id": "b1"}])

    export_html(db, str(output_dir), VERSION, GENERATED_AT)

    html = (output_dir / "index.html").read_text(encoding="utf-8")
    assert f"v{VERSION}" in html
    assert GENERATED_AT in html
    assert generate_stats_html(db) in html
    assert (output_dir / "adwaita.css").read_bytes() == (
        ROOT / "config" / "adwaita.css"
    ).read_bytes()
    assert (output_dir / "theme.css").read_bytes() == (ROOT / "config" / "theme.css").read_bytes()
    assert "Warning: Template not found" not in capsys.readouterr().out
