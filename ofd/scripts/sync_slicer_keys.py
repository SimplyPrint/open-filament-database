"""
Sync the schemas' slicer keys with SimplyPrint/slicer-profiles-db.

`slicer_settings` (filaments) and `default_slicer_settings` (materials) are keyed
by slicer. The keys are whatever slicer-profiles-db calls its slicers: its daily
`ofd-map` run (.github/workflows/update_profiles.yaml) writes
`slicer_settings.<key>` into data/, keyed by its `SlicerType` values. Its
`engines.lock.json` lists the same keys under `engines`, so that file is the
source this script reads:

    ofd script sync_slicer_keys                       # fetch from GitHub
    ofd script sync_slicer_keys --engines path/to/engines.lock.json

New keys are appended to `definitions.slicer_key.enum` in every schema listed in
SCHEMA_FILES. Keys are never removed: data may still use a slicer upstream has
dropped, so removing one is a manual edit. The enum's order is also the order
style_data sorts slicer keys in, which is why new keys go last.

Display names are not upstream. Add them by hand under `slicer_key.x-labels`
(the same in every schema); a slicer without one shows its key.

`--check` makes no network call: it fails if the schemas disagree with each
other about the slicer keys or labels. tests/test_slicer_keys.py runs it.
"""

import argparse
import json
import urllib.request
from pathlib import Path
from typing import Any

from ofd.base import BaseScript, ScriptResult, register_script

ENGINES_URL = (
    "https://raw.githubusercontent.com/SimplyPrint/slicer-profiles-db/main/engines.lock.json"
)

# Schemas that define `slicer_key`. Paths are relative to the schemas directory.
SCHEMA_FILES = ("filament_schema.json", "material_schema.json", "material_aio_schema.json")


class EnginesError(ValueError):
    """engines.lock.json is not in a shape this script understands."""


def parse_engines(lock: Any) -> list[str]:
    """Slicer keys from a parsed engines.lock.json, sorted.

    Raises EnginesError instead of returning an empty or partial list, so a
    format change upstream fails the run rather than quietly keeping old keys.
    """
    if not isinstance(lock, dict):
        raise EnginesError("engines.lock.json is not a JSON object")
    if not isinstance(lock.get("schema_version"), int):
        raise EnginesError("engines.lock.json has no integer schema_version")
    engines = lock.get("engines")
    if not isinstance(engines, dict) or not engines:
        raise EnginesError("engines.lock.json has no non-empty 'engines' object")
    keys = sorted(engines)
    bad = [
        k
        for k in keys
        if not isinstance(k, str) or not k.isascii() or not k.isalnum() or k != k.lower()
    ]
    if bad:
        raise EnginesError(f"engines.lock.json has keys that are not lowercase alphanumeric: {bad}")
    if "generic" in keys:
        raise EnginesError(
            "engines.lock.json has an engine named 'generic', which the schemas reserve"
        )
    return keys


def load_engines(source: str) -> list[str]:
    """Read engines.lock.json from a local path or an http(s) URL."""
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=30) as response:
            text = response.read().decode("utf-8")
    else:
        text = Path(source).read_text(encoding="utf-8")
    return parse_engines(json.loads(text))


def merge_keys(current: list[str], upstream: list[str]) -> list[str]:
    """Current keys in their order, then upstream keys not yet in it."""
    return current + [k for k in upstream if k not in current]


def _read(path: Path) -> tuple[dict[str, Any], bool]:
    text = path.read_text(encoding="utf-8")
    return json.loads(text), not text.isascii()


def _write(path: Path, data: dict[str, Any], keep_unicode: bool) -> None:
    # The schemas are 4-space JSON with a trailing newline; files with no raw
    # non-ASCII keep their \u escapes so a sync doesn't rewrite unrelated text.
    path.write_text(
        json.dumps(data, indent=4, ensure_ascii=not keep_unicode) + "\n", encoding="utf-8"
    )


def slicer_key_def(schema: dict[str, Any], path: Path) -> dict[str, Any]:
    try:
        return schema["definitions"]["slicer_key"]
    except KeyError:
        raise EnginesError(f"{path.name} has no definitions.slicer_key") from None


@register_script
class SyncSlicerKeysScript(BaseScript):
    name = "sync_slicer_keys"
    description = "Add slicer-profiles-db's slicers to the schemas' slicer_key enum"

    def configure_parser(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--engines",
            default=ENGINES_URL,
            help="Path or URL of slicer-profiles-db's engines.lock.json (default: main on GitHub)",
        )
        parser.add_argument(
            "--check",
            action="store_true",
            help="Only check that the schemas agree with each other; no network, no writes",
        )

    def run(self, args: argparse.Namespace) -> ScriptResult:
        result = self._run(args)
        if result.success:  # the CLI already prints failures
            self.log(result.message)
        return result

    def _run(self, args: argparse.Namespace) -> ScriptResult:
        paths = [self.schemas_dir / name for name in SCHEMA_FILES]
        try:
            schemas = {path: _read(path) for path in paths}
            defs = {path: slicer_key_def(data, path) for path, (data, _) in schemas.items()}
        except (OSError, json.JSONDecodeError, EnginesError) as e:
            return ScriptResult(success=False, message=str(e))

        first = paths[0]
        current = list(defs[first].get("enum", []))

        if args.check:
            problems = []
            for path in paths[1:]:
                if defs[path].get("enum") != current:
                    problems.append(f"{path.name} slicer_key.enum differs from {first.name}")
                if defs[path].get("x-labels") != defs[first].get("x-labels"):
                    problems.append(f"{path.name} slicer_key.x-labels differs from {first.name}")
            unknown = sorted(set(defs[first].get("x-labels", {})) - set(current))
            if unknown:
                problems.append(f"x-labels names slicers not in the enum: {unknown}")
            if problems:
                return ScriptResult(success=False, message="; ".join(problems))
            return ScriptResult(
                success=True, message=f"Slicer keys agree across {len(paths)} schemas"
            )

        try:
            upstream = load_engines(args.engines)
        except (OSError, json.JSONDecodeError, EnginesError) as e:
            return ScriptResult(success=False, message=f"Could not read {args.engines}: {e}")

        # Merge into every schema's own list, so a schema that drifted is repaired
        # rather than overwritten with another schema's order.
        changed = []
        for path, (data, keep_unicode) in schemas.items():
            enum = list(defs[path].get("enum", []))
            merged = merge_keys(merge_keys(enum, current), upstream)
            if merged != enum:
                defs[path]["enum"] = merged
                _write(path, data, keep_unicode)
                changed.append(path.name)

        added = [k for k in upstream if k not in current]
        missing = [k for k in current if k not in upstream]
        message = f"Added slicers: {added}" if added else "No new slicers"
        if changed:
            message += f"; wrote {', '.join(changed)}"
        if missing:
            message += f"; kept slicers no longer upstream: {missing}"
        return ScriptResult(
            success=True, message=message, data={"added": added, "kept_not_upstream": missing}
        )
