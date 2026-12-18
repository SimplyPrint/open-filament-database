"""Tests for GTINs from a brand's own Shopify shop (ofd/enrich/shop.py).

The shop is a dict of URL -> JSON served by a fake fetcher, so each case states what
the shop says and checks which spool, if any, gets the barcode.
"""

import json

from ofd.enrich import shop
from ofd.enrich.verify import Download, Fetcher

SHOP = "https://acme.example"


def gtin(body: str) -> str:
    """``body`` with its GS1 check digit."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return body + str((10 - total % 10) % 10)


BLACK, WHITE, GREY, OTHER = (gtin(f"694000000000{n}") for n in range(4))


class FakeShop(Fetcher):
    def __init__(self, pages: dict[str, object], fail_once=()):
        super().__init__()
        self.pages = {u: json.dumps(p, separators=(",", ":")) for u, p in pages.items()}
        self.fail_once = set(fail_once)

    def _download(self, url):
        if url in self.fail_once:
            self.fail_once.discard(url)
            return Download(False, error="HTTP 429")
        if url not in self.pages:
            return Download(False, error="HTTP 404")
        return Download(True, self.pages[url].encode(), "application/json", "utf-8", url)


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def tree(tmp_path, sizes=None, colours=("Black", "White", "Grey"), filament="PLA Basic"):
    write(
        tmp_path / "data/acme/brand.json",
        {"id": "acme", "name": "Acme", "website": "https://acme.example"},
    )
    write(tmp_path / "data/acme/PLA/material.json", {"material": "PLA"})
    write(tmp_path / "data/acme/PLA/basic/filament.json", {"id": "basic", "name": filament})
    for colour in colours:
        folder = colour.lower()
        write(
            tmp_path / f"data/acme/PLA/basic/{folder}/variant.json",
            {"id": folder, "name": colour, "color_hex": "#000000"},
        )
        write(
            tmp_path / f"data/acme/PLA/basic/{folder}/sizes.json",
            (sizes or {}).get(colour, [{"filament_weight": 1000, "diameter": 1.75}]),
        )
    return tmp_path


def variant(vid, options, barcode):
    return {"id": vid, "options": options, "public_title": " / ".join(options), "barcode": barcode}


def product(handle, title, variants):
    # Shopify writes a variant's "name" before its "barcode".
    variants = [{"name": f"{title} - {v['public_title']}", **v} for v in variants]
    return {"id": 1, "handle": handle, "title": title, "variants": variants}


def serve(*products, fail_once=()):
    pages = {f"{SHOP}/products.json?limit=250&page=1": {"products": list(products)}}
    pages[f"{SHOP}/products.json?limit=250&page=2"] = {"products": []}
    for p in products:
        pages[f"{SHOP}/products/{p['handle']}.js"] = p
    return FakeShop(pages, fail_once)


def run(root, fetcher, **kw):
    shop.PAUSE_S = 0
    shop.RETRY_WAITS_S = (0,)
    return shop.harvest(root, "acme", SHOP, fetcher=fetcher, **kw)


def sizes(root, colour):
    return json.loads((root / f"data/acme/PLA/basic/{colour}/sizes.json").read_text())


def test_a_name_match_writes_the_gtin_with_a_quote_from_the_shop(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(
        product("pla-basic", "Acme PLA Basic Filament", [variant(11, ["Black", "1kg"], BLACK)])
    )
    report = run(root, fetcher)
    assert sizes(root, "black")[0]["gtin"] == BLACK
    [e] = report["applied"]
    assert e["source_url"] == f"{SHOP}/products/pla-basic.js"
    assert e["source_quote"].startswith('"name":"Acme PLA Basic Filament - Black / 1kg"')
    assert e["source_quote"].endswith(f'"barcode":"{BLACK}"')


def test_a_purchase_link_to_the_variant_settles_the_spool(tmp_path):
    link = {"store_id": "acme", "url": f"{SHOP}/products/whatever?variant=77"}
    root = tree(tmp_path, {"White": [{"filament_weight": 1000, "purchase_links": [link]}]})
    # The title names no filament and the option no colour: only the link matches.
    fetcher = serve(product("bundle", "Spring Sale", [variant(77, ["Option A"], WHITE)]))
    run(root, fetcher)
    assert sizes(root, "white")[0]["gtin"] == WHITE


def test_a_title_with_words_the_filament_lacks_is_not_matched(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(
        product("pla-basic-matte", "Acme PLA Basic Matte", [variant(1, ["Black", "1kg"], BLACK)])
    )
    report = run(root, fetcher)
    assert "gtin" not in sizes(root, "black")[0]
    assert report["unmatched"][0]["reason"] == "no filament of this brand matches the title"


def test_colour_labels_with_extras_match_one_colour(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(
        product(
            "pla-basic",
            "Acme PLA Basic",
            [
                variant(1, ["Grey (#969393)", "1kg"], GREY),
                variant(2, ["PLA Basic White", "1kg"], WHITE),
            ],
        )
    )
    run(root, fetcher)
    assert sizes(root, "grey")[0]["gtin"] == GREY
    assert sizes(root, "white")[0]["gtin"] == WHITE


def test_weight_diameter_and_refill_must_pick_one_spool(tmp_path):
    root = tree(
        tmp_path,
        {
            "Black": [
                {"filament_weight": 1000, "diameter": 1.75},
                {"filament_weight": 1000, "diameter": 1.75, "container_material": "refill"},
            ]
        },
    )
    fetcher = serve(
        product("pla-basic", "Acme PLA Basic", [variant(1, ["Black", "Refill", "1kg"], BLACK)])
    )
    run(root, fetcher)
    black = sizes(root, "black")
    assert "gtin" not in black[0] and black[1]["gtin"] == BLACK


def test_a_barcode_on_different_variants_is_dropped_but_regions_are_one_variant(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(
        product(
            "pla-basic",
            "Acme PLA Basic",
            [
                variant(1, ["Ship to USA", "Black", "1kg"], BLACK),
                variant(2, ["Ship to Europe", "Black", "1kg"], BLACK),
                variant(3, ["White", "1kg"], WHITE),
                variant(4, ["Grey", "1kg"], WHITE),
            ],
        )
    )
    report = run(root, fetcher)
    assert sizes(root, "black")[0]["gtin"] == BLACK
    assert "gtin" not in sizes(root, "white")[0] and "gtin" not in sizes(root, "grey")[0]
    assert {r["reason"] for r in report["rejected"]} == {
        "the shop gives this barcode to 2 different variants"
    }


def test_a_spool_with_two_barcodes_gets_a_row_per_barcode_current_first(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(
        product(
            "pla-basic",
            "Acme PLA Basic",
            [
                variant(1, ["Black", "Old Packaging", "1kg"], BLACK),
                variant(2, ["Black", "New Packaging", "1kg"], OTHER),
            ],
        )
    )
    report = run(root, fetcher)
    black = sizes(root, "black")
    assert [r["gtin"] for r in black] == [OTHER, BLACK]
    assert [e["pointer"] for e in report["added_rows"]] == ["/1/gtin"]


def test_a_spool_with_a_barcode_per_region_gets_a_row_per_region(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(
        product(
            "pla-basic",
            "Acme PLA Basic",
            [
                variant(1, ["Ship to USA", "Black", "1kg"], OTHER),
                variant(2, ["Ship to Europe", "Black", "1kg"], BLACK),
            ],
        )
    )
    run(root, fetcher)
    assert [r["gtin"] for r in sizes(root, "black")] == [OTHER, BLACK]


def test_existing_gtins_are_confirmed_or_left_alone(tmp_path):
    root = tree(
        tmp_path,
        {
            "Black": [{"filament_weight": 1000, "diameter": 1.75, "gtin": BLACK}],
            "White": [{"filament_weight": 1000, "diameter": 1.75, "gtin": OTHER}],
            "Grey": [{"filament_weight": 1000}],
        },
    )
    fetcher = serve(
        product(
            "pla-basic",
            "Acme PLA Basic",
            [
                variant(1, ["Black", "1kg"], BLACK),
                variant(2, ["White", "1kg"], WHITE),
                variant(3, ["Grey", "1kg"], OTHER),  # OFD has it on White already
            ],
        )
    )
    report = run(root, fetcher)
    assert [c["spool"] for c in report["confirmed"]] == ["data/acme/PLA/basic/black/sizes.json#/0"]
    # White's shop barcode is another one for that spool: a row of its own.
    assert [r["gtin"] for r in sizes(root, "white")] == [OTHER, WHITE]
    assert "gtin" not in sizes(root, "grey")[0]
    assert [c["reason"].split(" on ")[0] for c in report["conflicts"]] == ["OFD already has it"]


def test_rows_that_differ_by_barcode_are_one_spool(tmp_path):
    root = tree(
        tmp_path,
        {
            "Black": [
                {"filament_weight": 1000, "gtin": BLACK},
                {"filament_weight": 1000},
                {"filament_weight": 1000, "container_material": "refill"},
            ]
        },
    )
    fetcher = serve(
        product(
            "pla-basic",
            "Acme PLA Basic",
            [
                variant(1, ["Ship to USA", "Black", "1kg"], BLACK),
                variant(2, ["Ship to Europe", "Black", "1kg"], OTHER),
            ],
        )
    )
    report = run(root, fetcher)
    black = sizes(root, "black")
    assert len(black) == 3 and black[1]["gtin"] == OTHER and "gtin" not in black[2]
    assert len(report["confirmed"]) == 1 and not report["added_rows"]


def test_a_new_row_copies_the_spool_but_not_its_identity(tmp_path):
    link = {"store_id": "acme", "url": f"{SHOP}/products/pla-basic?variant=1"}
    spool = {
        "uuid": "5a38d62a-760e-49af-9abc-7070662400f1",
        "filament_weight": 1000,
        "diameter": 1.75,
        "empty_spool_weight": 250,
        "gtin": OTHER,
        "article_number": "35702",
        "purchase_links": [link],
    }
    root = tree(tmp_path, {"Black": [spool]})
    fetcher = serve(product("pla-basic", "Acme PLA Basic", [variant(2, ["Black", "1kg"], BLACK)]))
    run(root, fetcher)
    assert sizes(root, "black")[1] == {
        "filament_weight": 1000,
        "diameter": 1.75,
        "empty_spool_weight": 250,
        "gtin": BLACK,
    }


def test_an_invalid_check_digit_is_rejected(tmp_path):
    root = tree(tmp_path)
    bad = BLACK[:-1] + str((int(BLACK[-1]) + 1) % 10)
    fetcher = serve(product("pla-basic", "Acme PLA Basic", [variant(1, ["Black", "1kg"], bad)]))
    report = run(root, fetcher)
    assert "gtin" not in sizes(root, "black")[0]
    assert report["rejected"][0]["reason"] == "not a valid GTIN (check digit)"


def test_one_run_takes_a_prs_worth_of_products(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(
        product("a-black", "Acme PLA Basic", [variant(1, ["Black", "1kg"], BLACK)]),
        product("b-white", "Acme PLA Basic", [variant(2, ["White", "1kg"], WHITE)]),
    )
    report = run(root, fetcher, max_products=1)
    assert len(report["applied"]) == 1
    assert report["remaining_products"] == ["b-white"]


def test_a_failed_request_is_retried_and_a_lost_product_is_counted(tmp_path):
    root = tree(tmp_path)
    url = f"{SHOP}/products/pla-basic.js"
    fetcher = serve(
        product("pla-basic", "Acme PLA Basic", [variant(1, ["Black", "1kg"], BLACK)]),
        fail_once=[url],
    )
    assert run(root, fetcher)["failed_products"] == 0
    assert sizes(root, "black")[0]["gtin"] == BLACK

    gone = serve(product("pla-basic", "Acme PLA Basic", [variant(1, ["White", "1kg"], WHITE)]))
    del gone.pages[url]
    assert run(root, gone)["failed_products"] == 1


def test_dry_run_writes_nothing_and_the_pr_body_lists_sources(tmp_path):
    root = tree(tmp_path)
    fetcher = serve(product("pla-basic", "Acme PLA Basic", [variant(1, ["Black", "1kg"], BLACK)]))
    report = run(root, fetcher, write=False)
    assert "gtin" not in sizes(root, "black")[0]
    body = shop.pr_body(report)
    assert f"- {SHOP}/products/pla-basic.js" in body
    assert BLACK in body
