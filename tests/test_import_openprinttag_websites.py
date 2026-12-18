"""The OpenPrintTag importer and the optional brand ``website``.

A brand without a website had it removed on purpose (a dead or hijacked domain), so a
re-import must not rediscover one for it, and must never write ``"website": ""``.
"""

import json
from pathlib import Path

from ofd.scripts.import_openprinttag import ImportOpenPrintTagScript


def _script(tmp_path: Path, domain: str | None) -> ImportOpenPrintTagScript:
    (tmp_path / "data").mkdir()
    script = ImportOpenPrintTagScript(project_root=tmp_path)
    script.brandfetch_client_id = "test"
    script._discover_domain = lambda _name: domain
    script._download_logo = lambda _domain, _brand_dir: None
    return script


def _import(script: ImportOpenPrintTagScript, slug: str) -> dict:
    script._process_brand(
        slug, {"name": slug.title()}, [], {}, skip_brandfetch=False, dry_run=False
    )
    return json.loads((script.data_dir / slug / "brand.json").read_text(encoding="utf-8"))


def test_new_brand_gets_a_discovered_website(tmp_path):
    # _discover_domain returns a full URL already; store it as is, never re-prefixed.
    brand = _import(_script(tmp_path, "https://acme.com"), "acme")
    assert brand["website"] == "https://acme.com"


def test_existing_brand_without_website_is_not_rediscovered(tmp_path):
    script = _script(tmp_path, "https://hijacked.com")
    brand_dir = script.data_dir / "acme"
    brand_dir.mkdir()
    (brand_dir / "brand.json").write_text(
        json.dumps({"id": "acme", "name": "Acme", "logo": "logo.png", "origin": "US"}),
        encoding="utf-8",
    )
    brand = _import(script, "acme")
    assert "website" not in brand


def test_no_empty_website_is_written(tmp_path):
    brand = _import(_script(tmp_path, None), "acme")
    assert "website" not in brand


def test_unreadable_brand_json_is_skipped_not_overwritten(tmp_path):
    script = _script(tmp_path, "https://hijacked.com")
    brand_json = script.data_dir / "acme" / "brand.json"
    brand_json.parent.mkdir()
    brand_json.write_text('{"id": "acme",}', encoding="utf-8")
    script._process_brand("acme", {"name": "Acme"}, [], {}, skip_brandfetch=False, dry_run=False)
    assert brand_json.read_text(encoding="utf-8") == '{"id": "acme",}'
    assert script.report.brands_skipped == 1


def test_output_dir_import_does_not_rediscover_a_known_brand(tmp_path):
    script = _script(tmp_path, "https://hijacked.com")
    (script.data_dir / "acme").mkdir()
    (script.data_dir / "acme" / "brand.json").write_text(
        json.dumps({"id": "acme", "name": "Acme", "logo": "logo.png", "origin": "US"}),
        encoding="utf-8",
    )
    script.output_dir = tmp_path / "out"
    script.merge_mode = False
    script._process_brand("acme", {"name": "Acme"}, [], {}, skip_brandfetch=False, dry_run=False)
    brand = json.loads((tmp_path / "out" / "acme" / "brand.json").read_text(encoding="utf-8"))
    assert "website" not in brand
    assert script.report.missing_websites == []
