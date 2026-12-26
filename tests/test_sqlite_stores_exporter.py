"""Tests for the stores-only SQLite exporter (ofd/builder/exporters/sqlite_stores_exporter.py)."""

import lzma
import sqlite3
from contextlib import closing

from ofd.builder.attribution import attribution_meta_rows
from ofd.builder.exporters.sqlite_stores_exporter import export_sqlite_stores
from ofd.builder.models import Database

VERSION = "2026.1.1"
GENERATED_AT = "2026-01-01T00:00:00Z"


def test_export_sqlite_stores_writes_database_and_compressed_copy(tmp_path, capsys):
    db = Database(
        stores=[
            {
                "id": "st1",
                "uuid": "11111111-1111-4111-8111-111111111111",
                "name": "Shop One",
                "slug": "shop-one",
                "storefront_url": "https://shop.example",
                "logo": "shop.png",
                "directory_name": "shop",
                "ships_from": ["AT"],
                "ships_to": ["AT", "DE"],
            },
            {
                "id": "st2",
                "uuid": None,
                "name": "Grün Shop",
                "slug": "gruen-shop",
                "storefront_url": "",
                "logo": "",
                "directory_name": "gruen",
                "ships_from": [],
                "ships_to": [],
            },
        ]
    )

    export_sqlite_stores(db, str(tmp_path), VERSION, GENERATED_AT)

    db_path = tmp_path / "sqlite" / "stores.db"
    xz_path = tmp_path / "sqlite" / "stores.db.xz"
    assert db_path.is_file()
    assert xz_path.is_file()
    with lzma.open(xz_path, "rb") as f:
        assert f.read() == db_path.read_bytes()

    with closing(sqlite3.connect(db_path)) as conn:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
        stores = conn.execute(
            "SELECT id, uuid, name, slug, storefront_url, logo_name, ships_from, ships_to "
            "FROM store ORDER BY id"
        ).fetchall()
        view = conn.execute(
            "SELECT id, name, ships_from, ships_to FROM v_store_shipping ORDER BY id"
        ).fetchall()

    assert meta["version"] == VERSION
    assert meta["generated_at"] == GENERATED_AT
    assert meta["store_count"] == "2"
    for key, value in attribution_meta_rows():
        assert meta[key] == value
    assert stores == [
        (
            "st1",
            "11111111-1111-4111-8111-111111111111",
            "Shop One",
            "shop-one",
            "https://shop.example",
            "shop.png",
            '["AT"]',
            '["AT", "DE"]',
        ),
        ("st2", None, "Grün Shop", "gruen-shop", "", "", "[]", "[]"),
    ]
    assert view == [
        ("st1", "Shop One", '["AT"]', '["AT", "DE"]'),
        ("st2", "Grün Shop", "[]", "[]"),
    ]
    output = capsys.readouterr().out
    assert f"  Written: {db_path} (2 stores)" in output
    assert f"  Written: {xz_path}" in output


def test_export_sqlite_stores_overwrites_existing_database(tmp_path):
    export_sqlite_stores(
        Database(
            stores=[
                {
                    "id": "old",
                    "name": "Old",
                    "slug": "old",
                    "storefront_url": "",
                    "logo": "",
                    "directory_name": "old",
                    "ships_from": [],
                    "ships_to": [],
                }
            ]
        ),
        str(tmp_path),
        VERSION,
        GENERATED_AT,
    )
    export_sqlite_stores(Database(), str(tmp_path), VERSION, GENERATED_AT)

    db_path = tmp_path / "sqlite" / "stores.db"
    with closing(sqlite3.connect(db_path)) as conn:
        meta = dict(conn.execute("SELECT key, value FROM meta"))
        assert meta["store_count"] == "0"
        assert conn.execute("SELECT COUNT(*) FROM store").fetchone() == (0,)
    with lzma.open(tmp_path / "sqlite" / "stores.db.xz", "rb") as f:
        assert f.read() == db_path.read_bytes()
