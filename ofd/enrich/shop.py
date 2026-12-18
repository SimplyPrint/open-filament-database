"""
GTINs from a brand's own Shopify shop.

Shopify's product endpoint (``/products/<handle>.js``) carries each variant's
``barcode``, which the storefront page only has inside a script. That endpoint is the
brand's data on the brand's site, so it is a primary source, and a quote from it
(``"name":"<product> - <colour> / 1kg"`` … ``"barcode":"<gtin>"``) names the filament,
the colour and the value, which is what the GTIN proof (ofd.automerge.proof) asks for.

A shop variant reaches an OFD spool in one of two ways, and only these:

- **link**: the spool already links to that variant (``?variant=<id>`` on this shop);
- **name**: the product title names exactly one of the brand's filaments with no words
  left over, one option is exactly one of its colours, and weight, diameter and refill
  pick exactly one spool.

A spool in OFD has one GTIN per row. When the shop sells the same spool under several
barcodes (one per region, old and new packaging), each one is its own row with the same
weight, diameter and refill: a new barcode fills a matching row that has none, the
current one first, and otherwise is appended as a copy of the spool's row (spool
details only; no uuid, article number or purchase links).

Anything else is reported, never written: an ambiguous match, a barcode the shop gives
to more than one variant (some shops reuse one per product), a failed check digit and a
GTIN OFD already has on another spool.
"""

import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from ofd.automerge.proof import Leaf, context_for, verify_proof
from ofd.enrich.gaps import Gap
from ofd.enrich.run import _write, apply
from ofd.enrich.verify import Fetcher, gtin_valid, site_name, verify
from ofd.review.gitdata import TreeReader
from ofd.review.suggest import SCHEMAS_DIR, schema_errors
from ofd.scripts.style_data import build_key_order_map

# A PR's sources are fetched for the AI review, which reads at most this many
# (ofd.review.sources.MAX_SOURCES); one product is one source.
DEFAULT_MAX_PRODUCTS = 15
MAX_PAGES = 40
# Words a product title may carry besides the filament's own name.
FILLER = {
    "filament", "filaments", "3d", "printer", "printers", "printing", "print", "spool",
    "spools", "refill", "refills", "mm", "kg", "g", "for", "with", "and", "the", "new",
    "of", "in", "x", "pack", "roll", "premium", "1kg", "1 75mm", "175mm", "285mm",
}  # fmt: skip
_TRADEMARKS = re.compile(r"[™®©]")
_WEIGHT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|g)\b", re.I)
_DIAMETER = re.compile(r"\b(1[.,]75|2[.,]85|3[.,]00?)\s*mm\b", re.I)
# What an appended row leaves out of the row it copies: identity and per-code facts.
NOT_COPIED = {
    "uuid", "moved_from", "gtin", "ean", "article_number", "barcode_identifier",
    "qr_identifier", "nfc_identifier", "purchase_links", "discontinued",
}  # fmt: skip
# A variant the shop marks as the superseded version of a spool.
_OLD = re.compile(r"\b(?:old|legacy|previous|former)\b", re.I)
# Options that only say where a variant ships; the same spool is listed once per region.
_REGION = re.compile(
    r"\bship(?:s|ping)?\b|\bwarehouse\b|\b(?:eu|us|usa|uk|au|ca|cn|de|jp)\b|europe|america|"
    r"china|\bsar\b|\bothers?\b|countr|region",
    re.I,
)


def words(text: str) -> list[str]:
    text = _TRADEMARKS.sub("", text or "").lower().replace("&", " and ").replace("+", " plus ")
    return re.findall(r"[a-z0-9]+", text)


def phrase(text: str) -> str:
    return " ".join(words(text))


@dataclass
class Spool:
    path: str  # repo-relative sizes.json
    index: int
    filament: str  # repo-relative filament folder
    colour: str  # variant name
    weight: float
    diameter: float
    refill: bool
    container: str | None
    gtin: str | None
    variant_links: dict = field(default_factory=dict)  # (site, shopify variant id) -> True


