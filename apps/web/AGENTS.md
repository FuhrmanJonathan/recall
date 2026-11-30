<!-- BEGIN:nextjs-agent-rules -->

## This is NOT the Next.js you know

This version has breaking changes — APIs, conventions, and file structure may all differ from your training data. Read the relevant guide in `node_modules/next/dist/docs/` (resolved from this file's directory; in monorepos the `next` package may not be visible from the repo root) before writing any code. Heed deprecation notices.

This block is written and re-added by `next dev` — verify at `node_modules/next/dist/server/lib/generate-agent-files.js`. Removing it from a diff only re-creates the uncommitted change; committing it with your work keeps the tree clean.

<!-- END:nextjs-agent-rules -->

# Frontend constraints

- Full-stack setup and product flows are in the repository-root `README.md`; frontend scripts are in this directory's `package.json`.
- `next.config.ts` forwards `/api/*` to `API_URL` and allows 60 seconds for long backend AI requests. Keep the proxy timeout aligned with backend waits.
- Quiz scoring is server-owned; the client submits attempts (`src/lib/quiz-session.ts`). Keep normalization and restoration behavior covered by `tests/quiz-*.test.mjs`.
- Use `src/components/safe-destination.ts` for internal post-auth redirects.
