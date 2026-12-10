"""sizes_schema.json: no zero diameters, and purchase links must be full http(s) URLs.

The URL rule sits beside no `$ref`, so Draft-07 tools (which ignore `$ref` siblings)
enforce it as well as the 2020-12 validator CI uses.
"""

import json
from pathlib import Path

import pytest
from jsonschema import Draft7Validator, Draft202012Validator

SCHEMA = json.loads((Path(__file__).parent.parent / "schemas" / "sizes_schema.json").read_text())
VALIDATORS = [Draft7Validator(SCHEMA), Draft202012Validator(SCHEMA)]


def _sizes(diameter=1.75, url="https://store.example/pla"):
    return [
        {
            "filament_weight": 1000,
            "diameter": diameter,
            "purchase_links": [{"store_id": "store", "url": url}],
        }
    ]


@pytest.mark.parametrize("validator", VALIDATORS, ids=["draft7", "2020-12"])
@pytest.mark.parametrize(
    "url",
    ["https://store.example/pla", "http://shop.store.example:8080/p?id=1#red", "https://a.b"],
)
def test_valid_size_passes(validator, url):
    assert list(validator.iter_errors(_sizes(url=url))) == []


@pytest.mark.parametrize("validator", VALIDATORS, ids=["draft7", "2020-12"])
@pytest.mark.parametrize("diameter", [0, -1.75])
def test_diameter_must_be_positive(validator, diameter):
    assert list(validator.iter_errors(_sizes(diameter=diameter)))


@pytest.mark.parametrize("validator", VALIDATORS, ids=["draft7", "2020-12"])
@pytest.mark.parametrize(
    "url",
    [
        "",
        "store.example/pla",
        "https:///pla",
        "https://?",
        "https://#",
        "https://:",
        "https://.",
        "https://localhost/pla",
        "https://store.example/pla red",
        "https://store.example/" + "x" * 1000,
    ],
)
def test_purchase_url_must_be_a_full_http_url(validator, url):
    assert list(validator.iter_errors(_sizes(url=url)))