@dataclass
class Filament:
    folder: str
    name: str
    material: str
    colours: dict = field(default_factory=dict)  # phrase(colour name) -> [Spool]


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _is_refill(size: dict) -> bool:
    return size.get("container_material") == "refill" or bool(size.get("spool_refill"))


def _key(s: "Spool") -> tuple:
    """Rows with the same key are the same spool, one row per barcode."""
    return (s.path, round(s.weight), s.diameter, s.refill)


def brand_spools(root: Path, brand: str) -> list[Filament]:
    filaments = []
    for filament_file in sorted((root / "data" / brand).glob("*/*/filament.json")):
        doc = _load(filament_file) or {}
        folder = str(filament_file.parent.relative_to(root))
        fil = Filament(folder, doc.get("name", filament_file.parent.name), filament_file.parts[-3])
        for sizes_file in sorted(filament_file.parent.glob("*/sizes.json")):
            variant = _load(sizes_file.parent / "variant.json") or {}
            sizes = _load(sizes_file)
            if not isinstance(sizes, list):
                continue
            name = variant.get("name", sizes_file.parent.name)
            for index, size in enumerate(sizes):
                if not isinstance(size, dict):
                    continue
                spool = Spool(
                    str(sizes_file.relative_to(root)),
                    index,
                    folder,
                    name,
                    float(size.get("filament_weight") or 1000),
                    float(size.get("diameter") or 1.75),
                    _is_refill(size),
                    size.get("container_material") or None,
                    str(size.get("gtin") or size.get("ean") or "") or None,
                )
                for link in size.get("purchase_links") or []:
                    url = str(link.get("url", ""))
                    for vid in parse_qs(urlsplit(url).query).get("variant", []):
                        spool.variant_links[(site_name(_host(url)), vid)] = True
                fil.colours.setdefault(phrase(name), []).append(spool)
        filaments.append(fil)
    return filaments


def known_gtins(root: Path) -> dict[str, str]:
    """GTIN (as GTIN-14) -> ``path#/index`` for every spool in the database."""
    out = {}
    for sizes_file in (root / "data").glob("*/*/*/*/sizes.json"):
        sizes = _load(sizes_file)
        for index, size in enumerate(sizes if isinstance(sizes, list) else []):
            code = str((size or {}).get("gtin") or (size or {}).get("ean") or "")
            if code:
                out[code.zfill(14)] = f"{sizes_file.relative_to(root)}#/{index}"
    return out


def _host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


# --- shop -----------------------------------------------------------------------


# Shops answer a burst with 429s; one request at this pace, retried with backoff.
PAUSE_S = 0.3
RETRY_WAITS_S = (2, 5, 15)


def fetch(fetcher: Fetcher, url: str):
    got = fetcher.download(url)
    for wait in RETRY_WAITS_S:
        if got.ok:
            break
        time.sleep(wait)
        fetcher.forget(url)
        got = fetcher.download(url)
    time.sleep(PAUSE_S)
    return got


def _get_json(fetcher: Fetcher, url: str):
    got = fetch(fetcher, url)
    if not got.ok:
        return None, got.error
    try:
        return json.loads(got.text()), None
    except ValueError:
        return None, "not JSON (not a Shopify shop?)"


def shop_products(fetcher: Fetcher, shop: str) -> tuple[list[dict], str | None]:
    products = []
    for page in range(1, MAX_PAGES + 1):
        data, error = _get_json(fetcher, f"{shop}/products.json?limit=250&page={page}")
        if data is None:
            return products, error
        batch = data.get("products") or []
        if not batch:
            break
        products += batch
    return products, None


