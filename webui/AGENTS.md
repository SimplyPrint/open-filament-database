# Web editor: rules for agents

Usage and modes: [`docs/webui.md`](../docs/webui.md). Repo-wide guide:
[`.github/copilot-instructions.md`](../.github/copilot-instructions.md).

## Entity actions (copy / duplicate / paste / delete)

Every action goes through the composables in `src/lib/utils/useEntityActions.svelte.ts`
(`createCopyAction`, `createDuplicateAction`, `createPasteHandler`), so detail-page
dropdowns and list-card menus share one code path. **Never write inline handlers in a
page component.**

- `src/lib/services/clipboardService.ts`: localStorage first, system clipboard second.
  `prepareDuplicateData()` clears identity fields and appends "(Copy)". Use
  `JSON.parse(JSON.stringify())`, not `structuredClone` (Svelte 5 proxies can't be
  structuredCloned).
- `src/lib/services/duplicateService.ts`: `load/paste/duplicateXxxChildren()` for
  nested children.

## Schema filtering

`src/lib/stores/changes.ts` runs entity data through `filterToSchema()`, which strips
any field not in the JSON schema. A field that must survive change tracking without
being in the schema **must** be added to `SUPPLEMENTARY_KEYS`, or it is silently dropped.

## Submitted buffer

On submit, changes move to `src/lib/stores/submitted.ts` (localStorage key
`ofd_submitted_changes`, 7-day TTL) and show a purple "Submitted" badge. Precedence:
pending > submitted > API data (`layerSubmittedChanges()` runs before `layerChanges()`).
List pages pass `submittedStore` to `getChildChangeProps()` and `withDeletedStubs()`.

## Forms and detail pages

- "Create X" vs "Update X" is decided by `entity?.id` (duplicates have `id` stripped).
  New forms must check `?.id`, not the entity's truthiness.
- Detail pages: action composables at the top, data loaded in a `$effect` on route
  params, `EntityDetails` + `ChildListPanel` in the template, modals at the bottom.
- Slicer forms hide each entry's `id` and `generic_id` on purpose (the mapping run owns
  them) and keep them unchanged on save (`createSlicerSettingsSchema` in
  `src/lib/config/slicerConfig.ts`).
