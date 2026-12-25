"""Tests for the HTML directory listing exporter."""

from pathlib import Path

from ofd.builder.exporters.directory_listing_exporter import (
    export_directory_listings,
    generate_listing_html,
)

TEMPLATE = (
    "<title><PATH/></title>"
    '<link href="<ADWAITA_PATH/>"><link href="<CSS_PATH/>">'
    '<a href="<ROOT_PATH/>">home</a><LISTING/>'
)


def write_template(directory: Path) -> Path:
    directory.mkdir()
    (directory / "directory_listing.html").write_text(TEMPLATE)
    return directory


def test_listing_puts_directories_first_sorted_case_insensitively(tmp_path):
    (tmp_path / "b.txt").write_text("b")
    (tmp_path / "A.txt").write_text("a")
    (tmp_path / "Zebra").mkdir()
    (tmp_path / "alpha").mkdir()
    (tmp_path / "index.html").write_text("existing")

    html = generate_listing_html(tmp_path, tmp_path)

    assert html == "\n".join(
        [
            "<ul>",
            '<li><span class="dir"><a href="alpha/">alpha/</a></span></li>',
            '<li><span class="dir"><a href="Zebra/">Zebra/</a></span></li>',
            '<li><span class="file"><a href="A.txt">A.txt</a></span></li>',
            '<li><span class="file"><a href="b.txt">b.txt</a></span></li>',
            "</ul>",
        ]
    )


def test_subdirectory_listing_links_to_parent(tmp_path):
    sub = tmp_path / "brands"
    sub.mkdir()
    (sub / "bambu").mkdir()

    html = generate_listing_html(sub, tmp_path)

    assert html.splitlines() == [
        "<ul>",
        '<li><span class="dir"><a href="../">..</a></span></li>',
        '<li><span class="dir"><a href="bambu/">bambu/</a></span></li>',
        "</ul>",
    ]


def test_export_fills_template_for_directories_without_index(tmp_path, capsys):
    out = tmp_path / "out"
    (out / "brands" / "bambu").mkdir(parents=True)
    (out / "brands" / "bambu" / "f.json").write_text("{}")
    (out / "stores").mkdir()
    (out / "stores" / "s.json").write_text("{}")
    (out / "index.html").write_text("root index")
    (out / "stores" / "index.html").write_text("keep me")
    templates = write_template(tmp_path / "templates")

    export_directory_listings(str(out), str(templates))

    # Existing index.html files are left alone; only subdirectories are walked,
    # so the output root's own index.html is never touched either.
    assert (out / "index.html").read_text() == "root index"
    assert (out / "stores" / "index.html").read_text() == "keep me"

    brands_html = (out / "brands" / "index.html").read_text()
    assert "<title>/brands</title>" in brands_html
    assert 'href="../adwaita.css"' in brands_html
    assert 'href="../theme.css"' in brands_html
    assert '<a href="../">home</a>' in brands_html
    assert '<a href="../">..</a>' in brands_html
    assert '<a href="bambu/">bambu/</a>' in brands_html

    nested_html = (out / "brands" / "bambu" / "index.html").read_text()
    assert "<title>/brands/bambu</title>" in nested_html
    assert 'href="../../adwaita.css"' in nested_html
    assert 'href="../../theme.css"' in nested_html
    assert '<a href="../../">home</a>' in nested_html
    assert '<a href="f.json">f.json</a>' in nested_html

    assert "Written: 2 directory listing pages" in capsys.readouterr().out


def test_missing_template_warns_and_writes_nothing(tmp_path, capsys):
    out = tmp_path / "out"
    (out / "brands").mkdir(parents=True)

    export_directory_listings(str(out), str(tmp_path / "missing"))

    assert not (out / "brands" / "index.html").exists()
    assert "Directory listing template not found" in capsys.readouterr().out


def test_default_template_is_used_when_no_templates_dir_given(tmp_path):
    out = tmp_path / "out"
    (out / "api").mkdir(parents=True)

    export_directory_listings(str(out))

    html = (out / "api" / "index.html").read_text()
    assert "Index of /api" in html
    assert 'href="../adwaita.css"' in html
    assert '<a href="../">Home</a>' in html