def match_filament(title: str, brand_words: set[str], filaments: list[Filament]):
    """The one filament the title names, with nothing left over, or (None, why)."""
    title_words = set(words(title))
    best: list[Filament] = []
    best_len = 0
    for fil in filaments:
        name = set(words(fil.name))
        if not name or not name <= title_words:
            continue
        leftover = title_words - name - brand_words - set(words(fil.material)) - FILLER
        if any(not re.search(r"\d", w) for w in leftover):
            continue
        if len(name) > best_len:
            best, best_len = [fil], len(name)
        elif len(name) == best_len:
            best.append(fil)
    if len(best) == 1:
        return best[0], None
    if not best:
        return None, "no filament of this brand matches the title"
    return None, "title matches several filaments: " + ", ".join(f.name for f in best)


def _variant_spec(product_title: str, variant: dict) -> tuple[float | None, float, bool]:
    text = " ".join(
        [product_title, variant.get("public_title") or "", *(variant.get("options") or [])]
    )
    weight = None
    found = _WEIGHT.findall(variant.get("public_title") or "") or _WEIGHT.findall(text)
    if found:
        number, unit = found[0]
        weight = float(number.replace(",", ".")) * (1000 if unit.lower() == "kg" else 1)
    diameter = _DIAMETER.findall(text)
    return (
        weight,
        float(diameter[0].replace(",", ".")) if diameter else 1.75,
        "refill" in text.lower(),
    )


def _options(variant: dict) -> list[str]:
    """The variant's options, without the ones that only say where it ships."""
    return [o for o in variant.get("options") or [] if not _REGION.search(o or "")]


def _colour_forms(option: str, fil: Filament) -> list[str]:
    """``option`` as a colour, strictest first: as written, without "(#969393)" or
    " - 95A", then without the filament's own words ("Twinkling Black" on PLA Twinkling)."""
    plain = phrase(re.split(r"\s+-\s+", re.sub(r"\([^)]*\)", " ", option))[0])
    own = set(words(fil.name)) | set(words(fil.material))
    bare = " ".join(w for w in plain.split() if w not in own)
    return [phrase(option), plain, bare]


def match_spool(fil: Filament, product_title: str, variant: dict):
    colours: list = []
    for strictness in range(3):
        found = {
            form
            for o in _options(variant)
            if (form := _colour_forms(o, fil)[strictness]) and form in fil.colours
        }
        if found:
            colours = [fil.colours[p] for p in found]
            break
    if len(colours) != 1:
        return (
            None,
            "no option is one of this filament's colours"
            if not colours
            else "several options are colours",
        )
    weight, diameter, refill = _variant_spec(product_title, variant)
    if weight is None:
        return None, "no weight in the variant or title"
    spools = [
        s
        for s in colours[0]
        if abs(s.weight - weight) < 1 and abs(s.diameter - diameter) < 0.01 and s.refill == refill
    ]
    keys = {_key(s) for s in spools}
    if len(keys) != 1 or len({s.container for s in spools}) != 1:
        return (
            None,
            f"{len(keys) if len(keys) != 1 else len(spools)} spools of {weight:g} g, "
            f"{diameter} mm{', refill' if refill else ''}",
        )
    return spools, None


def quote_for(raw: str, code: str) -> str | None:
    """``"name":"…"`` of the variant holding ``code``, then its barcode, from the raw JSON."""
    at = raw.find(f'"barcode":"{code}"')
    if at == -1:
        return None
    start = raw.rfind('"name":"', 0, at)
    end = raw.find('",', start + 8) + 1
    # The proof allows MAX_QUOTE_GAP (300) characters between the two parts, and a
    # barcode in between would mean the name is the previous variant's.
    if start == -1 or not 0 < end < at or at - end > 280 or '"barcode":' in raw[end:at]:
        return None
    return f'{raw[start:end]} … "barcode":"{code}"'


# --- run ------------------------------------------------------------------------


@dataclass
class Candidate:
    rows: list[Spool]  # the spool's rows in OFD, one per barcode it already has
    code: str
    how: str  # "link" or "name"
    product: str  # handle
    title: str
    variant_title: str


