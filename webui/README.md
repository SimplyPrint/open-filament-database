# Open Filament Database web editor

The SvelteKit editor behind <https://openfilamentdatabase.org/>. **Just want to contribute data?** Use the hosted editor: no setup needed.

The full guide (modes, pages, features, API, configuration) is [docs/webui.md](../docs/webui.md). Rules for coding agents are in [AGENTS.md](AGENTS.md).

## Develop

```sh
# from the repo root, ./ofd.sh webui does all setup; or, here in webui/:
npm ci
cp .env.example .env       # PUBLIC_APP_MODE=local (edits files) or cloud (uses the API)
npm run dev                # http://localhost:5173
```

```sh
npm run check              # svelte-check
npm test                   # unit + Playwright e2e (npm run test:install first)
npm run build && npm run preview
npm run generate:types     # regenerate src/lib/types/database.ts from /schemas
```

All environment variables are documented in [`.env.example`](.env.example) and [docs/webui.md](../docs/webui.md#configuration).
