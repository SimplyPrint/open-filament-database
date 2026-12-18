"""
Hoist Traits Script.

Moves traits that every colour of a filament shares up onto the filament. A filament's
``traits`` apply to every colour and a variant's own ``traits`` override them (see
``ofd/traits.py``), so a trait repeated on every variant belongs on the filament.

For each filament with at least one variant:

1. A trait every variant effectively carries (``true`` on the variant, or inherited
   from the filament and not turned off) is set to ``true`` on the filament and
   removed from the variants. Single-colour filaments are included.
2. A variant override that now equals the filament's value is removed as redundant.
3. ``false`` is never hoisted, and a trait the colours disagree on is left alone.

Every colour's effective traits are the same before and after, so the build output
(where variants carry their resolved traits) doesn't change. Running it twice changes
nothing the second time.

Usage:
    ofd script hoist_traits --dry-run      # preview, change nothing
    ofd script hoist_traits                # apply
    ofd script hoist_traits --brand bambu_lab
"""

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ofd.base import BaseScript, ScriptResult, register_script
from ofd.scripts.style_data import build_key_order_map, sort_json_keys
from ofd.traits import effective_traits, own_traits


@dataclass
class FilamentPlan:
    """What hoisting does to one filament."""

    filament: dict
    variants: list[tuple[Path, dict]]
    hoisted: list[str] = field(default_factory=list)
    new_filament: dict | None = None
    new_variants: dict[Path, dict] = field(default_factory=dict)


def plan_filament(filament: dict, variants: list[tuple[Path, dict]]) -> FilamentPlan:
    """Work out the hoist for one filament without touching any file.

    ``new_filament`` / ``new_variants`` hold only the documents that change.
    """
    plan = FilamentPlan(filament, variants)
    if not variants:
        return plan

    filament_traits = dict(own_traits(filament))
    effective = [effective_traits(filament, v) for _, v in variants]

    # Keys every colour effectively carries, in the order they first appear.
    candidates: list[str] = []
    for traits in effective:
        for key in traits:
            if key not in candidates:
                candidates.append(key)
    shared = [k for k in candidates if all(t.get(k) is True for t in effective)]

    plan.hoisted = [k for k in shared if filament_traits.get(k) is not True]
    for key in plan.hoisted:
        filament_traits[key] = True
    if plan.hoisted:
        new_filament = dict(filament)
        new_filament["traits"] = filament_traits
        plan.new_filament = new_filament

    # Drop every variant override that now matches the filament (hoisted keys included).
    for path, variant in variants:
        own = own_traits(variant)
        # (A false with nothing to turn off matches the filament's implicit false too.)
        kept = {k: v for k, v in own.items() if filament_traits.get(k, False) != v}
        if kept == own:
            continue
        new_variant = dict(variant)
        if kept:
            new_variant["traits"] = kept
        else:
            new_variant.pop("traits", None)
        plan.new_variants[path] = new_variant

    return plan


def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


@register_script
class HoistTraitsScript(BaseScript):
    """Move traits every colour shares up onto the filament."""

    name = "hoist_traits"
    description = "Move traits shared by every variant of a filament up to the filament"

    def configure_parser(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--dry-run", action="store_true", help="Preview changes without modifying files"
        )
        parser.add_argument("--brand", help="Only process this brand folder")

    def run(self, args: argparse.Namespace) -> ScriptResult:
        dry_run = getattr(args, "dry_run", False)
        brand = getattr(args, "brand", None)
        if not self.data_dir.exists():
            return ScriptResult(success=False, message=f"Data directory not found: {self.data_dir}")

        key_order = build_key_order_map(self.schemas_dir)
        if dry_run:
            self.log("=== DRY RUN - no files will be modified ===\n")

        filaments_changed = 0
        variants_changed = 0
        per_trait: dict[str, int] = {}
        files: list[str] = []
        skipped: list[str] = []

        for filament_file in sorted(self.data_dir.glob("*/*/*/filament.json")):
            if brand and filament_file.parts[-4] != brand:
                continue
            filament = _load(filament_file)
            if not isinstance(filament, dict):
                continue
            variant_dirs = sorted(
                p
                for p in filament_file.parent.iterdir()
                if p.is_dir() and not p.name.startswith(".")
            )
            variants = [(d / "variant.json", _load(d / "variant.json")) for d in variant_dirs]
            unreadable = [p for p, data in variants if not isinstance(data, dict)]
            if unreadable:
                # Hoisting past a colour we can't read could hand it traits it doesn't have.
                skipped.append(str(filament_file.parent.relative_to(self.project_root)))
                self.log(
                    f"  SKIP {skipped[-1]}: unreadable {unreadable[0].relative_to(self.project_root)}"
                )
                continue
            plan = plan_filament(filament, variants)
            if plan.new_filament is None and not plan.new_variants:
                continue

            rel = filament_file.parent.relative_to(self.project_root)
            if plan.hoisted:
                self.log(f"  {rel}: {', '.join(plan.hoisted)}")
            for key in plan.hoisted:
                per_trait[key] = per_trait.get(key, 0) + 1

            if plan.new_filament is not None:
                filaments_changed += 1
                files.append(str(filament_file.relative_to(self.project_root)))
                if not dry_run:
                    self._write(filament_file, plan.new_filament, key_order.get("filament"))
            for path, variant in plan.new_variants.items():
                variants_changed += 1
                files.append(str(path.relative_to(self.project_root)))
                if not dry_run:
                    self._write(path, variant, key_order.get("variant"))

        self.log(f"\n{'=' * 60}")
        self.log("DRY RUN SUMMARY" if dry_run else "SUMMARY")
        self.log("=" * 60)
        verb = "to change" if dry_run else "changed"
        self.log(f"Filaments {verb}: {filaments_changed}")
        self.log(f"Variants {verb}:  {variants_changed}")
        if skipped:
            self.log(f"Filaments skipped (a colour couldn't be read): {len(skipped)}")
        if per_trait:
            self.log("Filaments gaining each trait:")
            for key, n in sorted(per_trait.items(), key=lambda kv: (-kv[1], kv[0])):
                self.log(f"  {key}: {n}")

        return ScriptResult(
            success=True,
            message=f"{'Would change' if dry_run else 'Changed'} {filaments_changed} "
            f"filament(s) and {variants_changed} variant(s)",
            data={
                "dry_run": dry_run,
                "filaments_changed": filaments_changed,
                "variants_changed": variants_changed,
                "hoisted": dict(sorted(per_trait.items())),
                "files": files,
                "skipped": skipped,
            },
        )

    @staticmethod
    def _write(path: Path, data: dict, schema_info) -> None:
        if schema_info is not None:
            data = sort_json_keys(data, schema_info, set())
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