def harvest(
    root: Path,
    brand: str,
    shop: str,
    fetcher: Fetcher | None = None,
    max_products: int = DEFAULT_MAX_PRODUCTS,
    write: bool = True,
) -> dict:
    shop = shop.rstrip("/")
    if not shop.startswith("https://"):
        raise ValueError("--shop must be an https:// URL")
    brand_file = root / "data" / brand / "brand.json"
    if not brand_file.exists():
        raise ValueError(f"no brand folder data/{brand}")
    brand_doc = _load(brand_file) or {}
    fetcher = fetcher or Fetcher()
    report: dict = {
        "brand": brand,
        "shop": shop,
        "applied": [],
        "confirmed": [],
        "provable": 0,
        "conflicts": [],
        "rejected": [],
        "unmatched": [],
        "unverified": [],
        "added_rows": [],
        "remaining_products": [],
        "failed_products": 0,
        "error": None,
    }
    filaments = brand_spools(root, brand)
    by_link = {
        key: s
        for f in filaments
        for spools in f.colours.values()
        for s in spools
        for key in s.variant_links
    }
    same_spool: dict[tuple, list[Spool]] = {}
    for f in filaments:
        for spools in f.colours.values():
            for s in spools:
                same_spool.setdefault((_key(s), s.container), []).append(s)
    brand_words = set(words(brand_doc.get("name", brand))) | set(words(brand))
    shop_site = site_name(_host(shop))

    products, error = shop_products(fetcher, shop)
    if error and not products:
        report["error"] = f"{shop}/products.json: {error}"
        return report

    # What each barcode is on, to drop the ones the shop gives to different things
    # (another product, colour or size); one spool listed per region is one thing.
    uses: dict[str, set] = {}
    details: dict[str, tuple[dict, str]] = {}
    for product in products:
        fil, why = match_filament(product.get("title", ""), brand_words, filaments)
        linked = any(
            (shop_site, str(v.get("id"))) in by_link for v in product.get("variants") or []
        )
        if fil is None and not linked:
            report["unmatched"].append(
                {"product": product.get("handle"), "title": product.get("title"), "reason": why}
            )
            continue
        url = f"{shop}/products/{product['handle']}.js"
        got = fetch(fetcher, url)
        detail = None
        if got.ok:
            try:
                detail = json.loads(got.text())
            except ValueError:
                pass
        if not isinstance(detail, dict):
            report["failed_products"] += 1
            report["unmatched"].append(
                {
                    "product": product.get("handle"),
                    "title": product.get("title"),
                    "reason": f"{url} did not load",
                }
            )
            continue
        details[product["handle"]] = (detail, got.text())
        for v in detail.get("variants") or []:
            code = str(v.get("barcode") or "").strip()
            if code:
                thing = (product["handle"], tuple(sorted(phrase(o) for o in _options(v))))
                uses.setdefault(code, set()).add(thing)

    known = known_gtins(root)
    candidates: list[Candidate] = []
    for handle, (detail, _raw) in details.items():
        title = detail.get("title", "")
        fil, _ = match_filament(title, brand_words, filaments)
        for v in detail.get("variants") or []:
            code = str(v.get("barcode") or "").strip()
            label = {
                "product": handle,
                "variant": v.get("public_title") or v.get("title"),
                "gtin": code,
            }
            linked = by_link.get((shop_site, str(v.get("id"))))
            named, why = (
                match_spool(fil, title, v) if fil else (None, "title names no single filament")
            )
            if linked and named and linked not in named:
                report["conflicts"].append(
                    {
                        **label,
                        "reason": f"links to {linked.path}#/{linked.index}, name matches {named[0].path}#/{named[0].index}",
                    }
                )
                continue
            rows = same_spool[(_key(linked), linked.container)] if linked else named
            if not rows:
                if code:
                    report["unmatched"].append({**label, "reason": why})
                continue
            if not code:
                continue
            if not gtin_valid(code):
                report["rejected"].append({**label, "reason": "not a valid GTIN (check digit)"})
                continue
            if len(uses.get(code, ())) > 1:
                report["rejected"].append(
                    {
                        **label,
                        "reason": f"the shop gives this barcode to {len(uses[code])} different variants",
                    }
                )
                continue
            on = [r for r in rows if r.gtin and r.gtin.zfill(14) == code.zfill(14)]
            if on:
                report["confirmed"].append({**label, "spool": f"{on[0].path}#/{on[0].index}"})
                continue
            elsewhere = known.get(code.zfill(14))
            if elsewhere:
                report["conflicts"].append(
                    {
                        **label,
                        "spool": f"{rows[0].path}#/{rows[0].index}",
                        "reason": f"OFD already has it on {elsewhere}",
                    }
                )
                continue
            candidates.append(
                Candidate(rows, code, "link" if linked else "name", handle, title, label["variant"])
            )

    # Each new barcode fills a row of its spool that has none, the current one first
    # (else in shop order); the rest get a row of their own.
    by_spool: dict[tuple, list[Candidate]] = {}
    for c in candidates:
        group = by_spool.setdefault((c.rows[0].path, c.rows[0].index), [])
        if all(c.code != g.code for g in group):
            group.append(c)
    planned: list[tuple[Candidate, Spool | None]] = []  # (candidate, row to fill or None)
    for group in by_spool.values():
        group.sort(key=lambda c: bool(_OLD.search(c.variant_title or "")))
        empty = [r for r in group[0].rows if not r.gtin]
        planned += [(c, empty.pop(0) if empty else None) for c in group]

    # One PR's worth of products, the ones with the most barcodes first.
    counts: dict[str, int] = {}
    for c, _ in planned:
        counts[c.product] = counts.get(c.product, 0) + 1
    order = sorted(counts, key=lambda h: (-counts[h], h))
    chosen = set(order[:max_products])
    report["remaining_products"] = order[max_products:]

    base = TreeReader(root, "HEAD")
    stores = root / "stores"
    enrichments, gaps, appends = [], [], []
    next_index: dict[str, int] = {}
    for c, row in planned:
        if c.product not in chosen:
            continue
        url = f"{shop}/products/{c.product}.js"
        quote = quote_for(details[c.product][1], c.code)
        path = c.rows[0].path
        if row is None:
            if path not in next_index:
                next_index[path] = len(_load(root / path) or [])
            index = next_index[path]
        else:
            index = row.index
        pointer = f"/{index}/gtin"
        e = {
            "path": path,
            "pointer": pointer,
            "value": c.code,
            "source_url": url,
            "source_quote": quote or "",
            "source_type": "primary",
            "note": f"{c.how} match: {c.title} - {c.variant_title}",
        }
        reason = (
            verify(e, fetcher, stores) if quote else "no quote for the barcode in the shop's JSON"
        )
        if reason:
            report["unverified"].append({**e, "reason": reason})
            continue
        if row is None:
            # A whole new row is a new entry for review, not an automerge proof.
            next_index[path] += 1
            appends.append({**e, "copy_of": c.rows[0].index, "proof": "new row"})
            continue
        leaf = Leaf(path, pointer, "add", None, c.code, "sizes", "M")
        proof = {
            "path": path,
            "pointer": pointer,
            "value": c.code,
            "source_url": url,
            "quote": quote,
        }
        try:
            e["proof"] = (
                verify_proof(leaf, proof, fetcher, context_for(leaf, base), stores) or "provable"
            )
        except Exception as exc:  # the tree may be uncommitted; the proof is advisory here
            e["proof"] = f"not checked ({type(exc).__name__})"
        enrichments.append(e)
        gaps.append(Gap(path, f"/{index}", f"{row.colour} {row.weight:g} g", missing=["gtin"]))

    report["provable"] = sum(1 for e in enrichments if e.get("proof") == "provable")
    if write:
        apply_report = {"applied": [], "confirmed": [], "rejected": [], "derived": []}
        apply(root, enrichments, gaps, apply_report)
        report["applied"] = apply_report["applied"]
        report["rejected"] += apply_report["rejected"]
        report["added_rows"] = append_rows(root, appends, report)
    else:
        report["applied"] = enrichments
        report["added_rows"] = appends
    return report


