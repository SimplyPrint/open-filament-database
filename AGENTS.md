# Instructions for AI coding agents

Read by Codex, Copilot, Cursor, Claude Code (through `CLAUDE.md`) and other agents.
Layout, commands and the "Reviewer Myths" (claims never to make in a review) are in
[`.github/copilot-instructions.md`](.github/copilot-instructions.md): read it before
changing anything (it's short). Web editor rules
are in [`webui/AGENTS.md`](webui/AGENTS.md).

## Pull request descriptions

The required `Contribution terms` check (and auto-merge, E23) needs the author's
acceptance of the [contribution terms](docs/contribution-terms/v1.0.md), including on
PRs you open for someone.

1. **Use the template** that fits and fill in every section. `gh pr create --body` and
   the API skip GitHub's template, so copy it in yourself:
   - data (brands, materials, filaments, variants, sizes, stores):
     [`data-addition.md`](.github/PULL_REQUEST_TEMPLATE/data-addition.md)
   - web editor / code: [`webui-changes.md`](.github/PULL_REQUEST_TEMPLATE/webui-changes.md)
   - "Used by" listing: [`used-by-listing.md`](.github/PULL_REQUEST_TEMPLATE/used-by-listing.md)
   - anything else: [`pull_request_template.md`](.github/pull_request_template.md)

   Keep the "Contribution terms" checkbox line exactly as written: the check matches
   `- [x] I agree to the [contribution terms]`. No template fits? Append:

   ```markdown
   ## Contribution terms
   - [ ] I agree to the [contribution terms](https://github.com/SimplyPrint/open-filament-database/blob/main/docs/contribution-terms/v1.0.md): my contribution is MIT-licensed, SimplyPrint may also use it under other licence terms, and I'm allowed to submit it.
   ```

2. **Ask, then set the box.** The box is the human's agreement, not yours. Before
   opening the PR (or editing its description), ask:

   > This repo requires accepting its contribution terms
   > (https://github.com/SimplyPrint/open-filament-database/blob/main/docs/contribution-terms/v1.0.md):
   > the contribution is MIT-licensed, SimplyPrint may also use it under other licence
   > terms, and you're allowed to submit it. Do you accept them?

   Yes: tick it (`- [x]`). No or no answer: leave it unticked and tell them the check
   stays red until they tick it on the PR. Skip the question only if they already
   answered in this session or their own instructions (e.g. a personal `CLAUDE.md`)
   accept the terms for this repo. Never tick it otherwise.

Editing the description re-runs the check; no new commit is needed.
