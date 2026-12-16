# Open Filament Database: agent guide

An open JSON database of 3D-printing filaments, with a Python CLI (`ofd/`, commands in
`ofd/commands/`) and a SvelteKit web editor (`webui/`).

## Reviewer myths: never assert these

Each was claimed in a real review here and is wrong.

1. **"UUIDs come from `name`" / "renaming breaks the UUID".** The canonical `uuid` is a
   random UUIDv4 stored in each JSON file, assigned by CI on merge (`ofd/uuids.py`). It
   survives renames and moves; merged or moved entities list old UUIDs in `moved_from`.
   The legacy build-time UUIDv5 (`ofd/builder/utils.py`) derives from the `id` slug,
   never `name` (flag code or text claiming otherwise). CI (`ofd uuid check`,
   `uuid_continuity.yaml`) owns UUIDs: don't comment on `uuid` or `moved_from`.
2. **"A filament with no variants is unreachable / must be removed."** Childless
   brands, materials and filaments are normal: the API emits them and the editor
   renders them. `orphan_filament` is a Warning, and warnings never fail
   `ofd validate`. Say "no colours yet", never "broken" or "remove it".
3. **"Use `ean`."** `gtin` is canonical; `ean` is a deprecated alias that the crawler
   folds into `gtin` (`ofd/builder/crawler.py`, `_create_size`).
4. **"`id` and `name` should match."** They may differ: `id` is the folder slug, `name`
   the maker's display text. Only flag a `name` that is obviously broken.
5. **"A single colour must be `["#RRGGBB"]`" (or a string).** Both are valid; only
   multi-colour spools need the array, and an array must never shrink.
6. **"Please add the missing GTIN / link / traits", "please confirm this page".** Empty
   optional fields are not mistakes; the AI review researches them. Open pages
   yourself. Tracking parameters are stripped on merge (`ofd/scripts/style_data.py`).
7. **"Added data needs the same proof as changed data."** Additions have the lowest
   bar, edits a higher one, deletions the highest. A TDS beats a product page; the hex
   shade is the maker's choice.

Before claiming something is invalid, unreachable or blocks CI, check the code (a rule's
`ValidationLevel`, the exporter, a grep). If the code contradicts this file, the code
wins: fix this file (and the reviewer prompt's "Never a finding") in the same PR.

## Data layout

```
data/<brand>/brand.json (+ logo)
data/<brand>/<MATERIAL>/material.json
data/<brand>/<MATERIAL>/<filament>/filament.json          a product line
data/<brand>/<MATERIAL>/<filament>/<variant>/variant.json a colour
data/<brand>/<MATERIAL>/<filament>/<variant>/sizes.json   spools + purchase links
stores/<store>/store.json
```

Schemas are in `schemas/`; folder names are entity `id`s. Field-by-field rules for
humans: `docs/manual.md`.

## Commands

```bash
./ofd.sh setup            # or ofd.bat on Windows; or: uv sync --extra dev
./ofd.sh validate         # all checks; --folder-names --json-files --logos --store-ids --gtin
./ofd.sh webui            # editor dev server
uv run -m ofd build       # exports into dist/; `ofd serve` serves them
uv run -m ofd script style_data   # sort and normalise data (CI does this on main)
task check                # lint + format check + tests, as CI does
cd webui && npm run check && npm run build && npm test   # e2e needs npm run test:install
```

WebUI architecture rules are in `webui/AGENTS.md`.

## Behaviour that isn't obvious from the code

- **`style_data.yaml`** commits styled data back to `main`. It is serialised and skips
  runs on a stale tip; keep styling whole-tree and idempotent.
- **Scheduled workflows are opt-in.** Every job in a workflow with a `schedule:` trigger
  (or the job its `needs` chain starts from) carries
  `if: github.event_name != 'schedule' || vars.OFD_SCHEDULED_JOBS == 'on'`, ANDed into
  any existing `if:`, so forks' crons skip. `tests/test_scheduled_workflows.py` enforces
  it: **add the gate to any new scheduled workflow or job.**
- **`update_profiles.yaml`** (daily) refreshes slicer-profile mappings with the external
  [`slicer-profiles-db`](https://github.com/SimplyPrint/slicer-profiles-db) tool
  (`slicer-profiles-db ofd-map`) and pushes them straight to `main`. Only a slicer new to
  the schemas gets a PR, from `bot/slicer-mappings`, with its schema key and mappings.
  That branch is rebuilt and force-pushed when its content changes, so hand edits to it
  are lost. There is no in-repo `load_profiles` script.
- **Slicer keys:** the `slicer_key` enum in the filament, material and material_aio
  schemas is appended to by `ofd script sync_slicer_keys` in that workflow. Never edit
  it by hand; only the display names in `slicer_key.x-labels` are hand-written.
  `tests/test_slicer_keys.py` fails if the schemas disagree.
- **`ai_review.yaml`, `auto_merge.yaml`, `contribution_terms.yaml`, brand sign-off:**
  see `docs/automated-review.md`. The reviewer's prompt is `ofd/review/guidelines.md`;
  the enricher's is `ofd/enrich/guidelines.md`.
