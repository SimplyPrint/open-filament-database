"""Tests for the SVG badge exporter."""

from ofd.builder.exporters.badge_exporter import _render_badge, export_badges
from ofd.builder.models import Database


def make_db() -> Database:
    db = Database()
    db.brands = [{"id": "b1"}, {"id": "b2"}]
    db.filaments = [{"id": "f1"}, {"id": "f2"}, {"id": "f3"}]
    db.variants = [{"id": "v1"}]
    return db


def test_render_badge_uses_named_color_and_computed_widths():
    svg = _render_badge("brands", "42", "blue")
    assert '<svg xmlns="http://www.w3.org/2000/svg"' in svg
    assert 'height="20"' in svg
    assert 'fill="#007ec6"' in svg
    assert ">brands<" in svg
    assert ">42<" in svg
    # label: 6 * 6.8 + 2 * 10 = 60.8, value: 2 * 6.8 + 20 = 33.6, total 94.4
    assert 'width="94.4"' in svg


def test_render_badge_accepts_hex_color_and_escapes_xml():
    svg = _render_badge("A & <B>", "x > y", "#123456")
    assert 'fill="#123456"' in svg
    assert "A &amp; &lt;B&gt;" in svg
    assert "x &gt; y" in svg


def test_render_badge_centers_single_character_text():
    svg = _render_badge("a", "b", "green")
    # each half is 1 * 6.8 + 20 = 26.8, total 53.6
    assert 'width="53.6"' in svg
    assert 'x="13.4"' in svg
    assert 'x="40.2"' in svg
    assert 'fill="#3c1"' in svg


def test_export_badges_writes_one_svg_per_entity_type(tmp_path, capsys):
    export_badges(make_db(), str(tmp_path))

    badges_dir = tmp_path / "api" / "v1" / "badges"
    assert sorted(p.name for p in badges_dir.iterdir()) == [
        "brands.svg",
        "filaments.svg",
        "stores.svg",
        "variants.svg",
    ]
    assert ">2<" in (badges_dir / "brands.svg").read_text()
    assert ">3<" in (badges_dir / "filaments.svg").read_text()
    assert ">1<" in (badges_dir / "variants.svg").read_text()
    assert ">0<" in (badges_dir / "stores.svg").read_text()
    assert "Written: 4 badge SVGs" in capsys.readouterr().out


def test_export_badges_handles_empty_database(tmp_path):
    export_badges(Database(), str(tmp_path))

    badges_dir = tmp_path / "api" / "v1" / "badges"
    for name in ("brands", "filaments", "variants", "stores"):
        assert ">0<" in (badges_dir / f"{name}.svg").read_text()
