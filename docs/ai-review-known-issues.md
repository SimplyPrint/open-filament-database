# AI review and auto-merge: known issues

Open gaps in `ofd/review/` and `ofd/automerge/`. `python -m ofd review run --pr N` (without `--post`) reproduces any of them locally.

## Review accuracy

- **Script-built shops are only partly readable.** The model gets the data a page renders from (inline JSON, same-site `*data*.js`), but matching a record in a multi-megabyte catalogue is hit and miss (#818: 6 of 11 wrong drying temperatures caught). Shops that render through an API call aren't covered.
- **The model sometimes still says it couldn't read a source** in the summary (#818, #820), though it no longer makes findings of it.
- **Sources behind bot protection** (403/429 with no Wayback copy) are listed as unreadable for a maintainer, deliberately.
- **Large PRs get a light review:** past ~70 values (#815, #816) the model spot-checks.

## Proofs and auto-merge

- **Proofs use the brand's `website` from main**, so a brand with a wrong website can't have anything proven until the fix is merged.
- **A product name that differs from the brand's blocks proof.** OFD's "PET CoPE" vs Polymaker's "Panchroma CoPE" left all 69 of #815's correct values unproven. Fix: rename the filament or allow an alias.
- **Generic product names** ("PLA") are weak anchors; the sibling-name and title checks reduce the risk.
- **The model attempts few proofs** (52 of 596 values in the dry run), so auto-merge of *changes* is rare; additions need none.
- **Proofs are re-fetched at merge time**, so a page that changed or started blocking bots makes the PR ineligible (fail-closed).
- **First-time contributors' checks wait for maintainer approval**, so their PRs can't qualify until then.

## Data problems

Tracked as issues: #1009 (precision_3d_filament website), #1010 (altana), #1011 (dead or marketplace websites), #1012 (unconfirmed websites and origins).
