"""Trait inheritance: a filament's traits apply to every colour, a variant's override them.

``traits`` is an object of boolean flags on both ``filament.json`` and ``variant.json``
(``schemas/traits_schema.json``). A variant's ``true`` adds a trait for that colour, its
``false`` removes one the filament sets, and a key it leaves out is inherited. Everything
that asks "does this colour have trait X" should go through here rather than reading
``variant["traits"]`` directly, or it misses traits that live on the filament.
"""

from __future__ import annotations

from pathlib import Path

TRAITS_SCHEMA = "traits_schema.json"


def own_traits(doc) -> dict:
    """The ``traits`` object written on one entity, or ``{}``."""
    traits = doc.get("traits") if isinstance(doc, dict) else None
    return traits if isinstance(traits, dict) else {}


def effective_traits(filament, variant) -> dict:
    """A colour's traits: the filament's, overlaid with the variant's own (``false`` kept)."""
    return {**own_traits(filament), **own_traits(variant)}


def has_trait(filament, variant, key: str) -> bool:
    """Whether the colour effectively carries ``key``."""
    return effective_traits(filament, variant).get(key) is True


def true_traits(filament, variant) -> set[str]:
    """Keys the colour effectively carries."""
    return {k for k, v in effective_traits(filament, variant).items() if v is True}


def trait_keys(schemas_dir: Path) -> list[str]:
    """Trait keys in schema order (best effort: ``[]`` if the schema can't be read)."""
    import json

    try:
        schema = json.loads((Path(schemas_dir) / TRAITS_SCHEMA).read_text(encoding="utf-8"))
        return list(schema["properties"].keys())
    except (OSError, ValueError, TypeError, KeyError):
        return []