def append_rows(root: Path, appends: list[dict], report: dict) -> list[dict]:
    """Append one row per barcode, each a copy of its spool's row with that GTIN."""
    key_order = build_key_order_map(SCHEMAS_DIR)
    added = []
    by_path: dict[str, list[dict]] = {}
    for e in appends:
        by_path.setdefault(e["path"], []).append(e)
    for path, items in by_path.items():
        file = root / path
        text = file.read_text(encoding="utf-8")
        doc = json.loads(text)
        baseline = schema_errors(doc, "sizes")
        changed = False
        for e in items:
            row = {k: v for k, v in doc[e["copy_of"]].items() if k not in NOT_COPIED}
            row["gtin"] = e["value"]
            candidate = [*doc, row]
            new_errors = schema_errors(candidate, "sizes") - baseline
            if new_errors:
                report["rejected"].append({**e, "reason": f"fails the schema: {min(new_errors)}"})
                continue
            e = {**e, "pointer": f"/{len(doc)}/gtin"}
            doc = candidate
            changed = True
            added.append(e)
        if changed:
            _write(file, text, doc, "sizes", key_order)
    return added


def pr_body(report: dict) -> str:
    applied, added = report["applied"], report["added_rows"]
    products = sorted({e["source_url"] for e in applied + added})

    def table(items: list[dict]) -> list[str]:
        return [
            "| Spool | GTIN | Quote |",
            "| :--- | :--- | :--- |",
            *[
                f"| `{e['path'].removeprefix('data/').removesuffix('/sizes.json')}` {e['pointer']} | {e['value']} | `{e['source_quote']}` |"
                for e in items
            ],
        ]

    lines = [
        f"## GTINs for {report['brand']} from its own shop",
        "",
        f"Barcodes read from {report['shop']} (Shopify's product JSON, the brand's own data) "
        "and matched to spools by an existing purchase link or by filament, colour, weight, "
        "diameter and refill, with nothing ambiguous written. Each value was re-fetched and "
        "found in its quote.",
        "",
        f"- **{len(applied)}** GTINs added to spools that had none, {report['provable']} of them passing the automerge proof",
        *(
            [
                f"- **{len(added)}** new spool rows for a spool's other barcodes (another region, "
                "older packaging): a copy of the spool's row with that GTIN"
            ]
            if added
            else []
        ),
        f"- {len(report['confirmed'])} already in OFD and confirmed by the shop",
        f"- {len(report['conflicts'])} conflicts and {len(report['rejected'])} rejected barcodes left out (listed below)",
        f"- {len(report['remaining_products'])} more products with barcodes, for the next PR",
        *(
            [f"- {report['failed_products']} products did not load and were skipped"]
            if report["failed_products"]
            else []
        ),
        "",
        "### Sources",
        "",
        *[f"- {u}" for u in products],
        "",
        "### Added",
        "",
        *table(applied),
        *(["", "### New rows", "", *table(added)] if added else []),
    ]
    left_out = report["conflicts"] + report["rejected"] + report["unverified"]
    if left_out:
        lines += ["", "### Left out", ""]
        lines += [
            f"- {x.get('product', x.get('path'))} {x.get('variant', '')} {x.get('gtin', x.get('value', ''))}: {x['reason']}"
            for x in left_out
        ]
    return "\n".join(lines) + "\n"
